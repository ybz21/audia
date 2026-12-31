# 心力球 XinLiQiu v3.2（design by ybz）

**声记 Audia 配套开源可穿戴硬件：ESP32-S3 + 4 麦阵列 + 1.28" 圆形触屏 + 6 轴 IMU + TF 卡磁吸领夹录音器**  
Ø44.0 mm 4 层板（已通过嘉立创 4 层免费券打样校验 `¥0`），配套流形密封 3D 打印磁吸领夹外壳、双次加热台手工焊接指南，以及原生对接 [声记 Audia](../README.md) 的 ESP32-S3 完整固件。

| 整机外观概念 | 顶层 3D 装配图（Top） | 丝印签名特写（XinLiQiu v3.2） |
| :---: | :---: | :---: |
| ![整机概念图](04_效果图与仿真/product_hero_concept.jpg) | ![顶层3D装配图](04_效果图与仿真/pcb_3d_top_full.png) | ![丝印签名图](04_效果图与仿真/pcb_3d_top_signature.png) |

---

## 目录结构（硬件 + 固件全栈）

```text
hardware/
├── README.md                                   ← 本说明文件
├── 01_打样生产文件/                             ← 按版本归档（当前打样直接用 v3.2_当前打样版/）
│   ├── VERSION_HISTORY.md                      ← v1.0 → v2.0 → v3.0 → v3.1 → v3.2 演进记录
│   ├── v2.0_初版双排线/                         ← 嘉立创初版工程快照 (.eprj2)
│   ├── v3.0_单16P屏+IMU/                        ← 单 16P 触屏 + QMI8658A 工程快照 (.epro2)
│   ├── v3.1_加TF卡槽/                           ← 加 TF-01A 卡槽与电源仿真修正快照 (.epro2)
│   └── v3.2_当前打样版/                         ← 当前最终打样包（Gerber / BOM / 立创一键余量BOM / CPL / STEP）
├── 02_焊接与组装手册/                           ← 焊接时直接打开对照
│   ├── XinLiQiu_v3_2_焊接演示指南.pptx          ← 8 页纯图解 PowerPoint 演示文稿（WPS/Office 放映）
│   ├── XinLiQiu_v3_2_焊接交互手册.html          ← 离线网页版 PPT 播放器 + 70 颗交互定位图 + 进度勾选
│   └── 打样与焊接参数清单.md                    ← 文字版打样参数、采购与测试清单
├── 03_3D打印外壳_STL/                           ← 直接发三维猴 / 嘉立创 3D 打印（全部流形密封）
│   ├── 01_front_bezel_touch.stl                ← 前框（Ø42mm 屏 + 4 路对角麦孔 0.00mm 对齐 + 侧按键槽）
│   ├── 02_back_shell_screw.stl                 ← 后盖（4×M2 沉头孔 + USB-C + Ø16mm 磁铁仓）
│   ├── 03_lapel_clip.stl                       ← 磁吸弹簧领夹
│   ├── 04_ptt_button_cap.stl                   ← 侧按电源/录音键帽
│   └── 00_full_assembly_preview.stl            ← 总装预览
├── 04_效果图与仿真/                             ← 嘉立创 3D/2D 核验渲染图 + Ngspice 电源仿真
│   ├── pcb_3d_top_full.png                     ← 顶层 3D 完整装配图
│   ├── pcb_3d_top_signature.png                ← 顶层 3D 丝印签名图（XinLiQiu v3.2 / design by ybz）
│   ├── pcb_2d_top.png                          ← 顶层 2D 高清焊盘图（Top · 54 颗）
│   ├── pcb_2d_bottom_realview.png              ← 底层 2D 实物镜像图（Bottom · 正向可读 · 16 颗）
│   ├── product_hero_concept.jpg                ← 整机外观概念图
│   └── power_on_sim.cir / power_on_sim.raw     ← Ngspice-46 上电与拔插电源瞬态仿真
├── 05_生成脚本/                                 ← 源码脚本（修改外壳尺寸/重导出手册用）
│   ├── generate_enclosure_stl.py
│   ├── build_soldering_manual_html.py
│   └── build_soldering_ppt.py
└── 06_固件软件_v3.2/                            ← v3.2 完整 ESP32-S3 嵌入式固件 + 圆形屏幕交互模拟器
    ├── README.md                               ← PlatformIO 编译烧录、首板自检与配网指南
    ├── platformio.ini / partitions_16MB.csv    ← ESP32-S3-WROOM-1-N16R8 (16MB Flash + 8MB PSRAM)
    ├── ui_simulator.html                       ← 浏览器离线预览 1.28" 圆形 5 屏 UI 与 4 麦敲击自检
    ├── docs/ARCHITECTURE.md                    ← 软件架构、25/25 网表核对引脚表与 Audia 协议对接
    └── include/ & src/                         ← ES7210 / GC9A01 / CST816D / QMI8658A / TF / Audia HTTPS+WSS / BLE
```

