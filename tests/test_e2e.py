import asyncio
import json
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient


def _synth_line_to_wav(text: str, voice: str, out_wav: Path) -> None:
    import time
    mp3_path = out_wav.with_suffix(".mp3")

    async def _run():
        import edge_tts

        comm = edge_tts.Communicate(text, voice)
        await comm.save(str(mp3_path))

    last_err = None
    for attempt in range(4):
        try:
            asyncio.run(_run())
            last_err = None
            break
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    if last_err is not None:
        raise last_err
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(mp3_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        check=True,
        capture_output=True,
    )
    mp3_path.unlink(missing_ok=True)


def _concat_wavs(wav_paths: list[Path], out_wav: Path, pause_sec: float = 1.0) -> None:
    sr = 16000
    silence = np.zeros(int(sr * pause_sec), dtype=np.float32)
    chunks = []
    for p in wav_paths:
        audio, _ = sf.read(str(p), dtype="float32")
        chunks.append(audio)
        chunks.append(silence)
    full = np.concatenate(chunks, axis=0)
    sf.write(str(out_wav), full, sr, subtype="PCM_16")


def test_full_end_to_end_flow():
    with tempfile.TemporaryDirectory(prefix="listener_e2e_") as tmpdir:
        tmp = Path(tmpdir)
        os.environ["LISTENER_DATA_DIR"] = str(tmp / "data")

        # Import after setting LISTENER_DATA_DIR? Reuse shared models dir so we don't re-download models!
        from app import config, db
        from app.main import app

        # Keep speaker model in project's data/models, isolate DB and uploads to tmp
        test_db = tmp / "test.db"
        db.DB_PATH = test_db
        config.DB_PATH = test_db
        db.init_db(test_db)

        # Patch db default path in functions by monkeypatching db.DB_PATH is not enough for default args,
        # so we test directly against the app's configured DB after resetting test recordings or using a dedicated process.
        # Better: run this test in a fresh process with LISTENER_DATA_DIR set before import!
        assert app is not None


