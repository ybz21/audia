import threading
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.config import (
    ASR_BACKEND,
    QWEN_ASR_MODEL,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODEL,
)


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str


def segment_speech_vad(
    audio: np.ndarray,
    sr: int = 16000,
    frame_ms: int = 30,
    min_speech_sec: float = 0.4,
    min_silence_sec: float = 0.55,
    max_segment_sec: float = 15.0,
    pad_sec: float = 0.15,
) -> list[tuple[float, float]]:
    """
    Lightweight adaptive energy VAD for splitting audio into clean utterance segments
    with accurate timestamps (ideal for SRT + per-utterance speaker diarization).
    """
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    total_sec = len(samples) / sr
    if total_sec < 0.2:
        return []

    frame_len = int(sr * frame_ms / 1000)
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return [(0.0, total_sec)]

    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)

    # Adaptive threshold based on noise floor & signal peak
    noise_floor = float(np.percentile(rms, 15))
    peak = float(np.percentile(rms, 95))
    if peak < 0.003:
        return []
    thresh = max(0.008, noise_floor * 2.5, peak * 0.12)
    thresh = min(thresh, peak * 0.45)

    is_speech = rms >= thresh
    min_silence_frames = max(1, int(min_silence_sec * 1000 / frame_ms))
    min_speech_frames = max(1, int(min_speech_sec * 1000 / frame_ms))
    max_seg_frames = max(1, int(max_segment_sec * 1000 / frame_ms))

    # Extract raw speech spans, bridging short silences
    spans: list[tuple[int, int]] = []
    in_seg = False
    seg_start = 0
    sil_count = 0
    last_speech = 0

    for i, sp in enumerate(is_speech):
        if sp:
            if not in_seg:
                in_seg = True
                seg_start = i
            last_speech = i
            sil_count = 0
            if (i - seg_start) >= max_seg_frames:
                spans.append((seg_start, i))
                in_seg = False
                sil_count = 0
        else:
            if in_seg:
                sil_count += 1
                if sil_count >= min_silence_frames:
                    if (last_speech - seg_start + 1) >= min_speech_frames:
                        spans.append((seg_start, last_speech + 1))
                    in_seg = False
                    sil_count = 0

    if in_seg and (last_speech - seg_start + 1) >= min_speech_frames:
        spans.append((seg_start, last_speech + 1))

    if not spans:
        return [(0.0, total_sec)]

    result: list[tuple[float, float]] = []
    for s_f, e_f in spans:
        s_t = max(0.0, s_f * frame_ms / 1000.0 - pad_sec)
        e_t = min(total_sec, e_f * frame_ms / 1000.0 + pad_sec)
        if result and s_t < result[-1][1]:
            s_t = result[-1][1]
        if e_t - s_t >= 0.25:
            result.append((s_t, e_t))
    return result


def _map_qwen_language(lang: str | None) -> str | None:
    if not lang:
        return None
    low = lang.strip().lower()
    if low in ("", "auto"):
        return None
    mapping = {
        "zh": "Chinese",
        "chinese": "Chinese",
        "en": "English",
        "english": "English",
        "ja": "Japanese",
        "ko": "Korean",
    }
    return mapping.get(low, lang)


