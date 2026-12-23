"""
Verification tests for:
1. Dual-channel WebSocket protocol (/ws/realtime with dual_channel=true)
   - Independent VAD buffers & timestamps for channel 0 (local mic) and channel 1 (remote system)
   - Channel 0 prioritizes enrolled speaker marked is_self=1 (falls back to normal recognition if unset)
   - Channel 1 matches & clusters within remote speaker pool, never misattributing to is_self=1
   - Finalization mixes per-channel PCM into a valid persistent WAV and cleans up temp files
2. Legacy single-channel mode (raw 16kHz Int16 PCM) 100% backward compatibility
3. desktop_capture protocol, resampling, framing, and CLI smoke tests

Run with:
    .venv/bin/python tests/test_dual_channel.py
"""

from __future__ import annotations

import json
import os
import ssl
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import numpy as np

# Ensure repo root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Isolate DATA_DIR in a temp directory BEFORE importing app.* so the live service DB is untouched
_TMP_DIR = tempfile.TemporaryDirectory(prefix="voxlog_dual_test_")
os.environ["LISTENER_DATA_DIR"] = str(Path(_TMP_DIR.name) / "data")

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.audio_utils import TARGET_SR  # noqa: E402
from app.main import app  # noqa: E402
from app.realtime import CHANNEL_LOCAL, CHANNEL_REMOTE  # noqa: E402
from desktop_capture.audio_resample import mix_pcm16_frames, pcm16_to_16k_mono  # noqa: E402
from desktop_capture.protocol import (  # noqa: E402
    build_ssl_context,
    encode_dual_channel_frame,
    normalize_ws_url,
)


@dataclass
class _FakeASRSeg:
    start: float
    end: float
    text: str