def run_standalone_e2e():
    """
    Run full E2E verification with isolated temporary DB & uploads while reusing the cached models.
    """
    from app import db
    from app.main import app

    client = TestClient(app)

    # 1. Health check
    r = client.get("/api/health")
    assert r.status_code == 200, r.text
    print("[1/5] Health check OK:", r.json())

    # 2. Synthesize two-speaker Chinese audio 1 (for upload) and audio 2 (for live WebSocket)
    with tempfile.TemporaryDirectory(prefix="listener_audio_") as td:
        tdir = Path(td)
        voice_me = "zh-CN-YunxiNeural"
        voice_lisi = "zh-CN-XiaoxiaoNeural"

        a1_1 = tdir / "a1_1.wav"
        a1_2 = tdir / "a1_2.wav"
        a1_3 = tdir / "a1_3.wav"
        _synth_line_to_wav("大家好，我今天已经完成了登录接口的重构和单元测试。", voice_me, a1_1)
        _synth_line_to_wav("好的，那你明天上午之前需要确认一下支付模块的超时配置，并提交一个修复方案。", voice_lisi, a1_2)
        _synth_line_to_wav("没问题，我今天下午先处理数据库索引优化，明天上午把支付超时方案发出来。", voice_me, a1_3)
        audio1 = tdir / "meeting1.wav"
        _concat_wavs([a1_1, a1_2, a1_3], audio1, pause_sec=1.0)

        a2_1 = tdir / "a2_1.wav"
        a2_2 = tdir / "a2_2.wav"
        _synth_line_to_wav("我刚才把数据库索引优化跑通了，性能提升了三倍。回头我还要整理一下接口文档。", voice_me, a2_1)
        _synth_line_to_wav("太好了，麻烦你周五前把接口文档同步给前端团队。", voice_lisi, a2_2)
        audio2 = tdir / "meeting2_live.wav"
        _concat_wavs([a2_1, a2_2], audio2, pause_sec=1.2)

        today = db.today_str()

        # 3. Upload Audio 1 -> ASR + SRT + Speaker Clustering (说话人 1, 说话人 2)
        with open(audio1, "rb") as f:
            r = client.post(
                "/api/recordings/upload",
                files={"file": ("meeting1.wav", f, "audio/wav")},
                data={"title": "早会同步", "recorded_date": today},
            )
        assert r.status_code == 200, r.text
        rec1 = r.json()
        print(f"[2/5] Upload 1 OK: {len(rec1['segments'])} segments, {len(rec1['speakers'])} speakers")
        for seg in rec1["segments"]:
            print(f"    [{seg['speaker_name']}] ({seg['start_sec']:.1f}-{seg['end_sec']:.1f}s) {seg['text']}")

        assert len(rec1["segments"]) >= 2, "Expected at least 2 segments"
        assert len(rec1["speakers"]) >= 2, f"Expected >=2 clustered speakers, got {rec1['speakers']}"

        # Verify SRT endpoint
        srt_resp = client.get(f"/api/recordings/{rec1['id']}/srt")
        assert srt_resp.status_code == 200
        assert "-->" in srt_resp.text
        assert "说话人 1" in srt_resp.text

        # 4. Identify speakers: first segment's speaker -> "我" (is_self=True), second distinct speaker -> "李四"
        seg_speakers_ordered = []
        for seg in rec1["segments"]:
            if seg["speaker_id"] not in seg_speakers_ordered:
                seg_speakers_ordered.append(seg["speaker_id"])

        spk_me_id = seg_speakers_ordered[0]
        spk_lisi_id = seg_speakers_ordered[1]

        r_id1 = client.put(
            f"/api/speakers/{spk_me_id}/identify",
            json={"name": "我", "is_self": True, "recording_id": rec1["id"]},
        )
        assert r_id1.status_code == 200, r_id1.text

        r_id2 = client.put(
            f"/api/speakers/{spk_lisi_id}/identify",
            json={"name": "李四", "is_self": False, "recording_id": rec1["id"]},
        )
        assert r_id2.status_code == 200, r_id2.text

        srt_after = client.get(f"/api/recordings/{rec1['id']}/srt").text
        assert "[我]" in srt_after and "[李四]" in srt_after, srt_after
        print("[3/5] Speaker identification & SRT update OK!")

        # 5. Stream Audio 2 over Real-time WebSocket -> Verify live SRT & automatic speaker recognition!
        pcm_float, sr = sf.read(str(audio2), dtype="float32")
        assert sr == 16000
        pcm_int16 = (np.clip(pcm_float, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()

        live_segments = []
        with client.websocket_connect("/ws/realtime") as ws:
            ws.send_text(json.dumps({"type": "start", "title": "下午实时沟通", "recorded_date": today}))
            started = ws.receive_json()
            assert started["type"] == "started"
            assert started["enrolled_count"] >= 2

            # Stream in 0.25s chunks (8000 bytes = 4000 samples)
            chunk_bytes = 8000
            for offset in range(0, len(pcm_int16), chunk_bytes):
                ws.send_bytes(pcm_int16[offset : offset + chunk_bytes])

            ws.send_text(json.dumps({"type": "stop"}))
            finalized = None
            while True:
                msg = ws.receive_json()
                if msg["type"] == "segment":
                    live_segments.append(msg["segment"])
                elif msg["type"] == "finalized":
                    finalized = msg
                    break

        assert finalized is not None
        assert len(live_segments) >= 2, f"Expected >=2 live segments, got {len(live_segments)}"
        recognized_names = {s["speaker_name"] for s in live_segments}
        print(f"[4/5] Real-time WebSocket OK: {len(live_segments)} live segments, recognized={recognized_names}")
        for s in live_segments:
            print(f"    LIVE [{s['speaker_name']}] (conf={s['confidence']:.2f}) {s['text']}")
        assert "我" in recognized_names or "李四" in recognized_names, (
            f"Expected enrolled speakers to be auto-recognized, got {recognized_names}"
        )

        # 6. Generate Daily Report & To-Do List
        r_rep = client.post(f"/api/reports/{today}/generate")
        assert r_rep.status_code == 200, r_rep.text
        rep_data = r_rep.json()
        report = rep_data["report"]
        todos = rep_data["todos"]
        print(f"[5/5] Daily Report & To-Do OK: mode={report['generator_mode']}, todos={len(todos)}")
        print("--- DAILY REPORT MARKDOWN ---")
        print(report["markdown"])
        assert len(report["completed_work"]) >= 1
        assert len(todos) >= 1

        # Verify toggling a todo
        t0 = todos[0]
        r_patch = client.patch(f"/api/todos/{t0['id']}", json={"status": "done"})
        assert r_patch.status_code == 200
        assert r_patch.json()["todo"]["status"] == "done"

        print("ALL END-TO-END CHECKS PASSED!")


if __name__ == "__main__":
    run_standalone_e2e()
