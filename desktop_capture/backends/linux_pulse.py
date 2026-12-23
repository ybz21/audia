"""
Linux native system + microphone audio capture backend.

Uses PulseAudio / PipeWire `.monitor` sources (zero virtual audio card needed):
- Auto-discovers default output sink's `.monitor` source (system/meeting audio -> channel 1)
- Auto-discovers default input microphone source (local voice -> channel 0)
- Streams 16kHz Int16 mono PCM in real time via `ffmpeg -f pulse` (or `parec` / `pw-record` fallback)
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE, TARGET_SAMPLE_WIDTH, TARGET_SR
from desktop_capture.backends import AudioDevice, CaptureBackend, ChunkCallback


def _run_cmd(cmd: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out: {' '.join(cmd)}"


class LinuxPulseBackend(CaptureBackend):
    """PulseAudio / PipeWire `.monitor` + microphone capture backend for Linux."""

    name = "linux-pulse"

    def _get_defaults(self) -> tuple[str | None, str | None]:
        """Return (default_sink_name, default_source_name) from pactl."""
        default_sink: str | None = None
        default_source: str | None = None

        rc, out, _ = _run_cmd(["pactl", "get-default-sink"])
        if rc == 0 and out.strip():
            default_sink = out.strip()

        rc, out, _ = _run_cmd(["pactl", "get-default-source"])
        if rc == 0 and out.strip():
            default_source = out.strip()

        if not default_sink or not default_source:
            rc, out, _ = _run_cmd(["pactl", "info"])
            if rc == 0:
                for line in out.splitlines():
                    if not default_sink and line.startswith("Default Sink:"):
                        default_sink = line.split(":", 1)[1].strip()
                    elif not default_source and line.startswith("Default Source:"):
                        default_source = line.split(":", 1)[1].strip()

        return default_sink, default_source

    def _get_source_descriptions(self) -> dict[str, str]:
        """Parse human-readable descriptions from `pactl list sources`."""
        rc, out, _ = _run_cmd(["pactl", "list", "sources"])
        if rc != 0:
            return {}
        descriptions: dict[str, str] = {}
        current_name: str | None = None
        for raw_line in out.splitlines():
            line = raw_line.strip()
            if line.startswith("Name:"):
                current_name = line.split(":", 1)[1].strip()
            elif line.startswith("Description:") and current_name:
                descriptions[current_name] = line.split(":", 1)[1].strip()
        return descriptions

    def list_devices(self) -> list[AudioDevice]:
        if not shutil.which("pactl"):
            return []

        default_sink, default_source = self._get_defaults()
        default_monitor = f"{default_sink}.monitor" if default_sink else None
        descriptions = self._get_source_descriptions()

        rc, out, err = _run_cmd(["pactl", "list", "short", "sources"])
        if rc != 0:
            if err.strip():
                print(
                    f"[LinuxPulse] 无法连接 PulseAudio/PipeWire 音频服务: {err.strip().splitlines()[-1]}",
                    file=sys.stderr,
                )
            return []

        devices: list[AudioDevice] = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            src_name = parts[1].strip()
            is_monitor = src_name.endswith(".monitor") or ".monitor" in src_name
            kind = "system" if is_monitor else "mic"

            sample_rate = TARGET_SR
            channels = 1
            if len(parts) >= 4:
                spec = parts[3]
                for token in spec.split():
                    if token.endswith("ch") and token[:-2].isdigit():
                        channels = int(token[:-2])
                    elif token.endswith("Hz") and token[:-2].isdigit():
                        sample_rate = int(token[:-2])

            is_default = (
                (is_monitor and default_monitor is not None and src_name == default_monitor)
                or (not is_monitor and default_source is not None and src_name == default_source)
            )
            desc = descriptions.get(src_name, src_name)
            devices.append(
                AudioDevice(
                    id=src_name,
                    name=desc,
                    kind=kind,
                    is_default=is_default,
                    sample_rate=sample_rate,
                    channels=channels,
                    backend=self.name,
                )
            )
        return devices

    def _build_capture_command(self, source_name: str, app_target: str | None = None) -> list[str]:
        """Build a subprocess command that emits 16kHz Int16 mono PCM to stdout."""
        if app_target and shutil.which("pw-record"):
            return [
                "pw-record",
                "--target",
                app_target,
                "--rate",
                str(TARGET_SR),
                "--channels",
                "1",
                "--format",
                "s16",
                "-",
            ]
        if shutil.which("ffmpeg"):
            return [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "pulse",
                "-i",
                source_name,
                "-ac",
                "1",
                "-ar",
                str(TARGET_SR),
                "-f",
                "s16le",
                "-",
            ]
        if shutil.which("parec"):
            return [
                "parec",
                "--format=s16le",
                f"--rate={TARGET_SR}",
                "--channels=1",
                f"--device={source_name}",
            ]
        raise RuntimeError(
            "未找到 ffmpeg 或 parec，请安装 ffmpeg（例如: sudo apt install ffmpeg pulseaudio-utils）"
        )

    def _stream_source(
        self,
        channel: int,
        source_name: str,
        on_chunk: ChunkCallback,
        stop_event: threading.Event,
        chunk_bytes: int,
        app_target: str | None = None,
    ) -> None:
        cmd = self._build_capture_command(source_name, app_target=app_target)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        assert proc.stdout is not None
        try:
            buf = bytearray()
            while not stop_event.is_set():
                data = proc.stdout.read(chunk_bytes - len(buf))
                if not data:
                    break
                buf.extend(data)
                if len(buf) >= chunk_bytes:
                    on_chunk(channel, bytes(buf[:chunk_bytes]))
                    del buf[:chunk_bytes]
            if buf:
                usable = len(buf) - (len(buf) % 2)
                if usable > 0:
                    on_chunk(channel, bytes(buf[:usable]))
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if proc.returncode not in (0, None, -15, -2, 255) and not stop_event.is_set():
                err_text = ""
                if proc.stderr is not None:
                    try:
                        err_text = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    except Exception:
                        pass
                if err_text:
                    print(
                        f"[LinuxPulse][ch={channel}] 采集进程退出 ({proc.returncode}): {err_text}",
                        file=sys.stderr,
                    )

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
        mic_dev, sys_dev = self.resolve_devices(mode, mic_device=mic_device, system_device=system_device)
        chunk_bytes = int(TARGET_SR * (chunk_ms / 1000.0)) * TARGET_SAMPLE_WIDTH

        threads: list[threading.Thread] = []
        if mode in ("dual", "mixed", "mic"):
            if mic_dev is None:
                if mode == "mic":
                    raise RuntimeError("未发现可用的 Linux 麦克风源，请使用 --list-devices 检查或手动指定 --mic-device")
                print("[LinuxPulse] 未发现麦克风源，将仅采集系统音频轨。", file=sys.stderr)
            else:
                print(f"[LinuxPulse] 本地麦克风轨 (ch=0): {mic_dev.name} ({mic_dev.id})", flush=True)
                t = threading.Thread(
                    target=self._stream_source,
                    args=(CHANNEL_LOCAL, mic_dev.id, on_chunk, stop_event, chunk_bytes, None),
                    daemon=True,
                )
                threads.append(t)

        if mode in ("dual", "mixed", "system"):
            if sys_dev is None and not app_target:
                raise RuntimeError(
                    "未发现 PulseAudio/PipeWire `.monitor` 系统环回源。"
                    "请确认桌面音频服务运行中，或使用 --system-device / --app 指定采集源。"
                )
            src_id = sys_dev.id if sys_dev is not None else "default"
            label = app_target or (f"{sys_dev.name} ({sys_dev.id})" if sys_dev else "default")
            print(f"[LinuxPulse] 系统会议轨 (ch=1): {label}", flush=True)
            t = threading.Thread(
                target=self._stream_source,
                args=(CHANNEL_REMOTE, src_id, on_chunk, stop_event, chunk_bytes, app_target),
                daemon=True,
            )
            threads.append(t)

        if not threads:
            raise RuntimeError("没有可启动的音频采集通道")

        for t in threads:
            t.start()
        try:
            while not stop_event.is_set() and any(t.is_alive() for t in threads):
                stop_event.wait(timeout=0.2)
        finally:
            stop_event.set()
            for t in threads:
                t.join(timeout=3.0)