def _make_tone_pcm16(freq_hz: float, duration_sec: float, amp: float = 0.25) -> bytes:
    """Generate a 16kHz mono Int16 sine wave (RMS well above VAD threshold 0.012)."""
    n = int(TARGET_SR * duration_sec)
    t = np.arange(n, dtype=np.float32) / TARGET_SR
    sig = amp * np.sin(2.0 * np.pi * freq_hz * t)
    return (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()


def _make_silence_pcm16(duration_sec: float) -> bytes:
    n = int(TARGET_SR * duration_sec)
    return np.zeros(n, dtype=np.int16).tobytes()


def _dominant_freq(chunk: np.ndarray) -> float:
    if len(chunk) < 64:
        return 0.0
    spec = np.abs(np.fft.rfft(chunk))
    idx = int(np.argmax(spec[1:]) + 1)
    return float(idx * TARGET_SR / len(chunk))


def _unit_vec(seed: int, dim: int = 704) -> list[float]:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    v /= np.linalg.norm(v) + 1e-8
    return v.tolist()


# Distinct deterministic 704-dim voiceprint embeddings
EMB_SELF = _unit_vec(101)
EMB_REMOTE_LISI = _unit_vec(202)
EMB_REMOTE_NEW = _unit_vec(303)
EMB_NOISY_LOCAL = _unit_vec(404)  # Deliberately different from EMB_SELF to verify ch0 is_self priority


def _fake_enhance(audio: np.ndarray, sr: int = TARGET_SR) -> np.ndarray:
    return audio


def _fake_extract_embedding(audio: np.ndarray, sr: int = TARGET_SR) -> list[float]:
    freq = _dominant_freq(audio)
    if freq < 350:
        return EMB_NOISY_LOCAL  # 260 Hz -> local mic noisy voice
    if freq < 550:
        return EMB_SELF  # 440 Hz -> exact self voiceprint (used to test ch1 echo isolation!)
    if freq < 750:
        return EMB_REMOTE_LISI  # 660 Hz -> enrolled remote speaker "李四"
    return EMB_REMOTE_NEW  # 880 Hz -> brand-new remote unknown speaker


def _fake_transcribe(chunk: np.ndarray, **_kwargs):
    freq = _dominant_freq(chunk)
    dur = len(chunk) / TARGET_SR
    if freq < 350:
        text = "本地麦克风测试发言"
    elif freq < 550:
        text = "远端回声或本人声纹测试"
    elif freq < 750:
        text = "李四远端会议发言"
    else:
        text = "新参会人远端发言"
    return [_FakeASRSeg(start=0.0, end=max(0.5, dur - 0.1), text=text)], "zh"


def _send_interleaved_dual(
    ws,
    ch0_pcm: bytes,
    ch1_pcm: bytes,
    chunk_bytes: int = 6400,  # 200ms @ 16kHz int16
) -> None:
    max_len = max(len(ch0_pcm), len(ch1_pcm))
    for off in range(0, max_len, chunk_bytes):
        if off < len(ch0_pcm):
            ws.send_bytes(encode_dual_channel_frame(CHANNEL_LOCAL, ch0_pcm[off : off + chunk_bytes]))
        if off < len(ch1_pcm):
            ws.send_bytes(encode_dual_channel_frame(CHANNEL_REMOTE, ch1_pcm[off : off + chunk_bytes]))


def _drain_until_finalized(ws) -> tuple[list[dict], dict]:
    segments: list[dict] = []
    finalized = None
    while True:
        msg = ws.receive_json()
        if msg["type"] == "segment":
            segments.append(msg["segment"])
        elif msg["type"] == "finalized":
            finalized = msg
            break
    assert finalized is not None
    return segments, finalized


def test_dual_channel_with_self_and_remote() -> None:
    """Verify dual-channel independent VAD, ch0 -> is_self=1, ch1 -> remote pool (excluding is_self=1)."""
    db.init_db()
    spk_self = db.create_speaker(
        name="张伟(本人)",
        is_enrolled=True,
        is_self=True,
        embedding=EMB_SELF,
    )
    spk_lisi = db.create_speaker(
        name="李四",
        is_enrolled=True,
        is_self=False,
        embedding=EMB_REMOTE_LISI,
    )

    # Channel 0 (Mic): 0.2s silence + 1.2s local speech (260Hz, noisy emb != EMB_SELF) + 1.0s silence
    ch0_pcm = (
        _make_silence_pcm16(0.2)
        + _make_tone_pcm16(260.0, 1.2)
        + _make_silence_pcm16(1.0)
        + _make_silence_pcm16(3.6)
    )
    # Channel 1 (System/Remote):
    # - 0.6s silence (overlaps with ch0!)
    # - 1.2s 李四 (660Hz) + 1.0s silence
    # - 1.2s new remote speaker (880Hz) + 1.0s silence
    # - 1.2s echo with EMB_SELF (440Hz) + 1.0s silence -> MUST NOT be attributed to is_self=1!
    ch1_pcm = (
        _make_silence_pcm16(0.6)
        + _make_tone_pcm16(660.0, 1.2)
        + _make_silence_pcm16(1.0)
        + _make_tone_pcm16(880.0, 1.2)
        + _make_silence_pcm16(1.0)
        + _make_tone_pcm16(440.0, 1.2)
        + _make_silence_pcm16(1.0)
    )

    client = TestClient(app)
    with (
        patch("app.realtime.audio_enhancer.enhance", side_effect=_fake_enhance),
        patch("app.realtime.speaker_engine.extract_embedding", side_effect=_fake_extract_embedding),
        patch("app.realtime.asr_engine.transcribe_array", side_effect=_fake_transcribe),
    ):
        with client.websocket_connect("/ws/realtime") as ws:
            ws.send_text(
                json.dumps({"type": "start", "title": "双轨会议测试", "dual_channel": True})
            )
            started = ws.receive_json()
            assert started["type"] == "started"
            assert started["dual_channel"] is True
            assert started["enrolled_count"] >= 2

            _send_interleaved_dual(ws, ch0_pcm, ch1_pcm)
            ws.send_text(json.dumps({"type": "stop"}))
            segments, finalized = _drain_until_finalized(ws)

    ch0_segs = [s for s in segments if s.get("channel") == CHANNEL_LOCAL]
    ch1_segs = [s for s in segments if s.get("channel") == CHANNEL_REMOTE]

    assert len(ch0_segs) == 1, f"Expected 1 ch0 segment, got {len(ch0_segs)}: {segments}"
    assert len(ch1_segs) == 3, f"Expected 3 ch1 segments, got {len(ch1_segs)}: {segments}"

    # Verify independent timestamps (ch0 starts near 0.2s, first ch1 starts near 0.6s)
    assert 0.0 <= ch0_segs[0]["start_sec"] <= 0.45, ch0_segs[0]
    assert 0.4 <= ch1_segs[0]["start_sec"] <= 0.85, ch1_segs[0]

    # Verify channel 0 attributed to is_self=1 speaker despite noisy embedding
    assert ch0_segs[0]["channel_role"] == "local"
    assert ch0_segs[0]["speaker_id"] == spk_self["id"]
    assert ch0_segs[0]["speaker_name"] == "张伟(本人)"
    assert ch0_segs[0]["speaker_is_self"] is True

    # Verify channel 1:
    # Seg 0 -> matched enrolled remote speaker "李四"
    assert ch1_segs[0]["channel_role"] == "remote"
    assert ch1_segs[0]["speaker_id"] == spk_lisi["id"]
    assert ch1_segs[0]["speaker_name"] == "李四"
    assert ch1_segs[0]["speaker_is_self"] is False

    # Seg 1 -> created new remote unknown speaker "说话人 N"
    assert ch1_segs[1]["speaker_name"].startswith("说话人 "), ch1_segs[1]
    assert ch1_segs[1]["speaker_is_self"] is False

    # Seg 2 -> even with EMB_SELF voiceprint on channel 1, NEVER attributed to is_self=1!
    assert ch1_segs[2]["speaker_id"] != spk_self["id"], (
        f"Channel 1 leaked into is_self speaker! {ch1_segs[2]}"
    )
    assert ch1_segs[2]["speaker_is_self"] is False

    # Verify persistent WAV was mixed and temp .pcm files were cleaned up
    rec = finalized["recording"]
    wav_path = Path(rec["audio_path"])
    assert wav_path.exists() and wav_path.stat().st_size > 1000
    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == TARGET_SR
        assert wf.getnframes() >= int(TARGET_SR * 6.0)
    assert not (wav_path.parent / f"{rec['id']}_ch0.pcm").exists()
    assert not (wav_path.parent / f"{rec['id']}_ch1.pcm").exists()
    print("[PASS] test_dual_channel_with_self_and_remote")


def test_dual_channel_ch0_fallback_when_no_self() -> None:
    """When no speaker has is_self=1, channel 0 falls back to normal voiceprint recognition."""
    # Remove is_self flag from all speakers
    for spk in db.list_speakers(enrolled_only=True):
        if spk["is_self"]:
            db.delete_speaker(spk["id"])

    # Channel 0 speaks with 李四's voiceprint (660Hz) -> should match 李四 via normal recognition
    ch0_pcm = _make_silence_pcm16(0.2) + _make_tone_pcm16(660.0, 1.2) + _make_silence_pcm16(1.0)
    ch1_pcm = _make_silence_pcm16(2.4)

    client = TestClient(app)
    with (
        patch("app.realtime.audio_enhancer.enhance", side_effect=_fake_enhance),
        patch("app.realtime.speaker_engine.extract_embedding", side_effect=_fake_extract_embedding),
        patch("app.realtime.asr_engine.transcribe_array", side_effect=_fake_transcribe),
    ):
        with client.websocket_connect("/ws/realtime") as ws:
            ws.send_text(
                json.dumps({"type": "start", "title": "无本人回退测试", "dual_channel": True})
            )
            started = ws.receive_json()
            assert started["dual_channel"] is True
            _send_interleaved_dual(ws, ch0_pcm, ch1_pcm)
            ws.send_text(json.dumps({"type": "stop"}))
            segments, _ = _drain_until_finalized(ws)

    assert len(segments) == 1
    assert segments[0]["channel"] == CHANNEL_LOCAL
    assert segments[0]["speaker_name"] == "李四"
    print("[PASS] test_dual_channel_ch0_fallback_when_no_self")


def test_legacy_single_channel_backward_compat() -> None:
    """Verify legacy single-channel raw PCM binary frames (no dual_channel flag) still work 100%."""
    raw_pcm = (
        _make_silence_pcm16(0.2)
        + _make_tone_pcm16(660.0, 1.2)
        + _make_silence_pcm16(1.0)
    )

    client = TestClient(app)
    with (
        patch("app.realtime.audio_enhancer.enhance", side_effect=_fake_enhance),
        patch("app.realtime.speaker_engine.extract_embedding", side_effect=_fake_extract_embedding),
        patch("app.realtime.asr_engine.transcribe_array", side_effect=_fake_transcribe),
    ):
        with client.websocket_connect("/ws/realtime") as ws:
            # Legacy start JSON without dual_channel field
            ws.send_text(json.dumps({"type": "start", "title": "旧单轨兼容测试"}))
            started = ws.receive_json()
            assert started["type"] == "started"
            assert started["dual_channel"] is False

            chunk_bytes = 6400
            for off in range(0, len(raw_pcm), chunk_bytes):
                ws.send_bytes(raw_pcm[off : off + chunk_bytes])

            ws.send_text(json.dumps({"type": "stop"}))
            segments, finalized = _drain_until_finalized(ws)

    assert len(segments) == 1
    assert "channel" not in segments[0]
    assert segments[0]["speaker_name"] == "李四"
    assert "-->" in finalized["srt"]
    assert "[李四]" in finalized["srt"]
    wav_path = Path(finalized["recording"]["audio_path"])
    assert wav_path.exists() and wav_path.stat().st_size > 1000
    print("[PASS] test_legacy_single_channel_backward_compat")


def test_desktop_capture_helpers_and_cli() -> None:
    """Verify desktop_capture URL normalization, TLS --insecure, framing, resampling, and CLI."""
    assert normalize_ws_url("wss://192.168.130.19:8900") == "wss://192.168.130.19:8900/ws/realtime"
    assert normalize_ws_url("https://192.168.130.19:8900/") == "wss://192.168.130.19:8900/ws/realtime"
    assert normalize_ws_url("http://127.0.0.1:8900") == "ws://127.0.0.1:8900/ws/realtime"
    assert normalize_ws_url("wss://host:8900/ws/realtime") == "wss://host:8900/ws/realtime"

    ctx_insecure = build_ssl_context("wss://192.168.130.19:8900/ws/realtime", insecure=True)
    assert ctx_insecure is not None
    assert ctx_insecure.verify_mode == ssl.CERT_NONE
    assert ctx_insecure.check_hostname is False
    assert build_ssl_context("ws://127.0.0.1:8900/ws/realtime", insecure=True) is None

    framed = encode_dual_channel_frame(CHANNEL_REMOTE, b"\x01\x02\x03\x04")
    assert framed == b"\x01\x01\x02\x03\x04"

    # Resample 48kHz stereo (4800 frames = 100ms) -> 16kHz mono (1600 samples = 3200 bytes)
    stereo_48k = np.zeros((4800, 2), dtype=np.int16)
    stereo_48k[:, 0] = 1000
    stereo_48k[:, 1] = 3000
    mono_16k = pcm16_to_16k_mono(stereo_48k.tobytes(), src_sr=48000, src_channels=2)
    assert len(mono_16k) == 1600 * 2
    arr = np.frombuffer(mono_16k, dtype=np.int16)
    assert abs(int(arr.mean()) - 2000) <= 5

    mixed = mix_pcm16_frames(
        np.array([20000, -20000], dtype=np.int16).tobytes(),
        np.array([20000, -20000], dtype=np.int16).tobytes(),
    )
    assert np.frombuffer(mixed, dtype=np.int16).tolist() == [32767, -32768]

    # CLI smoke test: --help and --list-devices
    proc_help = subprocess.run(
        [sys.executable, str(REPO_ROOT / "desktop_capture" / "capture.py"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--insecure" in proc_help.stdout and "--mode" in proc_help.stdout

    proc_list = subprocess.run(
        [sys.executable, str(REPO_ROOT / "desktop_capture" / "capture.py"), "--list-devices"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "VoxLog 音频设备列表" in proc_list.stdout
    print("[PASS] test_desktop_capture_helpers_and_cli")


def main() -> int:
    try:
        test_dual_channel_with_self_and_remote()
        test_dual_channel_ch0_fallback_when_no_self()
        test_legacy_single_channel_backward_compat()
        test_desktop_capture_helpers_and_cli()
        print("\nALL DUAL-CHANNEL & DESKTOP CAPTURE TESTS PASSED!")
        return 0
    finally:
        _TMP_DIR.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
