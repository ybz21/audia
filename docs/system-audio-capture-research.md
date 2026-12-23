# 电脑系统音频（腾讯会议 / 飞书等）底层捕获技术调研

## 1. 核心目标

在录制腾讯会议、飞书会议、钉钉会议或浏览器音视频时，需要同时获取两路音频：
1. **本地麦克风音频（Mic）**：我方发言；
2. **系统播放音频（System / Loopback Audio）**：远端参会人发言。

理想架构是**双轨采集**：既能无感抓取腾讯会议、飞书客户端的底层声音，又能将「我方麦克风轨」与「远端会议轨」在输入端天然分离（避免扬声器回声串扰，且麦克风轨天然归属「本人」，远端轨专心做多人声纹分离）。

---

## 2. 四种主流技术方案对比

| 方案 | 适用平台 | 是否需安装客户端/驱动 | 能否抓腾讯会议/飞书客户端 | 是否支持按 App 隔离 | 推荐场景 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **A. 浏览器 `getDisplayMedia` + 混音** | Windows / macOS / Linux Chrome/Edge | 零安装（网页直接用） | Windows 勾选「共享系统音频」可抓整机；macOS 13+ 支持整屏/标签页 | 否（整机或单标签页） | **立即可用**，零部署成本 |
| **B. Windows WASAPI Loopback** | Windows 10/11 | 需本地轻量采集器（Python/Rust/Electron），**无需虚拟声卡** | 完美支持（扬声器/耳机底层环回） | Windows 10 2004+ 支持 `AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS` 按 PID 抓单进程 | **Windows 生产首选** |
| **C. macOS ScreenCaptureKit / CoreAudio Process Tap** | macOS 13+ / 14.2+ | 需本地轻量采集器，**无需虚拟声卡** | 完美支持 | **原生支持按 App/PID 单独抓取**（只录飞书/腾讯会议，不录音乐提示音） | **macOS 生产首选** |
| **D. Linux PipeWire / PulseAudio Monitor** | Ubuntu / 现代 Linux | 零额外驱动（系统自带 `.monitor` 源） | 完美支持 | PipeWire 支持按应用节点路由（`pw-record --target`） | **Linux 本机首选** |

---

## 3. 各平台底层实现细节

### 3.1 方案 A：网页端直接抓取（零安装，已集成到声记网页）
- 利用浏览器标准 API：
  - `navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })` 获取系统/标签页音频轨（拿到后立刻丢弃视频轨，仅保留 `AudioTrack`）；
  - `navigator.mediaDevices.getUserMedia({ audio: true })` 获取本地麦克风轨；
  - 通过 Web Audio API (`AudioContext` + `MediaStreamAudioSourceNode` + `GainNode`) 将两路音频混音并重采样为 16kHz Int16 PCM，通过现有 `/ws/realtime` 实时推送给后端转写与声纹识别。
- **使用方式**：在 Windows Chrome/Edge 点击「录制会议（麦克风+系统音频）」→ 选择「整个屏幕」→ **勾选左下角「同时共享系统音频」**，即可直接捕获腾讯会议、飞书桌面端的所有声音。
- **局限**：每次开录需要点一次浏览器的屏幕共享确认框；部分 macOS 旧版浏览器仅支持抓标签页音频而非整机系统音频。

### 3.2 方案 B：Windows 底层 WASAPI Loopback（最稳的桌面采集方案）
Windows Audio Session API (WASAPI) 原生提供硬件渲染端环回（Loopback），**不需要安装 VB-Cable 等虚拟声卡**：
- **Python 快速实现**：使用 `PyAudioWPatch`（支持 WASAPI Loopback 的 PyAudio 分支）：
  ```python
  import pyaudiowpatch as pyaudio
  p = pyaudio.PyAudio()
  wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
  default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
  # 找到对应的 loopback 设备直接读 16kHz/48kHz PCM 流，通过 WebSocket 推给本服务 /ws/realtime
  ```
- **按应用进程抓取（高阶）**：Windows 10 Build 20348+ 提供 `ActivateAudioInterfaceAsync` + `AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS`，传入 `wemeetapp.exe`（腾讯会议）或 `Lark.exe` / `Feishu.exe` 的 PID，只采集该会议软件的声音，屏蔽微信提示音与网页视频。

### 3.3 方案 C：macOS 底层采集（无需 BlackHole 虚拟声卡）
- **macOS 14.2+（推荐）：CoreAudio Process Tap**
  - 使用 `CATapDescription` + `AudioHardwareCreateProcessTap`，只需「系统音频录制」权限（不再需要录屏权限！），可按进程 Bundle ID（如 `com.tencent.meeting`、`com.electron.lark`）精准抓取。
- **macOS 13+：ScreenCaptureKit (`SCStream`)**
  - 配置 `SCStreamConfiguration.capturesAudio = true`、`excludesCurrentProcessAudio = true`，可指定 `includingApplications` 仅抓腾讯会议/飞书。
- **兼容老版本 macOS**：安装开源虚拟声卡 **BlackHole 2ch**，在「音频 MIDI 设置」建多输出设备（耳机 + BlackHole），程序从 BlackHole 采集。

### 3.4 方案 D：Linux 底层采集（当前服务器/桌面）
- PulseAudio / PipeWire 为每个输出设备自动生成一个 `.monitor` 环回源：
  - 查看源：`pactl list short sources | grep monitor`
  - 采集推流：`ffmpeg -f pulse -i <default_sink>.monitor -ac 1 -ar 16000 -f s16le -` 直接输出 16kHz PCM 流并喂给 `/ws/realtime`。

---

## 4. 推荐演进路线（结合当前「声记 VoxLog」系统）

1. **立即可用（本轮已落地）**：
   - 在网页实时录音页增加模式切换：**「仅麦克风」** / **「会议模式（麦克风 + 系统音频）」**，通过 `getDisplayMedia` + Web Audio 混音直接支持抓取腾讯会议、飞书及网页会议声音。
2. **进阶推荐：轻量桌面伴侣（Tray Agent）+ 双轨分离协议**：
   - 写一个 ~150 行的跨平台轻量常驻采集器（Windows 用 `PyAudioWPatch` WASAPI Loopback，macOS 用 ScreenCaptureKit/CoreAudio Tap），常驻托盘。
   - 采集器打开两路 WebSocket（或带 channel 标记的单路二进制帧）：
     - `channel=0 (Mic)` → 本地麦克风，直接优先归属「本人（`is_self=1`）」；
     - `channel=1 (System)` → 会议远端音频，专心在声纹库中区分其他参会人（张三、李四、刘扬等）。
   - **收益**：无需每次点浏览器共享弹窗、支持锁屏/后台持续录制、彻底消除回声与我方/远端混叠。
