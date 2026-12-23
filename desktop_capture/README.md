# 声记 VoxLog 跨平台底层系统音频采集客户端 (`desktop_capture/`)

免虚拟声卡（无需 VB-Cable / BlackHole），原生抓取 **腾讯会议、飞书会议、钉钉、浏览器** 等桌面端会议声音，并将 **本地麦克风轨（通道 0）** 与 **系统/会议远端轨（通道 1）** 双轨分离实时推流到声记服务端 `/ws/realtime`。

## 核心优势

- **双轨天然分离（`--mode dual`）**：
  - `0x00`（Channel 0 / 本地麦克风轨）：服务端优先归属声纹库中标记为「本人（`is_self=1`）」的说话人，彻底消除回声与本人声音错认；
  - `0x01`（Channel 1 / 系统会议轨）：服务端在远端说话人池（自动排除本人）中独立做 VAD、声纹匹配与多人聚类，精准区分远端参会人。
- **跨平台原生环回（免虚拟声卡）**：
  - **Windows 10/11**：基于 `PyAudioWPatch` WASAPI Loopback，同时抓默认扬声器环回 + 默认麦克风；
  - **macOS 13+ / 14.2+**：提供原生 Swift `ScreenCaptureKit / CoreAudio Process Tap` 桥接助手（`macos_helper/VoxLogAudioTap.swift`），支持按 App（腾讯会议 / 飞书）抓取，也支持回退 AVFoundation 设备；
  - **Linux（Ubuntu / PipeWire / PulseAudio）**：自动发现默认输出 `.monitor` 环回源 + 默认麦克风源，通过 `ffmpeg`/`pactl`（或 `parec`/`pw-record`）直接 16kHz PCM 实时推流。
- **支持自签名 HTTPS/WSS**：传入 `--insecure` 即可直连内网自签名 `wss://<host>:8900`。

---

## 目录结构

```text
desktop_capture/
├── capture.py                     # 统一 CLI 入口
├── protocol.py                    # /ws/realtime 双轨/单轨 WebSocket 推流协议
├── audio_resample.py              # 轻量 NumPy 重采样与混音工具
├── backends/
│   ├── __init__.py                # AudioDevice / CaptureBackend 抽象与平台路由
│   ├── linux_pulse.py             # Linux PulseAudio / PipeWire .monitor 后端
│   ├── windows_wasapi.py          # Windows WASAPI Loopback (PyAudioWPatch) 后端
│   └── macos_capture.py           # macOS ScreenCaptureKit / CoreAudio Tap + AVFoundation 后端
├── macos_helper/
│   └── VoxLogAudioTap.swift       # macOS 13+ 原生系统/应用音频抓取 Swift 源码
├── requirements.txt               # 通用依赖 (websockets, numpy)
├── requirements-windows.txt       # Windows 依赖 (+ PyAudioWPatch)
└── README.md
```

---

## 快速开始

### 1. Linux（本机直接运行）

系统依赖：`ffmpeg` 与 `pactl`（PulseAudio / PipeWire 自带，若缺少可执行 `sudo apt install ffmpeg pulseaudio-utils`）。

```bash
# 使用项目已有虚拟环境，或独立安装 websockets + numpy
.venv/bin/python desktop_capture/capture.py --list-devices

# 启动双轨分离采集并推流到声记服务
.venv/bin/python desktop_capture/capture.py \
  --server wss://192.168.130.19:8900 \
  --mode dual \
  --title "项目周会" \
  --insecure
```

按 `Ctrl+C` 停止录制，客户端会自动发送 `stop` 并等待服务端落盘生成完整录音与 SRT 字幕。

### 2. Windows 10/11（WASAPI Loopback，免虚拟声卡）

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r desktop_capture\requirements-windows.txt

# 列出默认扬声器 Loopback 与麦克风设备
python desktop_capture\capture.py --list-devices

# 无感双轨抓取腾讯会议 / 飞书 + 本地麦克风
python desktop_capture\capture.py --server wss://192.168.130.19:8900 --mode dual --insecure
```

> 提示：在 Windows 上无需安装 VB-Cable，只需保持扬声器/耳机为默认播放设备，WASAPI Loopback 即可抓取所有会议软件输出的声音。

### 3. macOS 13+（原生 ScreenCaptureKit / CoreAudio Tap，免 BlackHole）

```bash
pip install -r desktop_capture/requirements.txt
brew install ffmpeg   # 用于麦克风采集

