import subprocess
from pathlib import Path
import numpy as np
import soundfile as sf


TARGET_SR = 16000


def convert_to_wav_16k(input_path: Path, output_path: Path) -> float:
    """Convert any ffmpeg-supported audio file to 16kHz mono PCM16 WAV and return duration in seconds."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        str(TARGET_SR),
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg conversion failed: {res.stderr.strip()}")
    info = sf.info(str(output_path))
    return float(info.duration)


def load_audio_16k(wav_path: Path) -> tuple[np.ndarray, int]:
    """Load a 16kHz mono WAV as float32 numpy array in [-1, 1]."""
    audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != TARGET_SR:
        # Fallback resample using scipy if needed
        from scipy.signal import resample_poly
        import math

        g = math.gcd(sr, TARGET_SR)
        audio = resample_poly(audio, TARGET_SR // g, sr // g).astype(np.float32)
        sr = TARGET_SR
    return audio, sr


def save_audio_snippet(
    audio: np.ndarray,
    sr: int,
    start_sec: float,
    end_sec: float,
    output_path: Path,
    max_duration: float = 8.0,
) -> Path:
    """Save a short audio snippet for speaker preview in the UI."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    start_idx = max(0, int(start_sec * sr))
    end_idx = min(len(audio), int(min(end_sec, start_sec + max_duration) * sr))
    if end_idx <= start_idx:
        end_idx = min(len(audio), start_idx + int(1.0 * sr))
    clip = audio[start_idx:end_idx]
    sf.write(str(output_path), clip, sr, subtype="PCM_16")
    return output_path
