"""
macOS native system + microphone audio capture backend.

Supports zero-virtual-card capture via:
- Native Swift helper (`voxlog-audio-tap`, built from `macos_helper/VoxLogAudioTap.swift`)
  using macOS 13+ ScreenCaptureKit / macOS 14.2+ CoreAudio Process Tap (`CATapDescription`)
  with optional per-app filtering (e.g. `--app com.tencent.meeting`, `--app com.electron.lark`)
- Microphone capture via `ffmpeg -f avfoundation` (channel 0)
- Optional fallback to an explicit loopback input device (e.g. BlackHole 2ch) via `--system-device`
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE, TARGET_SAMPLE_WIDTH, TARGET_SR
from desktop_capture.backends import AudioDevice, CaptureBackend, ChunkCallback

DEFAULT_HELPER_PATH = Path(__file__).resolve().parent.parent / "macos_helper" / "voxlog-audio-tap"
HELPER_SWIFT_SRC = Path(__file__).resolve().parent.parent / "macos_helper" / "VoxLogAudioTap.swift"

KNOWN_MEETING_APPS = {
    "tencent": "com.tencent.meeting",
    "wemeet": "com.tencent.meeting",
    "腾讯会议": "com.tencent.meeting",
    "feishu": "com.electron.lark",
    "lark": "com.electron.lark",
    "飞书": "com.electron.lark",
    "dingtalk": "com.alibaba.DingTalkMac",
    "钉钉": "com.alibaba.DingTalkMac",
    "zoom": "us.zoom.xos",
}


class MacOSCaptureBackend(CaptureBackend):
    """macOS CoreAudio Process Tap / ScreenCaptureKit + AVFoundation Mic backend."""

    name = "macos-native"

    def __init__(self, helper_path: str | None = None):
        self.helper_path = Path(helper_path) if helper_path else DEFAULT_HELPER_PATH

    def _find_helper_binary(self) -> Path | None:
        if self.helper_path.exists() and os.access(self.helper_path, os.X_OK):
            return self.helper_path
        in_path = shutil.which("voxlog-audio-tap")
        if in_path:
            return Path(in_path)
        return None

    def list_devices(self) -> list[AudioDevice]:
        devices: list[AudioDevice] = []
        helper = self._find_helper_binary()

        # 1. Advertise native CoreAudio Process Tap / ScreenCaptureKit virtual system source
        devices.append(
            AudioDevice(
                id="native-tap",
                name=(
                    "macOS 原生系统音频 (CoreAudio Tap / ScreenCaptureKit)"
                    if helper
                    else "macOS 原生系统音频 (需先编译 macos_helper/VoxLogAudioTap.swift)"
                ),
                kind="system",
                is_default=True,
                sample_rate=TARGET_SR,
                channels=1,
                backend=self.name,
                extra={"helper_ready": helper is not None},
            )
        )

        # 2. Enumerate AVFoundation audio input devices via ffmpeg
        if shutil.which("ffmpeg"):
            proc = subprocess.run(
                ["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                capture_output=True,
                text=True,
                check=False,
            )
            in_audio_section = False
            first_mic = True
            for line in (proc.stderr or "").splitlines():
                if "AVFoundation audio devices:" in line:
                    in_audio_section = True
                    continue
                if not in_audio_section:
                    continue
                m = re.search(r"\[(\d+)\]\s+(.+)$", line)
                if not m:
                    continue
                idx, name = m.group(1), m.group(2).strip()
                is_loopback = any(k in name.lower() for k in ("blackhole", "loopback", "soundflower"))
                devices.append(
                    AudioDevice(
                        id=idx,
                        name=name,
                        kind="system" if is_loopback else "mic",
                        is_default=(not is_loopback and first_mic),
                        sample_rate=TARGET_SR,
                        channels=1,
                        backend=self.name,
                        extra={"avfoundation_index": idx},
                    )
                )
                if not is_loopback:
                    first_mic = False

        return devices

    def _stream_subprocess(
        self,
        channel: int,
        cmd: list[str],
        on_chunk: ChunkCallback,
        stop_event: threading.Event,
        chunk_bytes: int,
    ) -> None:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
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
                err = ""
                if proc.stderr is not None:
                    try:
                        err = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    except Exception:
                        pass
                if err:
                    print(f"[macOS][ch={channel}] 采集进程异常: {err}", file=sys.stderr)

    def _resolve_app_bundle(self, app_target: str | None) -> str | None:
        if not app_target:
            return None
        key = app_target.strip().lower()
        return KNOWN_MEETING_APPS.get(key, app_target.strip())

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
            if not shutil.which("ffmpeg"):
                raise RuntimeError("macOS 麦克风采集需要 ffmpeg（brew install ffmpeg）")
            mic_idx = mic_dev.id if mic_dev is not None else "0"
            mic_name = mic_dev.name if mic_dev is not None else f"AVFoundation:{mic_idx}"
            print(f"[macOS] 本地麦克风轨 (ch=0): [{mic_idx}] {mic_name}", flush=True)
            mic_cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "avfoundation",
                "-i",
                f":{mic_idx}",
                "-ac",
                "1",
                "-ar",
                str(TARGET_SR),
                "-f",
                "s16le",
                "-",
            ]
            threads.append(
                threading.Thread(
                    target=self._stream_subprocess,
                    args=(CHANNEL_LOCAL, mic_cmd, on_chunk, stop_event, chunk_bytes),
                    daemon=True,
                )
            )

        if mode in ("dual", "mixed", "system"):
            use_avfoundation_loopback = (
                sys_dev is not None
                and sys_dev.id != "native-tap"
                and sys_dev.id.isdigit()
            )
            if use_avfoundation_loopback:
                assert sys_dev is not None
                print(f"[macOS] 系统音频轨 (ch=1, AVFoundation): [{sys_dev.id}] {sys_dev.name}", flush=True)
                sys_cmd = [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "avfoundation",
                    "-i",
                    f":{sys_dev.id}",
                    "-ac",
                    "1",
                    "-ar",
                    str(TARGET_SR),
                    "-f",
                    "s16le",
                    "-",
                ]
            else:
                helper = self._find_helper_binary()
                if helper is None:
                    raise RuntimeError(
                        "未找到已编译的 macOS 原生音频采集助手 `voxlog-audio-tap`。\n"
                        "请在 macOS 13+ 上执行以下命令编译（无需虚拟声卡）：\n"
                        f"  swiftc -O -framework ScreenCaptureKit -framework CoreMedia "
                        f"-framework AVFoundation {HELPER_SWIFT_SRC} -o {DEFAULT_HELPER_PATH}\n"
                        "或者使用 --system-device <BlackHole设备序号> 回退到虚拟声卡模式。"
                    )
                bundle = self._resolve_app_bundle(app_target)
                sys_cmd = [str(helper), "--sample-rate", str(TARGET_SR)]
                if bundle:
                    sys_cmd.extend(["--app", bundle])
                label = f"app={bundle}" if bundle else "整机系统音频"
                print(f"[macOS] 系统会议轨 (ch=1, Native Tap/SCK): {label}", flush=True)

            threads.append(
                threading.Thread(
                    target=self._stream_subprocess,
                    args=(CHANNEL_REMOTE, sys_cmd, on_chunk, stop_event, chunk_bytes),
                    daemon=True,
                )
            )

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
