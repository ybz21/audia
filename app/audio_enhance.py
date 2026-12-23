import threading
from pathlib import Path

import httpx
import numpy as np
from scipy.signal import butter, sosfiltfilt

from app.config import DENOISER_MODEL_PATH, DENOISER_MODEL_URL


class AudioEnhancer:
    """
    Speech denoising and enhancement pipeline for 16kHz mono audio:
    1. DC offset removal + 80Hz 4th-order Butterworth high-pass filter (removes hum & rumble)
    2. Neural speech denoising via sherpa-onnx GTCRN (removes fan/keyboard/ambient noise)
    3. Speech-aware AGC loudness normalization (-21 dBFS target) + soft-knee tanh peak limiter
    """

    def __init__(self, model_path: Path = DENOISER_MODEL_PATH):
        self.model_path = model_path
        self._denoiser = None
        self._lock = threading.Lock()
        self.active_mode: str = "unloaded"

    def ensure_model(self) -> Path:
        if self.model_path.exists() and self.model_path.stat().st_size > 100_000:
            return self.model_path
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.model_path.with_suffix(".onnx.tmp")
        with httpx.stream("GET", DENOISER_MODEL_URL, follow_redirects=True, timeout=120.0) as resp:
            resp.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=1024 * 64):
                    f.write(chunk)
        tmp_path.replace(self.model_path)
        return self.model_path

    def _load(self) -> None:
        if self._denoiser is not None:
            return
        with self._lock:
            if self._denoiser is not None:
                return
            try:
                import sherpa_onnx

                model_file = self.ensure_model()
                cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(
                    model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                        gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
                            model=str(model_file)
                        ),
                        num_threads=2,
                        provider="cpu",
                    )
                )
                self._denoiser = sherpa_onnx.OfflineSpeechDenoiser(cfg)
                self.active_mode = "gtcrn+hpf+agc"
            except Exception as exc:
                print(f"[AudioEnhancer] GTCRN load failed ({exc}), using DSP hpf+agc fallback")
                self._denoiser = None
                self.active_mode = "dsp:hpf+agc"

    @staticmethod
    def _highpass_filter(samples: np.ndarray, sr: int = 16000, cutoff_hz: float = 80.0) -> np.ndarray:
        if len(samples) < 64:
            return samples
        samples = samples - float(np.mean(samples))
        sos = butter(4, cutoff_hz, btype="highpass", fs=sr, output="sos")
        return sosfiltfilt(sos, samples).astype(np.float32)

    @staticmethod
    def _agc_normalize(
        samples: np.ndarray,
        target_rms: float = 0.09,
        max_gain: float = 4.0,
    ) -> np.ndarray:
        if len(samples) < 160:
            return samples
        # Estimate speech RMS from top 35% energy frames so silence doesn't distort gain
        frame_len = 320  # 20ms @ 16kHz
        n_frames = len(samples) // frame_len
        if n_frames >= 3:
            frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
            frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
            thresh = float(np.percentile(frame_rms, 65))
            active = frame_rms[frame_rms >= max(thresh, 1e-4)]
            speech_rms = float(np.mean(active)) if len(active) > 0 else float(np.mean(frame_rms))
        else:
            speech_rms = float(np.sqrt(np.mean(samples * samples) + 1e-12))

        if speech_rms < 1e-4:
            return samples

        gain = min(max_gain, max(0.25, target_rms / speech_rms))
        boosted = samples * gain
        # Soft-knee tanh peak limiter to avoid harsh clipping
        peak = float(np.max(np.abs(boosted)))
        if peak > 0.92:
            boosted = np.tanh(boosted / 0.92) * 0.92
        return boosted.astype(np.float32)

    def enhance(self, audio: np.ndarray, sr: int = 16000) -> np.ndarray:
        """Denoise and enhance 16kHz mono float32 audio while preserving exact sample length."""
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        orig_len = len(samples)
        if orig_len < int(sr * 0.1):
            return samples

        # Skip pure silence
        if float(np.sqrt(np.mean(samples * samples))) < 1e-5:
            return samples

        self._load()

        # 1. Remove DC offset & sub-80Hz low-frequency noise
        cleaned = self._highpass_filter(samples, sr=sr, cutoff_hz=80.0)

        # 2. Neural GTCRN speech denoising (process in <=30s chunks to keep memory/latency low)
        if self._denoiser is not None:
            chunk_len = sr * 30
            out_parts: list[np.ndarray] = []
            with self._lock:
                for start in range(0, len(cleaned), chunk_len):
                    seg = cleaned[start : start + chunk_len]
                    # Pad slightly so GTCRN STFT frame rounding doesn't truncate speech tail
                    pad = 512
                    seg_padded = np.pad(seg, (0, pad), mode="constant")
                    denoised = self._denoiser(seg_padded.tolist(), sr)
                    arr = np.asarray(denoised.samples, dtype=np.float32)
                    if len(arr) >= len(seg):
                        arr = arr[: len(seg)]
                    else:
                        arr = np.pad(arr, (0, len(seg) - len(arr)), mode="constant")
                    out_parts.append(arr)
            cleaned = np.concatenate(out_parts, axis=0)

        # 3. Speech-aware AGC loudness normalization + soft peak limiter
        enhanced = self._agc_normalize(cleaned)

        # Ensure exact original length so timestamps stay 100% aligned
        if len(enhanced) > orig_len:
            enhanced = enhanced[:orig_len]
        elif len(enhanced) < orig_len:
            enhanced = np.pad(enhanced, (0, orig_len - len(enhanced)), mode="constant")
        return enhanced.astype(np.float32)


audio_enhancer = AudioEnhancer()
