#!/usr/bin/env python3
"""
VoxLog (声记) 跨平台底层系统音频采集客户端

支持免虚拟声卡无感抓取腾讯会议、飞书、钉钉等桌面端会议音频，并实时推流至
VoxLog 服务端 /ws/realtime（支持双轨分离协议 dual_channel=true 与自签名 WSS --insecure）。

使用示例:
  # 列出本机麦克风与系统环回设备
  python desktop_capture/capture.py --list-devices

  # 双轨分离采集（推荐）：麦克风=通道0（本人），系统/会议=通道1（远端）
  python desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode dual --insecure

  # 仅采集系统/会议音频（单轨）
  python desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode system --insecure

  # macOS 按应用抓取腾讯会议
  python desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode dual --app tencent --insecure
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
import threading
from pathlib import Path

# Support running directly as `python desktop_capture/capture.py` from any working directory
_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE, __version__
from desktop_capture.audio_resample import mix_pcm16_frames
from desktop_capture.backends import AudioDevice, get_backend
from desktop_capture.protocol import RealtimeWebSocketStreamer, encode_dual_channel_frame


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="voxlog-capture",
        description="声记 VoxLog 跨平台底层系统音频采集器（支持 WASAPI Loopback / macOS Tap / Linux .monitor）",
    )
    parser.add_argument(
        "--server",
        default="ws://127.0.0.1:8900",
        help="VoxLog 服务地址，例如 wss://192.168.130.19:8900 或 http://127.0.0.1:8900",
    )
    parser.add_argument(
        "--mode",
        choices=["dual", "system", "mic", "mixed"],
        default="dual",
        help="采集模式: dual=双轨分离(推荐, 0x00本地/0x01远端), system=仅系统声, mic=仅麦克风, mixed=本地混音单轨",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="跳过 WSS/HTTPS 自签名证书校验（连接内网自签名服务时启用）",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="列出本机可用的麦克风与系统环回音频设备并退出",
    )
    parser.add_argument(
        "--mic-device",
        default=None,
        help="手动指定本地麦克风设备 ID 或名称关键字（默认自动选择系统默认麦克风）",
    )
    parser.add_argument(
        "--system-device",
        default=None,
        help="手动指定系统环回设备 ID 或名称关键字（默认自动选择默认扬声器 Loopback / .monitor）",
    )
    parser.add_argument(
        "--app",
        default=None,
        help="按应用抓取（macOS CoreAudio/SCK 支持 tencent/feishu/dingtalk/BundleID；Linux PipeWire 支持节点名）",
    )
    parser.add_argument(
        "--title",
        default=None,
        help="本次录制的会议标题（显示在声记录音列表中）",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="录音日期 YYYY-MM-DD（默认由服务端按当天自动填写）",
    )
    parser.add_argument(
        "--chunk-ms",
        type=int,
        default=200,
        help="每帧推流时长（毫秒，默认 200ms）",
    )
    parser.add_argument(
        "--macos-helper",
        default=None,
        help="macOS 原生音频采集助手 voxlog-audio-tap 可执行文件路径（可选）",
    )
    parser.add_argument(
        "--platform",
        choices=["linux", "windows", "macos"],
        default=None,
        help="强制指定后端平台（调试用，默认自动检测当前操作系统）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"voxlog-capture {__version__}",
    )
    return parser


def print_devices(devices: list[AudioDevice], backend_name: str) -> None:
    print(f"=== VoxLog 音频设备列表 (backend={backend_name}) ===")
    mics = [d for d in devices if d.kind == "mic"]
    systems = [d for d in devices if d.kind == "system"]

    print("\n[系统/会议环回设备 (Channel 1 / System)]")
    if not systems:
        print("  (未检测到系统环回设备)")
    for d in systems:
        mark = " *默认*" if d.is_default else ""
        print(f"  ID: {d.id} | 名称: {d.name} | {d.sample_rate}Hz/{d.channels}ch{mark}")

    print("\n[本地麦克风设备 (Channel 0 / Mic)]")
    if not mics:
        print("  (未检测到麦克风设备)")
    for d in mics:
        mark = " *默认*" if d.is_default else ""
        print(f"  ID: {d.id} | 名称: {d.name} | {d.sample_rate}Hz/{d.channels}ch{mark}")


async def run_streaming(args: argparse.Namespace) -> int:
    backend = get_backend(args.platform, macos_helper=args.macos_helper)

    if args.list_devices:
        devices = backend.list_devices()
        print_devices(devices, backend.name)
        return 0

    dual_channel = args.mode == "dual"
    loop = asyncio.get_running_loop()
    frame_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=256)
    async_stop = asyncio.Event()
    thread_stop = threading.Event()

    # Optional software mixer buffer for --mode mixed
    mix_lock = threading.Lock()
    pending_mix: dict[int, bytes | None] = {CHANNEL_LOCAL: None, CHANNEL_REMOTE: None}

    def _enqueue_nowait(frame: bytes) -> None:
        if frame_queue.full():
            try:
                frame_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            frame_queue.put_nowait(frame)
        except asyncio.QueueFull:
            pass

    def on_chunk(channel: int, pcm16: bytes) -> None:
        if thread_stop.is_set() or not pcm16:
            return
        if dual_channel:
            payload = encode_dual_channel_frame(channel, pcm16)
            loop.call_soon_threadsafe(_enqueue_nowait, payload)
        elif args.mode == "mixed":
            with mix_lock:
                other = CHANNEL_REMOTE if channel == CHANNEL_LOCAL else CHANNEL_LOCAL
                if pending_mix[other] is not None:
                    mixed = mix_pcm16_frames(pcm16, pending_mix[other] or b"")
                    pending_mix[other] = None
                    loop.call_soon_threadsafe(_enqueue_nowait, mixed)
                else:
                    if pending_mix[channel] is not None:
                        loop.call_soon_threadsafe(_enqueue_nowait, pending_mix[channel] or b"")
                    pending_mix[channel] = pcm16
        else:
            loop.call_soon_threadsafe(_enqueue_nowait, pcm16)

    capture_error: list[BaseException] = []

    def _capture_worker() -> None:
        try:
            backend.run_capture(
                mode=args.mode,
                on_chunk=on_chunk,
                stop_event=thread_stop,
                mic_device=args.mic_device,
                system_device=args.system_device,
                app_target=args.app,
                chunk_ms=max(40, min(1000, args.chunk_ms)),
            )
        except BaseException as exc:
            capture_error.append(exc)
        finally:
            thread_stop.set()
            loop.call_soon_threadsafe(async_stop.set)
            loop.call_soon_threadsafe(frame_queue.put_nowait, None)

    def _request_stop() -> None:
        if not thread_stop.is_set():
            print("\n[VoxLog] 正在停止采集并等待服务端保存字幕...", flush=True)
            thread_stop.set()
            async_stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:
            # Windows event loop does not support add_signal_handler
            signal.signal(sig, lambda *_a: _request_stop())

    streamer = RealtimeWebSocketStreamer(
        args.server,
        dual_channel=dual_channel,
        insecure=args.insecure,
        title=args.title,
        recorded_date=args.date,
    )

    cap_thread = threading.Thread(target=_capture_worker, daemon=True)
    cap_thread.start()

    try:
        await streamer.stream(frame_queue, async_stop)
    finally:
        thread_stop.set()
        async_stop.set()
        cap_thread.join(timeout=3.0)

    if capture_error:
        print(f"[VoxLog][ERROR] 采集失败: {capture_error[0]}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run_streaming(args))
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"[VoxLog][ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
