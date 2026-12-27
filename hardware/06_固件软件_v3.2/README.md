# 心力球 XinLiQiu v3.2 嵌入式固件（ESP32-S3 + 声记 Audia）

本目录包含 **心力球 XinLiQiu v3.2** 的完整嵌入式软件工程（PlatformIO / Arduino-ESP32 + FreeRTOS）与离线浏览器交互模拟器，硬件引脚 100% 核对自 v3.2 原理图网表，原生对接 [声记 Audia](https://github.com/ybz21/audia) 本地离线转写与 704 维声纹服务。

---

## 1. 目录结构

```text
06_固件软件_v3.2/
├── README.md                       # 本说明文档（编译、烧录、首板自检指南）
├── platformio.ini                  # ESP32-S3-WROOM-1-N16R8 (16MB QIO + 8MB OPI PSRAM)
├── partitions_16MB.csv             # 双 4MB OTA 分区表
├── ui_simulator.html               # 浏览器直接打开预览 240x240 圆形 5 屏交互与自检界面
├── docs/
│   └── ARCHITECTURE.md             # 系统分层架构、网表引脚对照、Audia 协议与续航预算
├── include/
│   ├── board_pins_v3_2.h           # v3.2 唯一权威引脚定义（ES7210/GC9A01/CST816D/QMI8658A/TF/SW1）
│   └── app_config.h                # NVS 持久化配置与全局运行态结构
└── src/
    ├── main.cpp                    # 主控调度、电源管理、后台 Audia 同步任务、USB 串口 CLI
    ├── config/nvs_config.cpp       # NVS 配置读写
    ├── drivers/
    │   ├── es7210.h / .cpp         # ES7210 4 麦 TDM-I2S 16kHz 音频 ADC 寄存器驱动
    │   ├── gc9a01_display.h / .cpp # GC9A01 80MHz SPI DMA + 115KB PSRAM 帧缓冲 + 20kHz PWM 背光
    │   ├── cst816d_touch.h / .cpp  # CST816D 电容触控手势与中断驱动
    │   ├── qmi8658a_imu.h / .cpp   # QMI8658A 6 轴 IMU（抬腕亮屏 / 翻面息屏 / 双击机身录音）
    │   └── power_button.h / .cpp   # BAT_ADC 电量曲线 + SW1 多击/长按/EXT0 深度休眠唤醒
    ├── audio/audio_pipeline.h/.cpp # Core 1 4麦波束合成 + 80Hz HPF + 软限幅 + 1.5MB PSRAM 环形缓冲
    ├── storage/sd_recorder.h/.cpp  # TF-01A 独立 SPI3 防掉电 WAV 录制器（每 5s 刷新头）与待传队列
    ├── net/
    │   ├── audia_client.h / .cpp   # Audia HTTPS 4KB 流式上传 + 自包含 RFC-6455 WSS /ws/realtime 客户端
    │   ├── wifi_portal.h / .cpp    # Wi-Fi STA + NTP 校时 + Captive Portal 配网热点与本地 Web 控制台
    │   └── ble_companion.h / .cpp  # 低功耗 BLE GATT 服务（电量 / 远程启停 / 配网）
    └── ui/ui_manager.h / .cpp      # 5 屏圆形触控 UI（主界面 / 录音波形 / 同步队列 / 设置 / 焊接自检）
```

---

## 2. 一键编译与 USB-C 烧录（VS Code + PlatformIO）

1. 在 VS Code 中安装 **PlatformIO IDE** 插件，点击 **Open Project** 打开本目录 `06_固件软件_v3.2`。
2. 用 **USB-C 数据线** 将焊好的 XinLiQiu v3.2 连接至电脑（ESP32-S3 原生 USB `GPIO19/20` 免串口芯片）。
   - 全新空片首次烧录：如未自动进下载模式，可用镊子短接板背 `TP_BOOT (GPIO0)` 到 `GND` 后再插 USB，上电后松开即可。
   - 后续二次烧录：USB-CDC 已开启，直接点 PlatformIO 底部 **Upload**（或执行 `pio run -t upload`）自动进下载。
3. 点击 **Serial Monitor**（115200 bps）可实时查看启动自检日志，也可输入串口命令：
   - `status` — 打印全部芯片探测状态、电池电压及 4 路麦克风实时 dBFS
   - `selftest` — 立刻切入屏幕硬件自检模式
   - `wifi <SSID> <密码>` — 配置家庭/办公室 Wi-Fi
   - `server <Audia服务器IP> 8900` — 配置本地声记 Audia 地址
   - `rec` / `stop` / `sync` / `sleep` — 命令行控制录音、同步与休眠

---

## 3. 首板焊完点亮自检流程（推荐按此顺序）

1. **按住侧键 `SW1` 再插 USB 上电**（或在设置页点 `HW TEST`），直接进入 **HW SELF-TEST 焊接自检屏**。
2. 核对顶部 4 个芯片状态标全绿：
   - `ADC` (`ES7210` @ `0x40`)
   - `TP` (`CST816D` @ `0x15`)
   - `IMU` (`QMI8658A` @ `0x6B`)
   - `SD` (`TF-01A` FAT32 挂载)
3. 核对 `VBAT` 电压读数与实测电池电压一致（误差 ≤ 0.05V）。
4. **4 麦逐颗敲击测试**：用手指依次轻敲 PCB 四个角（东北/西北/西南/东南）的 0.60 mm 拾音孔，观察屏幕 `M1 / M2 / M3 / M4` 对应绿色柱状条跳动，即可 100% 确认 4 颗歌尔 MEMS 麦全部焊通且无阻焊堵孔。
5. 倾斜机身观察左下角水平气泡移动，触摸屏幕任意位置核对 `TP:x,y` 坐标跟随，轻按 `SW1` 确认计数递增。

---

## 4. 配网与对接「声记 Audia」

1. 首次开机未配置 Wi-Fi 时，设备自动开启热点 **`XinLiQiu-v32`**（无密码）。
2. 手机或电脑连上该热点，浏览器打开 **`http://192.168.4.1`**。
3. 填入你的 **Wi-Fi 名称/密码** 与 **声记 Audia 服务器局域网 IP**（默认端口 `8900`，固件已内置自签名 HTTPS/WSS 证书兼容），点击「保存并应用配置」。
4. 回到主界面看到顶部出现绿点 **`AUDIA`**，即可点击屏幕中心红点（或双击/长按侧键 `SW1`）一键开录，录完自动同步进 Audia 完成本地转写、704 维声纹分人与每日日报生成。