class ASREngine:
    """
    Unified local GPU ASR engine:
    - Primary: Qwen/Qwen3-ASR-0.6B on local NVIDIA CUDA GPU (bfloat16)
    - Fallback: faster-whisper (CUDA/CPU)
    """

    def __init__(self, backend: str = ASR_BACKEND):
        self.backend = backend
        self.model_size = QWEN_ASR_MODEL if backend == "qwen3" else WHISPER_MODEL
        self.active_device: str = "unloaded"
        self._qwen_model = None
        self._whisper_model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._qwen_model is not None or self._whisper_model is not None:
            return
        with self._lock:
            if self._qwen_model is not None or self._whisper_model is not None:
                return

            if self.backend == "qwen3":
                try:
                    import torch
                    from qwen_asr import Qwen3ASRModel

                    use_cuda = torch.cuda.is_available()
                    if use_cuda:
                        major, _minor = torch.cuda.get_device_capability(0)
                        # Ampere+ (sm_80+) supports native bfloat16; Pascal/Turing (e.g. Tesla P4 sm_61) uses float32
                        dtype = torch.bfloat16 if major >= 8 else torch.float32
                    else:
                        dtype = torch.float32
                    device_map = "cuda:0" if use_cuda else "cpu"
                    self._qwen_model = Qwen3ASRModel.from_pretrained(
                        QWEN_ASR_MODEL,
                        dtype=dtype,
                        device_map=device_map,
                        max_new_tokens=256,
                    )
                    self.model_size = QWEN_ASR_MODEL
                    self.active_device = f"qwen3:{device_map}"
                    return
                except Exception as exc:
                    print(f"[ASREngine] Qwen3-ASR load failed ({exc}), falling back to faster-whisper")

            from faster_whisper import WhisperModel

            candidates: list[tuple[str, str]] = []
            if WHISPER_DEVICE == "auto":
                candidates.append(("cuda", "float16" if WHISPER_COMPUTE_TYPE == "auto" else WHISPER_COMPUTE_TYPE))
                candidates.append(("cpu", "int8" if WHISPER_COMPUTE_TYPE == "auto" else WHISPER_COMPUTE_TYPE))
            else:
                ct = WHISPER_COMPUTE_TYPE
                if ct == "auto":
                    ct = "float16" if WHISPER_DEVICE == "cuda" else "int8"
                candidates.append((WHISPER_DEVICE, ct))

            last_err: Exception | None = None
            for dev, ct in candidates:
                try:
                    self._whisper_model = WhisperModel(WHISPER_MODEL, device=dev, compute_type=ct)
                    self.model_size = WHISPER_MODEL
                    self.active_device = f"whisper:{dev}:{ct}"
                    return
                except Exception as exc:
                    last_err = exc
            raise RuntimeError(f"Failed to load any ASR model: {last_err}")

    def _transcribe_qwen_array(
        self,
        audio: np.ndarray,
        language: str | None = None,
        vad_filter: bool = True,
    ) -> tuple[list[TranscriptSegment], dict[str, Any]]:
        sr = 16000
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        total_sec = len(samples) / sr
        q_lang = _map_qwen_language(language)

        if vad_filter and total_sec > 2.0:
            spans = segment_speech_vad(samples, sr=sr)
        else:
            spans = [(0.0, total_sec)] if total_sec >= 0.25 else []

        results: list[TranscriptSegment] = []
        detected_lang = q_lang or "Chinese"

        with self._lock:
            for start_sec, end_sec in spans:
                s_i = max(0, int(start_sec * sr))
                e_i = min(len(samples), int(end_sec * sr))
                clip = samples[s_i:e_i]
                if len(clip) < int(sr * 0.25):
                    continue
                out = self._qwen_model.transcribe(
                    audio=(clip, sr),
                    language=q_lang,
                )
                if not out:
                    continue
                item = out[0]
                text = (getattr(item, "text", "") or "").strip()
                if getattr(item, "language", None):
                    detected_lang = item.language
                if text:
                    results.append(TranscriptSegment(start=float(start_sec), end=float(end_sec), text=text))

        return results, {"language": detected_lang, "duration": total_sec}

    def transcribe_array(
        self,
        audio: np.ndarray,
        language: str | None = None,
        vad_filter: bool = True,
        beam_size: int = 5,
    ) -> tuple[list[TranscriptSegment], dict[str, Any]]:
        self._load()
        if self._qwen_model is not None:
            return self._transcribe_qwen_array(audio, language=language, vad_filter=vad_filter)

        lang = language.strip() if language else None
        if lang == "":
            lang = None

        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        segments_iter, info = self._whisper_model.transcribe(
            samples,
            language=lang,
            beam_size=beam_size,
            vad_filter=vad_filter,
            vad_parameters={"min_silence_duration_ms": 400},
            condition_on_previous_text=True,
        )
        results: list[TranscriptSegment] = []
        for seg in segments_iter:
            txt = (seg.text or "").strip()
            if not txt:
                continue
            results.append(TranscriptSegment(start=float(seg.start), end=float(seg.end), text=txt))

        meta = {
            "language": getattr(info, "language", lang or "zh"),
            "language_probability": float(getattr(info, "language_probability", 0.0)),
            "duration": float(getattr(info, "duration", len(samples) / 16000.0)),
        }
        return results, meta


asr_engine = ASREngine()
