"""
Windows native WASAPI Loopback + Microphone audio capture backend.

Uses `PyAudioWPatch` (zero virtual audio card needed):
- Auto-discovers default WASAPI speaker/headset output and its corresponding WASAPI Loopback device
  (captures Tencent Meeting, Feishu/Lark, DingTalk, browser audio natively -> channel 1)
- Auto-discovers default WASAPI microphone input (local voice -> channel 0)
- Simultaneously captures both tracks, downmixes to mono, resamples to 16kHz Int16 PCM
"""

from __future__ import annotations

import sys
import threading
from typing import Any

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE, TARGET_SR
from desktop_capture.audio_resample import pcm16_to_16k_mono
from desktop_capture.backends import AudioDevice, CaptureBackend, ChunkCallback


def _import_pyaudio() -> Any:
    try:
        import pyaudiowpatch as pyaudio  # type: ignore[import-not-found]
        return pyaudio
    except ImportError as exc:
        raise RuntimeError(
            "Windows WASAPI Loopback 需要安装 PyAudioWPatch：\n"
            "  pip install PyAudioWPatch"
        ) from exc


class WindowsWasapiBackend(CaptureBackend):
    """WASAPI Loopback (system/meeting) + WASAPI Mic capture backend for Windows 10/11."""

    name = "windows-wasapi"

    def list_devices(self) -> list[AudioDevice]:
        pyaudio = _import_pyaudio()
        p = pyaudio.PyAudio()
        devices: list[AudioDevice] = []
        try:
            wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            wasapi_idx = wasapi_info["index"]
            default_in_idx = wasapi_info.get("defaultInputDevice", -1)
            default_out_idx = wasapi_info.get("defaultOutputDevice", -1)

            default_out_name = ""
            if default_out_idx is not None and default_out_idx >= 0:
                try:
                    default_out_name = p.get_device_info_by_index(default_out_idx).get("name", "")
                except Exception:
                    default_out_name = ""

            # 1. Enumerate WASAPI Loopback devices (system/meeting output capture)
            seen_loopback_indices: set[int] = set()
            if hasattr(p, "get_loopback_device_info_generator"):
                for dev in p.get_loopback_device_info_generator():
                    idx = int(dev["index"])
                    seen_loopback_indices.add(idx)
                    name = str(dev.get("name", f"Loopback {idx}"))
                    is_default = bool(default_out_name and default_out_name in name)
                    devices.append(
                        AudioDevice(
                            id=str(idx),
                            name=name,
                            kind="system",
                            is_default=is_default,
                            sample_rate=int(dev.get("defaultSampleRate", 48000)),
                            channels=max(1, int(dev.get("maxInputChannels", 2))),
                            backend=self.name,
                            extra={"device_index": idx, "is_loopback": True},
                        )
                    )

            # 2. Enumerate WASAPI microphone input devices
            for idx in range(p.get_device_count()):
                if idx in seen_loopback_indices:
                    continue
                dev = p.get_device_info_by_index(idx)
                if dev.get("hostApi") != wasapi_idx:
                    continue
                if dev.get("isLoopbackDevice"):
                    name = str(dev.get("name", f"Loopback {idx}"))
                    is_default = bool(default_out_name and default_out_name in name)
                    devices.append(
                        AudioDevice(
                            id=str(idx),
                            name=name,
                            kind="system",
                            is_default=is_default,
                            sample_rate=int(dev.get("defaultSampleRate", 48000)),
                            channels=max(1, int(dev.get("maxInputChannels", 2))),
                            backend=self.name,
                            extra={"device_index": idx, "is_loopback": True},
                        )
                    )
                elif int(dev.get("maxInputChannels", 0)) > 0:
                    devices.append(
                        AudioDevice(
                            id=str(idx),
                            name=str(dev.get("name", f"Mic {idx}")),
                            kind="mic",
                            is_default=(idx == default_in_idx),
                            sample_rate=int(dev.get("defaultSampleRate", 48000)),
                            channels=max(1, int(dev.get("maxInputChannels", 1))),
                            backend=self.name,
                            extra={"device_index": idx, "is_loopback": False},
                        )
                    )
        finally:
            p.terminate()

        return devices

    def _capture_device_thread(
        self,
        pyaudio_mod: Any,
        pa_instance: Any,
        channel: int,
        dev: AudioDevice,
        on_chunk: ChunkCallback,
        stop_event: threading.Event,
        chunk_ms: int,
    ) -> None:
        dev_idx = int(dev.extra.get("device_index", int(dev.id)))
        src_sr = max(8000, int(dev.sample_rate or 48000))
        src_ch = max(1, min(2, int(dev.channels or 1)))
        frames_per_buffer = max(256, int(src_sr * (chunk_ms / 1000.0)))

        stream = pa_instance.open(
            format=pyaudio_mod.paInt16,
            channels=src_ch,
            rate=src_sr,
            input=True,
            input_device_index=dev_idx,
            frames_per_buffer=frames_per_buffer,
        )
        try:
            while not stop_event.is_set():
                try:
                    raw = stream.read(frames_per_buffer, exception_on_overflow=False)
                except Exception as exc:
                    if stop_event.is_set():
                        break
                    print(f"[WindowsWASAPI][ch={channel}] 读取警告: {exc}", file=sys.stderr)
                    continue
                pcm16 = pcm16_to_16k_mono(raw, src_sr=src_sr, src_channels=src_ch, dst_sr=TARGET_SR)
                if pcm16:
                    on_chunk(channel, pcm16)
        finally:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass

    def run_capture(
        self,
        *,
        mode: str,
        on_chunk: ChunkCallback,
        stop_event: threading.Event,
        mic_device: str | None = None,
        system_device: str | None = None,
        app_target: str | None = None,
        chunk_ms: int = 200,
    ) -> None:
        if app_target:
            print(
                f"[WindowsWASAPI] 提示: WASAPI Loopback 默认捕获系统音频输出（含 {app_target}）；"
                "如需严格单进程隔离可结合 Windows Process Loopback。",
                file=sys.stderr,
            )

        pyaudio = _import_pyaudio()
        mic_dev, sys_dev = self.resolve_devices(mode, mic_device=mic_device, system_device=system_device)

        pa = pyaudio.PyAudio()
        threads: list[threading.Thread] = []
        try:
            if mode in ("dual", "mixed", "mic"):
                if mic_dev is None:
                    if mode == "mic":
                        raise RuntimeError("未找到可用的 Windows 麦克风设备，请使用 --list-devices 检查")
                    print("[WindowsWASAPI] 未找到麦克风设备，将仅采集系统环回轨。", file=sys.stderr)
                else:
                    print(f"[WindowsWASAPI] 本地麦克风轨 (ch=0): [{mic_dev.id}] {mic_dev.name}", flush=True)
                    threads.append(
                        threading.Thread(
                            target=self._capture_device_thread,
                            args=(pyaudio, pa, CHANNEL_LOCAL, mic_dev, on_chunk, stop_event, chunk_ms),
                            daemon=True,
                        )
                    )

            if mode in ("dual", "mixed", "system"):
                if sys_dev is None:
                    raise RuntimeError("未找到可用的 WASAPI Loopback 设备，请使用 --list-devices 检查")
                print(f"[WindowsWASAPI] 系统会议轨 (ch=1): [{sys_dev.id}] {sys_dev.name}", flush=True)
                threads.append(
                    threading.Thread(
                        target=self._capture_device_thread,
                        args=(pyaudio, pa, CHANNEL_REMOTE, sys_dev, on_chunk, stop_event, chunk_ms),
                        daemon=True,
                    )
                )

            if not threads:
                raise RuntimeError("没有可启动的音频采集通道")

            for t in threads:
                t.start()
            while not stop_event.is_set() and any(t.is_alive() for t in threads):
                stop_event.wait(timeout=0.2)
        finally:
            stop_event.set()
            for t in threads:
                t.join(timeout=3.0)
            pa.terminate()
