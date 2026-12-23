"""Lightweight PCM16 resampling, downmixing, and dual-track mixing helpers."""

from __future__ import annotations

import numpy as np

from desktop_capture import TARGET_SR


def pcm16_to_16k_mono(
    raw_pcm: bytes,
    src_sr: int,
    src_channels: int = 1,
    dst_sr: int = TARGET_SR,
) -> bytes:
    """Convert interleaved Int16 PCM from (src_sr, src_channels) to (dst_sr, mono Int16)."""
    if not raw_pcm:
        return b""
    usable = len(raw_pcm) - (len(raw_pcm) % (2 * max(1, src_channels)))
    if usable <= 0:
        return b""
    samples = np.frombuffer(raw_pcm[:usable], dtype=np.int16).astype(np.float32)
    if src_channels > 1:
        samples = samples.reshape(-1, src_channels).mean(axis=1)

    if src_sr != dst_sr and len(samples) > 1:
        dst_len = max(1, int(round(len(samples) * dst_sr / float(src_sr))))
        x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
        samples = np.interp(x_new, x_old, samples)

    return np.clip(np.round(samples), -32768, 32767).astype(np.int16).tobytes()


def mix_pcm16_frames(frame_a: bytes, frame_b: bytes) -> bytes:
    """Mix two 16kHz Int16 mono PCM frames of possibly different lengths with saturation clipping."""
    if not frame_a:
        return frame_b
    if not frame_b:
        return frame_a
    a = np.frombuffer(frame_a[: len(frame_a) - (len(frame_a) % 2)], dtype=np.int16).astype(np.int32)
    b = np.frombuffer(frame_b[: len(frame_b) - (len(frame_b) % 2)], dtype=np.int16).astype(np.int32)
    max_len = max(len(a), len(b))
    out = np.zeros(max_len, dtype=np.int32)
    out[: len(a)] += a
    out[: len(b)] += b
    return np.clip(out, -32768, 32767).astype(np.int16).tobytes()
