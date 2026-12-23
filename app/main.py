import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db, self_learning
from app.asr_engine import asr_engine
from app.audio_enhance import audio_enhancer
from app.audio_utils import convert_to_wav_16k, load_audio_16k
from app.config import BASE_DIR, SNIPPET_DIR, UPLOAD_DIR
from app.pipeline import process_uploaded_audio
from app.realtime import RealtimeSession
from app.report_generator import generate_daily_report, summarize_recording
from app.speaker_engine import speaker_engine
from app.srt_utils import segments_to_srt

db.init_db()

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import threading

_summary_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="audia-summary")
_summary_lock = threading.Lock()
_active_summary_ids: set[str] = set()


def _run_summary_background(recording_id: str) -> None:
    try:
        db.set_recording_summary_status(recording_id, "running", None)
        summarize_recording(recording_id)
    except Exception as exc:
        try:
            db.set_recording_summary_status(recording_id, "failed", str(exc))
        except Exception:
            pass
    finally:
        with _summary_lock:
            _active_summary_ids.discard(recording_id)


def _enqueue_summary_job(recording_id: str) -> str:
    with _summary_lock:
        if recording_id in _active_summary_ids:
            return "running"
        _active_summary_ids.add(recording_id)
    db.set_recording_summary_status(recording_id, "queued", None)
    _summary_executor.submit(_run_summary_background, recording_id)
    return "queued"