# 一次性编译原生 Swift 音频采集助手（需 Xcode Command Line Tools）
swiftc -O -framework ScreenCaptureKit -framework CoreMedia -framework AVFoundation \
  desktop_capture/macos_helper/VoxLogAudioTap.swift \
  -o desktop_capture/macos_helper/voxlog-audio-tap

# 列出设备
python3 desktop_capture/capture.py --list-devices

# 抓取整机系统音频 + 麦克风（双轨）
python3 desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode dual --insecure

# 仅抓取腾讯会议 / 飞书应用音频（自动屏蔽系统提示音与音乐）
python3 desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode dual --app tencent --insecure
python3 desktop_capture/capture.py --server wss://192.168.130.19:8900 --mode dual --app feishu --insecure
```

首次运行会在 macOS 系统弹窗请求「屏幕与系统音频录制」与「麦克风」权限，允许后即可无感后台录制。如需使用 BlackHole 等虚拟声卡，也可直接指定 `--system-device <AVFoundation序号>`。

---

## CLI 参数说明

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `--server` | `ws://127.0.0.1:8900` | 服务端地址，支持 `ws://`、`wss://`、`http://`、`https://`（自动补全 `/ws/realtime`） |
| `--mode` | `dual` | `dual`（双轨分离，推荐）、`system`（仅系统声，单轨）、`mic`（仅麦克风，单轨）、`mixed`（本地混音，单轨） |
| `--insecure` | `false` | 跳过 WSS 自签名证书校验 |
| `--list-devices` | `false` | 列出本机麦克风与系统环回设备后退出 |
| `--mic-device` | 自动 | 指定麦克风设备 ID 或名称关键字 |
| `--system-device` | 自动 | 指定系统环回设备 ID 或名称关键字 |
| `--app` | 无 | 按应用抓取（macOS 支持 `tencent`/`feishu`/`dingtalk`/`zoom` 或 Bundle ID；Linux PipeWire 支持节点名） |
| `--title` | 时间戳 | 录音标题 |
| `--date` | 当天 | 录音日期（`YYYY-MM-DD`） |
| `--chunk-ms` | `200` | 每帧发送时长（毫秒） |

---

## 双轨分离 WebSocket 协议说明

客户端连接 `/ws/realtime` 后：

1. **握手启动**：发送文本 JSON：
   ```json
   {
     "type": "start",
     "title": "周会同步",
     "dual_channel": true
   }
   ```
   服务端返回：
   ```json
   {
     "type": "started",
     "recording_id": "rec_...",
     "title": "周会同步",
     "enrolled_count": 3,
     "dual_channel": true
   }
   ```
   > 若省略 `dual_channel` 或设为 `false`，服务端 100% 兼容原有单轨裸 16kHz Int16 PCM 协议。

2. **音频推流（二进制帧）**：
   - `dual_channel: true` 时，每帧首字节为通道号，后续为 16kHz / 16-bit signed LE / mono PCM：
     - `0x00` + PCM16：本地麦克风轨（Channel 0）
     - `0x01` + PCM16：系统/会议远端轨（Channel 1）
   - 服务端为两轨分别维护独立 VAD 缓冲与时间戳，并在实时 `segment` 事件中附带 `channel`（`0`/`1`）与 `channel_role`（`"local"`/`"remote"`）。

3. **结束落盘**：发送 `{"type": "stop"}`，服务端刷新两轨残余缓冲、混音保存 WAV 并返回 `finalized` 事件与完整 SRT。

---

## 打包为独立可执行文件（Windows / macOS）

如需分发给非开发同事免 Python 环境运行，可使用 PyInstaller 打包单文件：

```bash
pip install pyinstaller
# Windows
pyinstaller --onefile --name voxlog-capture desktop_capture/capture.py
# 生成 dist/voxlog-capture.exe，双击或命令行运行：
# voxlog-capture.exe --server wss://192.168.130.19:8900 --mode dual --insecure
```
