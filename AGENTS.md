# AGENTS.md — 声记 Audia 工程协作指南

本仓库位于 `/home/ai/codes/listener`，是「**声记 Audia**」的完整代码库：本地 GPU 语音转写（ASR + SRT）、双模型 704 维声纹提取与全局自学习识别、HTTPS 实时录音与双轨系统音频采集、以及每日工作日报与待办事项生成系统。

---

## 1. 核心架构与目录结构

```text
/home/ai/codes/listener/
├── start.sh                    # 一键启动脚本（自动检查证书、构建状态并启动 HTTPS 服务，默认 0.0.0.0:8900）
├── run.sh                      # 轻量 Uvicorn 启动入口
├── pyproject.toml              # Python 依赖声明（.venv 为 Python 3.12 虚拟环境）
├── app/                        # FastAPI 后端与核心推理管道
│   ├── main.py                 # REST API、/ws/realtime WebSocket、静态资源托管（优先 static/dist/）
│   ├── config.py               # 路径、模型、阈值与默认 LLM 地址配置
│   ├── db.py                   # SQLite 持久化（recordings/segments/speakers/speaker_samples/speaker_prototypes/voiceprint_feedback/daily_reports/todos/app_settings）
│   ├── asr_engine.py           # 本地 GPU ASR（Qwen/Qwen3-ASR-0.6B，自动兼容 sm_80+ bf16 与 sm_61/P4 fp32；faster-whisper 兜底）+ 自适应 VAD
│   ├── audio_enhance.py        # 音频降噪与增强（80Hz 高通滤波 + sherpa-onnx GTCRN 神经降噪 + 语音 AGC）
│   ├── speaker_engine.py       # 双模型融合声纹（ERes2Net-Large 512d + CAM++ Zh+En Advanced 192d = 704d）+ 多原型/KNN/质心打分
│   ├── self_learning.py        # 声纹自学习：多原型子聚类（K<=5）、安全自适应阈值、双模型权重自校准、Feedback 记录
│   ├── metric_adapter.py       # 声纹自学习 Phase 3：704d 低秩残差投影适配层 + 5-Fold 影子验证门控
│   ├── pipeline.py             # 离线音频上传转写、降噪、全局声纹匹配与聚类管道
│   ├── realtime.py             # 实时 WebSocket 会话（兼容单轨裸 PCM 与 dual_channel=true 双轨分离协议）
│   ├── report_generator.py     # 日报与待办生成（默认调 http://192.168.130.22:8888/v1 Qwen4-35B-A3B-FP8，含本地规则兜底）
│   ├── audio_utils.py          # ffmpeg 16kHz 转换与试听片段裁剪
│   └── srt_utils.py            # SRT 时间戳与字幕格式化
├── frontend/                   # React + TypeScript + Vite + Tailwind CSS + lucide-react 前端源码
│   └── src/
│       ├── App.tsx             # 顶部导航与全局状态
│       ├── pages/              # LiveRecordingPage / RecordingsPage / SpeakersPage / DailyReportPage
│       ├── components/         # SpeakerBadge / IdentifySpeakerModal / SettingsModal
│       └── lib/api.ts          # 请求封装、时间格式化与 16kHz PCM 重采样
├── static/
│   └── dist/                   # frontend 构建产物（由 FastAPI 自动托管）
├── desktop_capture/            # 跨平台免虚拟声卡底层系统音频采集器（Windows WASAPI / macOS ScreenCaptureKit & Process Tap / Linux PipeWire）
├── docs/                       # 技术方案与调研文档
│   ├── voiceprint-self-learning-design.md
│   └── system-audio-capture-research.md
├── tests/                      # 自动化验证脚本
│   ├── test_e2e.py             # 全链路端到端验证（上传/标识/实时 WS/LLM 日报）
│   ├── test_metric_adapter.py  # 低秩残差度量投影与影子验证测试
│   └── test_dual_channel.py    # 双轨分离协议与采集器测试
└── data/                       # 运行时持久化目录（SQLite、音频、试听片段、模型文件、TLS 证书）
```

---

## 2. 常用开发与运维命令

```bash
# 1. 启动服务（默认 HTTPS 0.0.0.0:8900；如需 HTTP 可加 USE_HTTP=1）
./start.sh
PORT=8900 HOST=0.0.0.0 ./start.sh

# 2. 构建 React 前端（产物直接输出到 static/dist/）
cd frontend && npm run build

# 3. 运行自动化测试（均使用临时隔离数据目录，不污染 data/listener.db）
PYTHONPATH=. .venv/bin/python tests/test_metric_adapter.py
PYTHONPATH=. .venv/bin/python tests/test_dual_channel.py

# 4. 健康检查（确认 GPU ASR、704 维声纹与 GTCRN 降噪热加载完成）
curl -ksS https://127.0.0.1:8900/api/health
```

---

## 3. 关键工程规范（所有 Agent 必须遵守）

1. **UI 与交互铁律**：
   - 严禁在前端页面、提示文案或标题中使用任何 **emoji**。
   - 严禁使用紫色渐变光晕或泛滥的“AI 模板”文案；保持克制清爽的浅色商业产品风格（`#f6f7f9` 画布、纯白卡片、`#e5e7eb` 细边框、`#18181b` 炭黑主按钮、`#dc2626` 录制红、`lucide-react` 线性图标）。
   - 录音必须**一键直开**（不强制录前填标题，自动以 `YYYY-MM-DD HH:MM:SS` 归档，录后可在录音列表与详情页行内改名）。
2. **远程麦克风权限要求 HTTPS**：
   - 局域网非 localhost 访问必须使用 HTTPS/WSS，浏览器才会放行 `getUserMedia` / `getDisplayMedia`。证书默认位于 `data/certs/cert.pem` 与 `data/certs/key.pem`（`start.sh` 缺失时自动生成）。
3. **声纹全局互通与自学习契约**：
   - 说话人声纹全局共享（跨所有录音）；命名已有姓名必须自动合并而非新建同名重复项。
   - 人工合并/改标必须写入 `voiceprint_feedback`，并经过时长门控（$\ge 1.2\text{s}$）更新多原型子聚类、带异人安全间距的个性化阈值 $\tau_i$、以及影子验证门控的度量投影层。
4. **WebSocket 双轨协议向后兼容**：
   - `/ws/realtime` 必须同时兼容单轨裸 PCM 二进制帧（网页端默认）与 `dual_channel: true` 带 1 字节通道头帧（`0x00` 本地麦克风直归本人，`0x01` 系统/会议远端轨独立声纹分离）。
5. **硬件与模型兼容**：
   - 本机为 `RTX 4070 Ti SUPER`（`sm_89`，原生 `bfloat16`）；如迁移至 Tesla P4 等 Pascal 卡（`sm_61`），`asr_engine.py` 已自动降级 `float32`，部署时需使用支持 `sm_61` 的 CUDA 11.8/12.1 + PyTorch 2.1–2.4 环境。
6. **数据安全**：
   - 运行任何测试脚本时务必通过 `LISTENER_DATA_DIR` 或临时目录隔离，严禁清空或污染用户的 `data/listener.db` 与历史录音。
   - 修改 `frontend/` 后必须运行 `npm run build` 并检查 `static/dist/` 产物无报错、emoji 数为 `0`。