def _warmup_models() -> None:
    try:
        s = db.get_settings()
        speaker_engine.set_fusion_weights(
            float(s.get("fusion_weight_primary", "0.62")),
            float(s.get("fusion_weight_secondary", "0.38")),
        )
        audio_enhancer._load()
        speaker_engine._load()
        asr_engine._load()
        print(
            f"[Warmup] Ready: ASR={asr_engine.model_size} ({asr_engine.active_device}), "
            f"Speaker={speaker_engine.model_description} (w={speaker_engine.weight_primary:.2f}/{speaker_engine.weight_secondary:.2f}), "
            f"Enhancer={audio_enhancer.active_mode}"
        )
    except Exception as exc:
        print(f"[Warmup] Model preload warning: {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_warmup_models, daemon=True).start()
    yield


app = FastAPI(
    title="声记 Audia - 语音转写、声纹识别与日程日报助手",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = BASE_DIR / "static"
STATIC_DIST_DIR = STATIC_DIR / "dist"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------- Pydantic Request Models ----------

class IdentifySpeakerRequest(BaseModel):
    name: str = ""
    is_self: bool | None = None
    merge_into_speaker_id: str | None = None
    recording_id: str | None = None


class UpdateSegmentSpeakerRequest(BaseModel):
    speaker_id: str
    enroll_sample: bool = True


class UpdateRecordingRequest(BaseModel):
    title: str


class UpdateSettingsRequest(BaseModel):
    speaker_match_threshold: float | None = None
    cluster_distance_threshold: float | None = None
    enable_audio_enhancement: bool | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    whisper_language: str | None = None


class UpdateReportRequest(BaseModel):
    summary: str | None = None
    markdown: str | None = None


class CreateTodoRequest(BaseModel):
    report_date: str | None = None
    title: str
    assignee: str = "我"
    is_mine: bool = True
    priority: str = "medium"
    due_hint: str = ""
    recording_id: str | None = None
    source_quote: str = ""
    item_type: str = "todo"
    scheduled_time: str = ""
    source_recording_title: str = ""
    source_start_sec: float | None = None
    source_end_sec: float | None = None


class UpdateTodoRequest(BaseModel):
    title: str | None = None
    assignee: str | None = None
    is_mine: bool | None = None
    priority: str | None = None
    due_hint: str | None = None
    status: str | None = None
    item_type: str | None = None
    scheduled_time: str | None = None
    report_date: str | None = None


# ---------- Pages & Health ----------

@app.get("/")
async def index_page():
    dist_index = STATIC_DIST_DIR / "index.html"
    if dist_index.exists():
        return FileResponse(str(dist_index))
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "asr_model": asr_engine.model_size,
        "asr_device": asr_engine.active_device,
        "speaker_model": speaker_engine.model_description,
        "speaker_model_ready": speaker_engine.model_path.exists(),
        "enhancer_mode": audio_enhancer.active_mode,
    }


# ---------- Settings ----------

@app.get("/api/settings")
async def get_settings():
    s = db.get_settings()
    return {
        "speaker_match_threshold": float(s.get("speaker_match_threshold", "0.56")),
        "cluster_distance_threshold": float(s.get("cluster_distance_threshold", "0.46")),
        "enable_audio_enhancement": s.get("enable_audio_enhancement", "true").lower() != "false",
        "llm_base_url": s.get("llm_base_url", ""),
        "llm_api_key_set": bool(s.get("llm_api_key", "")),
        "llm_model": s.get("llm_model", "Qwen4-35B-A3B-FP8"),
        "whisper_language": s.get("whisper_language", ""),
    }


@app.put("/api/settings")
async def put_settings(req: UpdateSettingsRequest):
    updates: dict[str, str] = {}
    if req.speaker_match_threshold is not None:
        updates["speaker_match_threshold"] = str(max(0.2, min(0.95, req.speaker_match_threshold)))
    if req.cluster_distance_threshold is not None:
        updates["cluster_distance_threshold"] = str(max(0.15, min(0.85, req.cluster_distance_threshold)))
    if req.enable_audio_enhancement is not None:
        updates["enable_audio_enhancement"] = "true" if req.enable_audio_enhancement else "false"
    if req.llm_base_url is not None:
        updates["llm_base_url"] = req.llm_base_url.strip()
    if req.llm_api_key is not None and req.llm_api_key != "__UNCHANGED__":
        updates["llm_api_key"] = req.llm_api_key.strip()
    if req.llm_model is not None:
        updates["llm_model"] = req.llm_model.strip()
    if req.whisper_language is not None:
        updates["whisper_language"] = req.whisper_language.strip()
    db.update_settings(updates)
    return await get_settings()


# ---------- Recordings & Upload ----------

@app.post("/api/recordings/upload")
async def upload_recording(
    file: UploadFile = File(...),
    title: str = Form(""),
    recorded_date: str = Form(""),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing audio filename")
    rec_id = db.new_id("rec_")
    suffix = Path(file.filename).suffix or ".wav"
    raw_path = UPLOAD_DIR / f"{rec_id}_raw{suffix}"
    with open(raw_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    final_title = title.strip() or Path(file.filename).stem
    rec_date = recorded_date.strip() or db.today_str()

    try:
        rec = await asyncio.to_thread(
            process_uploaded_audio,
            raw_path,
            final_title,
            rec_date,
            rec_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"转写失败：{exc}")
    finally:
        if raw_path.exists():
            try:
                raw_path.unlink()
            except Exception:
                pass

    rec["srt"] = segments_to_srt(rec.get("segments", []), include_speaker=True)
    return rec


@app.get("/api/recordings")
async def list_recordings(date: str | None = Query(None)):
    return {"recordings": db.list_recordings(recorded_date=date)}


@app.get("/api/recordings/{recording_id}")
async def get_recording(recording_id: str):
    rec = db.get_recording(recording_id, include_segments=True)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    rec["srt"] = segments_to_srt(rec.get("segments", []), include_speaker=True)
    return rec


@app.get("/api/recordings/{recording_id}/srt")
async def download_srt(recording_id: str, include_speaker: bool = Query(True)):
    rec = db.get_recording(recording_id, include_segments=True)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    srt_text = segments_to_srt(rec.get("segments", []), include_speaker=include_speaker)
    filename = f"{recording_id}.srt"
    return PlainTextResponse(
        content=srt_text,
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/recordings/{recording_id}/audio")
async def stream_recording_audio(recording_id: str):
    rec = db.get_recording(recording_id, include_segments=False)
    if not rec or not rec.get("audio_path"):
        raise HTTPException(status_code=404, detail="Audio not found")
    p = Path(rec["audio_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="Audio file missing")
    return FileResponse(str(p), media_type="audio/wav")


@app.patch("/api/recordings/{recording_id}")
async def rename_recording(recording_id: str, req: UpdateRecordingRequest):
    clean_title = req.title.strip()
    if not clean_title:
        raise HTTPException(status_code=400, detail="录音名称不能为空")
    rec = db.update_recording(recording_id, title=clean_title)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    return {"recording": rec}


@app.post("/api/recordings/{recording_id}/summarize")
async def summarize_single_recording(
    recording_id: str,
    background: bool = Query(True),
):
    rec = db.get_recording(recording_id, include_segments=False)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    if background:
        status = _enqueue_summary_job(recording_id)
        return {
            "recording_id": recording_id,
            "status": status,
            "summary": rec.get("summary"),
        }
    try:
        summary = await asyncio.to_thread(summarize_recording, recording_id)
        return {"recording_id": recording_id, "status": "completed", "summary": summary}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"摘要提取失败：{exc}")


@app.get("/api/recordings/{recording_id}/summary-status")
async def get_recording_summary_status(recording_id: str):
    st = db.get_recording_summary_status(recording_id)
    if not st:
        raise HTTPException(status_code=404, detail="Recording not found")
    return st


@app.delete("/api/recordings/{recording_id}")
async def delete_recording(recording_id: str):
    rec = db.get_recording(recording_id, include_segments=False)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    if rec.get("audio_path"):
        p = Path(rec["audio_path"])
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
    db.delete_recording(recording_id)
    return {"ok": True}


@app.put("/api/segments/{segment_id}/speaker")
async def reassign_segment_speaker(segment_id: str, req: UpdateSegmentSpeakerRequest):
    try:
        seg = db.update_segment_speaker(segment_id, req.speaker_id, enroll_sample=req.enroll_sample)
        return {"segment": seg}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ---------- Speakers & Voiceprints ----------

@app.get("/api/speakers")
async def list_speakers(enrolled_only: bool = Query(False)):
    spks = db.list_speakers(enrolled_only=enrolled_only)
    for s in spks:
        s.pop("embedding", None)
    return {"speakers": spks}


@app.post("/api/speakers/enroll")
async def enroll_speaker_from_audio(
    file: UploadFile = File(...),
    name: str = Form(...),
    is_self: bool = Form(False),
):
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Speaker name is required")

    sample_id = db.new_id("enroll_")
    suffix = Path(file.filename or "sample.wav").suffix or ".wav"
    raw_path = SNIPPET_DIR / f"{sample_id}_raw{suffix}"
    wav_path = SNIPPET_DIR / f"{sample_id}.wav"
    with open(raw_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        def _extract():
            convert_to_wav_16k(raw_path, wav_path)
            audio, sr = load_audio_16k(wav_path)
            settings = db.get_settings()
            if settings.get("enable_audio_enhancement", "true").lower() != "false":
                audio = audio_enhancer.enhance(audio, sr=sr)
            return speaker_engine.extract_embedding(audio, sr=sr)

        emb = await asyncio.to_thread(_extract)
        if emb is None:
            raise HTTPException(status_code=400, detail="音频过短或无有效人声，无法提取声纹")

        spk = db.create_speaker(
            name=clean_name,
            is_enrolled=True,
            is_self=is_self,
            embedding=emb,
            sample_audio_path=str(wav_path),
        )
        prop = await asyncio.to_thread(db.propagate_speaker_globally, spk["id"])
        spk = db.get_speaker(spk["id"]) or spk
        spk.pop("embedding", None)
        return {"speaker": spk, "propagation": prop}
    finally:
        if raw_path.exists():
            try:
                raw_path.unlink()
            except Exception:
                pass


@app.put("/api/speakers/{speaker_id}/identify")
async def identify_speaker(speaker_id: str, req: IdentifySpeakerRequest):
    if not req.merge_into_speaker_id and not req.name.strip():
        raise HTTPException(status_code=400, detail="请填写说话人名称，或选择合并到已有说话人")
    try:
        spk = db.identify_or_rename_speaker(
            speaker_id=speaker_id,
            new_name=req.name.strip(),
            is_self=req.is_self,
            merge_into_speaker_id=req.merge_into_speaker_id,
            recording_id=req.recording_id,
        )
        # Retroactively link matching historical unidentified speakers & segments globally via KNN
        prop = await asyncio.to_thread(db.propagate_speaker_globally, spk["id"])
        spk = db.get_speaker(spk["id"]) or spk
        spk.pop("embedding", None)
        return {"speaker": spk, "propagation": prop}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/speakers/global-relink")
async def global_relink_speakers():
    stats = await asyncio.to_thread(db.global_relink_all_speakers)
    # Also ensure every enrolled speaker has updated multi-prototypes and calibrated weights
    def _post_learn():
        for spk in db.list_speakers(enrolled_only=True):
            self_learning.update_speaker_prototypes(spk["id"])
        return self_learning.calibrate_dual_model_weights()

    cal = await asyncio.to_thread(_post_learn)
    return {"ok": True, **stats, "calibrated_weights": cal}


@app.post("/api/speakers/{speaker_id}/reset-adaptation")
async def reset_speaker_adaptation(speaker_id: str):
    spk = await asyncio.to_thread(self_learning.reset_speaker_adaptation, speaker_id)
    if not spk:
        raise HTTPException(status_code=404, detail="Speaker not found")
    spk.pop("embedding", None)
    return {"speaker": spk}


@app.get("/api/speakers/{speaker_id}/sample")
async def get_speaker_sample_audio(speaker_id: str):
    spk = db.get_speaker(speaker_id)
    if not spk or not spk.get("sample_audio_path"):
        raise HTTPException(status_code=404, detail="No audio sample for this speaker")
    p = Path(spk["sample_audio_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="Audio sample file missing")
    return FileResponse(str(p), media_type="audio/wav")


@app.delete("/api/speakers/{speaker_id}")
async def delete_speaker(speaker_id: str):
    db.delete_speaker(speaker_id)
    return {"ok": True}


# ---------- Real-Time Recording WebSocket ----------

@app.websocket("/ws/realtime")
async def realtime_ws(websocket: WebSocket):
    await websocket.accept()
    session: RealtimeSession | None = None

    try:
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                break

            if msg.get("text") is not None:
                data = json.loads(msg["text"])
                action = data.get("type")
                if action == "start":
                    if session is None:
                        session = RealtimeSession(
                            title=data.get("title") or None,
                            recorded_date=data.get("recorded_date") or None,
                            dual_channel=bool(data.get("dual_channel", False)),
                        )
                    await websocket.send_json(
                        {
                            "type": "started",
                            "recording_id": session.recording_id,
                            "title": session.title,
                            "enrolled_count": len(session.enrolled_speakers),
                            "dual_channel": session.dual_channel,
                        }
                    )
                elif action == "refresh_speakers" and session is not None:
                    session.refresh_enrolled_speakers()
                    await websocket.send_json(
                        {"type": "speakers_refreshed", "enrolled_count": len(session.enrolled_speakers)}
                    )
                elif action == "stop":
                    if session is not None:
                        events, rec = await asyncio.to_thread(session.finalize)
                        for ev in events:
                            await websocket.send_json(ev)
                        srt_text = segments_to_srt(rec.get("segments", []), include_speaker=True)
                        await websocket.send_json(
                            {"type": "finalized", "recording": rec, "srt": srt_text}
                        )
                        session = None
                    break

            elif msg.get("bytes") is not None:
                if session is None:
                    session = RealtimeSession()
                    await websocket.send_json(
                        {
                            "type": "started",
                            "recording_id": session.recording_id,
                            "title": session.title,
                            "enrolled_count": len(session.enrolled_speakers),
                            "dual_channel": session.dual_channel,
                        }
                    )
                events = await asyncio.to_thread(session.feed_pcm16, msg["bytes"])
                for ev in events:
                    await websocket.send_json(ev)

    except WebSocketDisconnect:
        if session is not None:
            try:
                await asyncio.to_thread(session.finalize)
            except Exception:
                pass
    except Exception as exc:
        if session is not None:
            try:
                await asyncio.to_thread(session.finalize)
            except Exception:
                pass
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            pass


# ---------- Daily Report & To-Do ----------

@app.get("/api/reports/calendar-summary")
async def get_reports_calendar_summary():
    return db.get_calendar_summary()


@app.get("/api/reports/{report_date}")
async def get_report(report_date: str):
    report = db.get_daily_report(report_date)
    todos = db.list_todos(report_date=report_date)
    all_items = db.list_todos()
    recordings = db.list_recordings(recorded_date=report_date)
    return {
        "report_date": report_date,
        "report": report,
        "todos": todos,
        "all_items": all_items,
        "recordings": recordings,
    }


@app.post("/api/reports/{report_date}/generate")
async def generate_report(report_date: str):
    result = await asyncio.to_thread(generate_daily_report, report_date)
    recordings = db.list_recordings(recorded_date=report_date)
    all_items = db.list_todos()
    return {
        "report_date": report_date,
        "report": result["report"],
        "todos": result["todos"],
        "all_items": all_items,
        "recordings": recordings,
    }


@app.put("/api/reports/{report_date}")
async def update_report(report_date: str, req: UpdateReportRequest):
    existing = db.get_daily_report(report_date)
    summary = req.summary if req.summary is not None else (existing["summary"] if existing else "")
    markdown = req.markdown if req.markdown is not None else (existing["markdown"] if existing else "")
    completed = existing["completed_work"] if existing else []
    discussions = existing["key_discussions"] if existing else []
    mode = existing["generator_mode"] if existing else "manual"
    updated = db.save_daily_report(
        report_date=report_date,
        summary=summary,
        completed_work=completed,
        key_discussions=discussions,
        markdown=markdown,
        generator_mode=mode,
    )
    return {"report": updated}


@app.get("/api/todos")
async def get_todos(
    date: str | None = Query(None),
    mine_only: bool = Query(False),
    item_type: str | None = Query(None),
):
    return {"todos": db.list_todos(report_date=date, mine_only=mine_only, item_type=item_type)}


@app.post("/api/todos")
async def add_todo(req: CreateTodoRequest):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="待办内容不能为空")
    todo = db.create_todo(
        report_date=req.report_date or db.today_str(),
        title=req.title,
        assignee=req.assignee,
        is_mine=req.is_mine,
        priority=req.priority,
        due_hint=req.due_hint,
        recording_id=req.recording_id,
        source_quote=req.source_quote,
        item_type=req.item_type,
        scheduled_time=req.scheduled_time,
        source_recording_title=req.source_recording_title,
        source_start_sec=req.source_start_sec,
        source_end_sec=req.source_end_sec,
    )
    return {"todo": todo}


@app.patch("/api/todos/{todo_id}")
async def patch_todo(todo_id: str, req: UpdateTodoRequest):
    todo = db.update_todo(
        todo_id,
        title=req.title,
        assignee=req.assignee,
        is_mine=req.is_mine,
        priority=req.priority,
        due_hint=req.due_hint,
        status=req.status,
        item_type=req.item_type,
        scheduled_time=req.scheduled_time,
        report_date=req.report_date,
    )
    if not todo:
        raise HTTPException(status_code=404, detail="Todo not found")
    return {"todo": todo}


@app.delete("/api/todos/{todo_id}")
async def remove_todo(todo_id: str):
    db.delete_todo(todo_id)
    return {"ok": True}
