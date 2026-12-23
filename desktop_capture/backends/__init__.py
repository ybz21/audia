"""Cross-platform audio capture backend abstractions and platform selector."""

from __future__ import annotations

import platform
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE

# Callback signature: (channel_id: int, pcm16_16k_mono_bytes: bytes) -> None
ChunkCallback = Callable[[int, bytes], None]


@dataclass
class AudioDevice:
    """Unified audio device descriptor across Windows, macOS, and Linux."""

    id: str
    name: str
    kind: str  # "mic" | "system" | "app"
    is_default: bool = False
    sample_rate: int = 16000
    channels: int = 1
    backend: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class CaptureBackend(ABC):
    """Abstract base class for platform-specific native system + mic audio capture."""

    name: str = "base"

    @abstractmethod
    def list_devices(self) -> list[AudioDevice]:
        """List available microphone and system loopback devices."""

    def resolve_devices(
        self,
        mode: str,
        mic_device: str | None = None,
        system_device: str | None = None,
    ) -> tuple[AudioDevice | None, AudioDevice | None]:
        """Resolve requested or default (mic, system) devices for the given capture mode."""
        devices = self.list_devices()
        mics = [d for d in devices if d.kind == "mic"]
        systems = [d for d in devices if d.kind == "system"]

        chosen_mic: AudioDevice | None = None
        chosen_sys: AudioDevice | None = None

        if mode in ("dual", "mixed", "mic"):
            chosen_mic = self._match_device(mics, mic_device)
            if chosen_mic is None and mic_device:
                chosen_mic = AudioDevice(id=mic_device, name=mic_device, kind="mic", backend=self.name)

        if mode in ("dual", "mixed", "system"):
            chosen_sys = self._match_device(systems, system_device)
            if chosen_sys is None and system_device:
                chosen_sys = AudioDevice(id=system_device, name=system_device, kind="system", backend=self.name)

        return chosen_mic, chosen_sys

    @staticmethod
    def _match_device(devices: list[AudioDevice], selector: str | None) -> AudioDevice | None:
        if not devices:
            return None
        if not selector:
            for d in devices:
                if d.is_default:
                    return d
            return devices[0]
        sel_lower = selector.lower()
        for d in devices:
            if d.id == selector or d.id.lower() == sel_lower:
                return d
        for d in devices:
            if sel_lower in d.name.lower() or sel_lower in d.id.lower():
                return d
        return None

    @abstractmethod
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
        """Start capturing audio and invoke on_chunk(channel, pcm16_bytes) until stop_event is set."""


def get_backend(platform_override: str | None = None, **kwargs: Any) -> CaptureBackend:
    """Return the native CaptureBackend for the current (or overridden) operating system."""
    sys_name = (platform_override or platform.system()).strip().lower()
    if sys_name.startswith("win"):
        from desktop_capture.backends.windows_wasapi import WindowsWasapiBackend

        return WindowsWasapiBackend()
    if sys_name in ("darwin", "macos", "osx"):
        from desktop_capture.backends.macos_capture import MacOSCaptureBackend

        return MacOSCaptureBackend(helper_path=kwargs.get("macos_helper"))
    if sys_name.startswith("linux"):
        from desktop_capture.backends.linux_pulse import LinuxPulseBackend

        return LinuxPulseBackend()
    raise RuntimeError(f"Unsupported platform: {sys_name}")


__all__ = [
    "AudioDevice",
    "CaptureBackend",
    "ChunkCallback",
    "CHANNEL_LOCAL",
    "CHANNEL_REMOTE",
    "get_backend",
]
