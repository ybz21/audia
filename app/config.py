import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("LISTENER_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "audio"
SNIPPET_DIR = DATA_DIR / "snippets"
MODEL_DIR = DATA_DIR / "models"
DB_PATH = DATA_DIR / "listener.db"

for d in (DATA_DIR, UPLOAD_DIR, SNIPPET_DIR, MODEL_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Use hf-mirror by default in CN environments if HF_ENDPOINT is not explicitly set
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# ASR settings: default to local GPU Qwen3-ASR-0.6B (with faster-whisper fallback)
ASR_BACKEND = os.environ.get("ASR_BACKEND", "qwen3")  # "qwen3" | "faster-whisper"
QWEN_ASR_MODEL = os.environ.get("QWEN_ASR_MODEL", "Qwen/Qwen3-ASR-0.6B")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "auto")
WHISPER_COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "auto")
WHISPER_LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "")  # empty = auto detect (zh/en)

# Dual-model ensemble speaker embedding (ERes2Net-Large 512d + CAM++ Zh+En Advanced 192d = 704d)
SPEAKER_PRIMARY_MODEL_NAME = "3dspeaker_speech_eres2net_large_sv_zh-cn_3dspeaker_16k.onnx"
SPEAKER_PRIMARY_MODEL_URL = (
    "https://hf-mirror.com/csukuangfj/speaker-embedding-models/resolve/main/"
    "3dspeaker_speech_eres2net_large_sv_zh-cn_3dspeaker_16k.onnx"
)
SPEAKER_PRIMARY_MODEL_PATH = MODEL_DIR / SPEAKER_PRIMARY_MODEL_NAME

SPEAKER_SECONDARY_MODEL_NAME = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
SPEAKER_SECONDARY_MODEL_URL = (
    "https://hf-mirror.com/csukuangfj/speaker-embedding-models/resolve/main/"
    "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
)
SPEAKER_SECONDARY_MODEL_PATH = MODEL_DIR / SPEAKER_SECONDARY_MODEL_NAME

# Backward-compatible alias
SPEAKER_MODEL_PATH = SPEAKER_PRIMARY_MODEL_PATH

# Neural Speech Denoiser (GTCRN via sherpa-onnx)
DENOISER_MODEL_NAME = "gtcrn_simple.onnx"
DENOISER_MODEL_URL = (
    "https://hf-mirror.com/OpenVoiceOS-Model-Exports/gtcrn/resolve/main/gtcrn_simple.onnx"
)
DENOISER_MODEL_PATH = MODEL_DIR / DENOISER_MODEL_NAME

# Audio enhancement default
DEFAULT_ENABLE_AUDIO_ENHANCEMENT = True

# Recognition & clustering thresholds (calibrated for 704-dim ensemble + KNN)
DEFAULT_SPEAKER_MATCH_THRESHOLD = float(os.environ.get("SPEAKER_MATCH_THRESHOLD", "0.48"))
DEFAULT_CLUSTER_DISTANCE_THRESHOLD = float(os.environ.get("CLUSTER_DISTANCE_THRESHOLD", "0.52"))

# Default local LLM endpoint for daily report & To-Do extraction
DEFAULT_LLM_BASE_URL = os.environ.get(
    "LLM_BASE_URL", os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:8888/v1")
)
DEFAULT_LLM_API_KEY = os.environ.get("LLM_API_KEY", os.environ.get("OPENAI_API_KEY", "EMPTY"))
DEFAULT_LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen4-35B-A3B-FP8")

SPEAKER_COLORS = [
    "#3b82f6",
    "#10b981",
    "#f59e0b",
    "#ef4444",
    "#8b5cf6",
    "#ec4899",
    "#06b6d4",
    "#84cc16",
    "#f97316",
    "#6366f1",
]
