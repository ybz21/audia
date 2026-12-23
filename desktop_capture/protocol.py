"""WebSocket streaming client for VoxLog /ws/realtime (dual-channel & single-channel)."""

from __future__ import annotations

import asyncio
import json
import ssl
import sys
from typing import Any
from urllib.parse import urlparse, urlunparse

from desktop_capture import CHANNEL_LOCAL, CHANNEL_REMOTE


def normalize_ws_url(server: str) -> str:
    """
    Normalize a server URL into a full /ws/realtime WebSocket URL.

    Examples:
        wss://192.168.130.19:8900          -> wss://192.168.130.19:8900/ws/realtime
        https://192.168.130.19:8900        -> wss://192.168.130.19:8900/ws/realtime
        http://127.0.0.1:8900/             -> ws://127.0.0.1:8900/ws/realtime
        wss://host:8900/ws/realtime        -> wss://host:8900/ws/realtime
    """
    raw = server.strip()
    if "://" not in raw:
        raw = f"ws://{raw}"
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme == "https":
        scheme = "wss"
    elif scheme == "http":
        scheme = "ws"
    elif scheme not in ("ws", "wss"):
        raise ValueError(f"Unsupported server scheme: {parsed.scheme!r}")

    path = parsed.path.rstrip("/")
    if not path:
        path = "/ws/realtime"
    elif not path.endswith("/ws/realtime"):
        path = f"{path}/ws/realtime"

    return urlunparse((scheme, parsed.netloc, path, "", parsed.query, ""))


def build_ssl_context(ws_url: str, insecure: bool = False) -> ssl.SSLContext | None:
    """Return an SSLContext for wss:// URLs (optionally disabling cert verification)."""
    if not ws_url.lower().startswith("wss://"):
        return None
    if insecure:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def encode_dual_channel_frame(channel: int, pcm16_bytes: bytes) -> bytes:
    """Prefix a 16kHz Int16 mono PCM payload with a 1-byte channel header (0x00 or 0x01)."""
    if channel not in (CHANNEL_LOCAL, CHANNEL_REMOTE):
        raise ValueError(f"Invalid channel id: {channel} (expected 0 or 1)")
    return bytes((channel,)) + pcm16_bytes


def format_timestamp(sec: float) -> str:
    sec = max(0.0, float(sec))
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def print_server_event(msg: dict[str, Any]) -> None:
    """Pretty-print real-time server events to stdout."""
    mtype = msg.get("type")
    if mtype == "started":
        mode_label = "双轨分离 (Mic=0x00 / System=0x01)" if msg.get("dual_channel") else "单轨模式"
        print(
            f"[VoxLog] 会话已建立: id={msg.get('recording_id')} | "
            f"标题={msg.get('title')} | 模式={mode_label} | "
            f"已建档声纹={msg.get('enrolled_count', 0)}",
            flush=True,
        )
    elif mtype == "segment":
        seg = msg.get("segment") or {}
        speaker = seg.get("speaker_name") or seg.get("speaker_label") or "未知"
        text = (seg.get("text") or "").strip()
        start = format_timestamp(seg.get("start_sec", 0.0))
        end = format_timestamp(seg.get("end_sec", 0.0))
        role = seg.get("channel_role")
        tag = ""
        if role == "local":
            tag = "[本地] "
        elif role == "remote":
            tag = "[远端] "
        print(f"  {tag}[{start}-{end}] {speaker}: {text}", flush=True)
    elif mtype == "finalized":
        rec = msg.get("recording") or {}
        segs = rec.get("segments") or []
        dur = float(rec.get("duration_sec") or 0.0)
        print(
            f"[VoxLog] 录制已保存: id={rec.get('id')} | 时长={dur:.1f}s | 字幕段数={len(segs)}",
            flush=True,
        )
    elif mtype == "error":
        print(f"[VoxLog][ERROR] {msg.get('message')}", file=sys.stderr, flush=True)


class RealtimeWebSocketStreamer:
    """Async WebSocket client that drains PCM frames from an asyncio.Queue to /ws/realtime."""

    def __init__(
        self,
        server: str,
        *,
        dual_channel: bool = True,
        insecure: bool = False,
        title: str | None = None,
        recorded_date: str | None = None,
    ):
        self.ws_url = normalize_ws_url(server)
        self.dual_channel = dual_channel
        self.insecure = insecure
        self.title = title
        self.recorded_date = recorded_date
        self.ssl_ctx = build_ssl_context(self.ws_url, insecure=insecure)

    async def stream(
        self,
        frame_queue: asyncio.Queue[bytes | None],
        stop_event: asyncio.Event,
    ) -> dict[str, Any] | None:
        try:
            import websockets
        except ImportError as exc:
            raise RuntimeError(
                "缺少 websockets 依赖，请执行: pip install websockets"
            ) from exc

        finalized_payload: dict[str, Any] | None = None
        connect_kwargs: dict[str, Any] = {
            "max_size": 16 * 1024 * 1024,
            "ping_interval": 20,
            "ping_timeout": 20,
        }
        if self.ssl_ctx is not None:
            connect_kwargs["ssl"] = self.ssl_ctx

        print(f"[VoxLog] 正在连接 {self.ws_url} ...", flush=True)
        async with websockets.connect(self.ws_url, **connect_kwargs) as ws:
            start_msg: dict[str, Any] = {
                "type": "start",
                "dual_channel": self.dual_channel,
            }
            if self.title:
                start_msg["title"] = self.title
            if self.recorded_date:
                start_msg["recorded_date"] = self.recorded_date

            await ws.send(json.dumps(start_msg, ensure_ascii=False))

            async def _recv_loop() -> None:
                nonlocal finalized_payload
                async for raw in ws:
                    if isinstance(raw, str):
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        print_server_event(data)
                        if data.get("type") == "finalized":
                            finalized_payload = data
                            break

            async def _send_loop() -> None:
                while True:
                    if stop_event.is_set() and frame_queue.empty():
                        break
                    try:
                        frame = await asyncio.wait_for(frame_queue.get(), timeout=0.2)
                    except asyncio.TimeoutError:
                        continue
                    if frame is None:
                        break
                    await ws.send(frame)
                await ws.send(json.dumps({"type": "stop"}))

            recv_task = asyncio.create_task(_recv_loop())
            send_task = asyncio.create_task(_send_loop())
            try:
                await send_task
                await asyncio.wait_for(recv_task, timeout=30.0)
            except asyncio.TimeoutError:
                recv_task.cancel()
            finally:
                if not recv_task.done():
                    recv_task.cancel()
                if not send_task.done():
                    send_task.cancel()

        return finalized_payload