---

## 核心硬件规格（v3.2 最终定版）

- **主控**：`ESP32-S3-WROOM-1-N16R8`（16MB Flash + 8MB Octal PSRAM，Wi-Fi / BLE / 原生 USB-CDC）
- **4 麦拾音阵列**：4× 歌尔 `S08OB381-026` 底进音 MEMS 麦 + `ES7210` 4 通道音频 ADC
- **显示与触控**：金逸晨 `T128HC-C16-08-TP`（1.28" 240×240 GC9A01 + CST816D，单根 16P 0.5mm FPC 直插双面触点座 `C2919496`）
- **传感与存储**：`QMI8658A` 6 轴 IMU + 自弹式 `TF-01A` MicroSD 卡槽 + 左侧边长按电源/录音开关 `SW1`（`GPIO2`）
- **电源路径**：USB-C (`TYPE-C-31-M-12`) + `TP4057`（`196mA` 充电）+ `AO3401A` / `B5819W` 无缝防反灌切换 + `AP2112K-3.3`（600mA LDO），已经真实 Ngspice-46 瞬态仿真验证无掉电复位

---

## 4 步快速复刻

1. **PCB 打样**：上传 [XinLiQiu_v3_2_Gerber.zip](01_打样生产文件/v3.2_当前打样版/XinLiQiu_v3_2_Gerber.zip) 至嘉立创（4 层 / 1.6mm / FR-4 / 过孔盖油，顺手加购 0.12mm 顶层无框钢网）。
2. **备料与外壳**：立创商城「BOM 配单」直接导入 [XinLiQiu_v3_2_立创商城一键采购BOM_含余量.csv](01_打样生产文件/v3.2_当前打样版/XinLiQiu_v3_2_立创商城一键采购BOM_含余量.csv)（单板原表见 [XinLiQiu_v3_2_BOM.csv](01_打样生产文件/v3.2_当前打样版/XinLiQiu_v3_2_BOM.csv)）；3D 打印上传 `03_3D打印外壳_STL/` 前 4 个 STL。
3. **双次加热台焊接**：打开 [XinLiQiu_v3_2_焊接演示指南.pptx](02_焊接与组装手册/XinLiQiu_v3_2_焊接演示指南.pptx) 或 [XinLiQiu_v3_2_焊接交互手册.html](02_焊接与组装手册/XinLiQiu_v3_2_焊接交互手册.html)，备 `Sn63Pb37 (183℃)` + `Sn42Bi58 (138℃)` + `2mm 导热硅胶垫`，按 8 页步骤焊完。
4. **刷入固件与自检**：用 VS Code + PlatformIO 打开 [06_固件软件_v3.2](06_固件软件_v3.2/README.md) 经 USB-C 烧录；按住 `SW1` 上电进入硬件自检屏验证 4 麦与各芯片后，连入热点 `XinLiQiu-v32` 配置局域网声记 Audia 服务器地址即可使用。
