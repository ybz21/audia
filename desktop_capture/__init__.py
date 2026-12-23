"""
VoxLog (声记) Desktop System Audio Capture Client.

Captures local microphone + native system/meeting loopback audio (without virtual audio cards)
on Windows (WASAPI Loopback), macOS (CoreAudio Process Tap / ScreenCaptureKit), and
Linux (PulseAudio / PipeWire .monitor), streaming 16kHz Int16 PCM over WebSocket
to /ws/realtime in dual-channel or single-channel mode.
"""

__version__ = "1.0.0"

CHANNEL_LOCAL = 0   # 0x00: Local microphone track (我方/本地轨)
CHANNEL_REMOTE = 1  # 0x01: System/meeting loopback track (系统/远端轨)
TARGET_SR = 16000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH = 2  # Int16
