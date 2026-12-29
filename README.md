<p align="center">
  <img src="assets/logo.jpg" alt="BoBoMaker Logo" width="600"/>
</p>

<h1 align="center">MicroDuck BoBoRedesign</h1>

<p align="center">
  <a href="README_EN.md">English</a> |
  <a href="http://opc.bobomaker.com">BoBoMaker 官网</a> |
  <a href="https://github.com/pollen-robotics/microduck">原始项目</a> |
  <a href="https://github.com/kissqy/Microduck-kissqy">参考项目</a>
</p>

<p align="center">
  <strong>面向 3D 打印的 MicroDuck 双足机器人复刻与再设计项目</strong>
</p>

---

## 项目概述

**MicroDuck BoBoRedesign** 是 [MicroDuck](https://github.com/pollen-robotics/microduck) 的社区二次开发项目。MicroDuck 是 Pollen Robotics 开发的小型双足机器人，由强化学习策略驱动行走；官方外壳为注塑件，不适合直接 3D 打印复刻。本项目对结构件、电路板和固件进行再设计或适配，使其可以用 FDM/SLA 打印件和常见采购件完成复刻。

本项目的外壳模型、HAT 驱动板、IMU 模块、Hub与固件版本来自 [kissqy/Microduck-kissqy](https://github.com/kissqy/Microduck-kissqy)（以下简称 kissqy 项目），并在其基础上继续修改。当前仓库的结构：

- 提供 **XL330-M288-T**（原版 Dynamixel 舵机）和 **HD-1910-C001**（飞特舵机）两套外壳方案；
- 提供 Orangepi zero 3w 的 HAT 驱动板、舵机 Hub 电源优化板与 IMU 模块（IMU 挂在舵机总线上，含 imu_to_dxl 与 imu_to_feetech 适配）；
- 提供基于官方 0.15.1 与 kissqy 飞特方案的 BoBoMaker 系统固件、机器人中控、手机中控 APK 骨架和训练中控；
- 提供 BoBo 云端语音对话（OTA/WebSocket）、表情驱动头部动作与 STT 关键词触发；
- 提供采购清单（BOM）、舵机调试工具与主板资料（含 Orange Pi 资料）。

> **当前状态：** HD-1910-C001 外壳已实际打印装配验证。当前发布的系统固件是 **BoBoMaker**，面向 **香橙派 Zero 3W**。固件版本仍是官方 0.15.1 · control.43 · API40；中控版本号是 R17 V167（1.0.167），板端安装包称为 R18。系统镜像在百度网盘「[Microduck-BoBoR18-20261202-v2.xz](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm)」（提取码 `8arm`）。中控包是 `03-DuckCode/microduck-hd1910/firmware/Microduck-BoBoMaker-Console.zip`，训练中控包是 `04-TrainCode/Microduck-Training-Studio.zip`（R1.5.27）。没有已保存的家庭 Wi-Fi 时，开机热点为 **Microduck** / **12345678**，页面 http://10.42.0.1:8088。

## BoBo 鸭弹琴唱歌

[下载桌面中控](03-DuckCode/microduck-hd1910/firmware/Microduck-BoBoMaker-Console.zip)，解压后在 Windows 运行 `start.cmd`，在 macOS 运行 `bash start.command`。用新版 Chrome 打开 [本机中控](http://127.0.0.1:8090/)，点击顶部的 **BoBo鸭唱歌表演**。不连接鸭子也能试唱。

1. **输入歌词**。等本地词典加载完，输入中文、英文或混合歌词，按回车。第一次可以直接试用页面上的示例。
2. **用键盘弹唱**。按 A 到分号这一排白键，上排对应黑键。每按一次唱一个音节，按住延音，退格回到上一音节。打开「菜鸟模式」后，按字母、数字或空格就能跟着自动选定的音高唱。
3. **选择伴奏**。可以清唱，也可以选《池塘晚风》《鸭步摇摆》或《D 大调卡农》钢琴节选。按第一个琴键启动循环伴奏。《卡农》还支持填入配词和同步提词。
4. **让实体鸭跟唱**。在中控连接鸭子，切到运动模式并回 HOME，再回到弹唱页面点击「开启实体联动」。从下一键起，鸭头和嘴巴跟随演奏。按 Esc 停止并关闭联动。

歌声在浏览器离线合成，歌声和伴奏都由电脑播放。歌词留在本机，实体鸭只接收动作指令。详见[弹唱说明与引擎许可](03-DuckCode/microduck-hd1910/firmware/console/static/singer/README.md)。

## 近期改动

### 本次更新 · 手柄动作配置与头部通风

- **桌面中控** 在「运行 → 手柄按键映射」给 A、X、LB、RB 和四个方向键分配动作。新增「鸭子技能」页，可查看已安装技能并连接技能商店。[查看配置步骤](#手柄按键映射)
- **鸭子端** 同步更新运动服务、实体手柄和网络手柄。新增基于 ToF 的自由溜达，调整拾取动作，让鸭子抬头时逐步合嘴。新增深蹲后起立、抖一抖、倒立、跳跃四个[扩展动作包](03-DuckCode/microduck-hd1910/firmware/deploy2tf/motion-plaza/README.md)，安装后默认按键不变。
- **飞特版 3D 打印件** 头盖改用波形通风槽，头下壳增加 11 条等长直槽。旧文件 `头部集成板.stl` 由 `头下壳.stl` 替代。[查看打印件和装配说明](01-3DPrint/02-HD-1910-C001/README.md)

### 2026-12-26

- **桌面中控**新增键盘弹唱、自动选音、循环伴奏、动作预览和实体鸭联动。下载包已包含引擎、词典和三段伴奏。
- **连接与配网**改进了局域网设备发现和 Wi-Fi 连接判断，避免把鸭子自己的热点地址当作已连上家庭网络。
- **弯腰张嘴（仅源码，待实机验证）**。拾取或手动前倾时，`robotd` 根据 ToF 距离控制嘴巴。默认从 18 厘米开始张嘴，8 厘米以内达到 80% 开度。需要单独编译并部署新版 `robotd`，只更新中控不会启用此功能。

### 此前更新

- **配网热点与家庭 Wi-Fi。** Zero 3W 上 NetworkManager 的 SoftAP 不可用。没有保存的家庭网时，用 `hostapd` + `dnsmasq` 开热点 `Microduck` / `12345678`，页面仍是 http://10.42.0.1:8088。扫描改走 `iw`，页面可重新扫描，也可以手填名称；提交表单不再套一层 form。连上家里网后，由独立的 `microduck-wpa.service` 保持连接，配网进程退出不会把 Wi-Fi 一起杀掉。可以保存多个家庭网，`autoconnect-priority` 更高的优先连上。
- **香橙派 Zero 3W 串口与蓝牙。** APB UART 时钟改为 **96 MHz**，`baud_base` 设成 **6000000**：舵机 UART0 的 1 Mbps 和蓝牙 UART1 的 1.5 Mbps 都能整除。原先 160 MHz 只能对准舵机，蓝牙控制器会消失。开机 `aic-bluetooth` 等 AIC 蓝牙核上电后再挂 `/dev/ttyS1`。`earlycon=off`，启动日志不再打进舵机总线，插着 IMU 开机才不会把这条总线堵住。没有控制器时不要 `systemctl restart bluetooth`。
- **BoBo 语音改由 py-xiaozhi。** 通话走独立进程 `xiaozhi-bobotd`，R3 / 菜单键仍经 `robotd` 接通或挂断。AIC3104 采集和播放共用时钟，启动时把输入、输出都锁成 **48000 Hz**。配置里有多个 WebSocket 地址时，每个地址试 **3 秒**，失败就换下一个并反复轮询，直到接通或再按一次挂断。
- **盖世小鸡。** 这块 5.15.147-sun60iw2 内核补上 `uinput`，`gamesir-xboxd` 开机加载，实体手柄才能被 `padd` 认成 Xbox 手柄。
- **中控基础功能。** 顶栏可切换硬件测试、舵机编号、调试和运行。硬件测试和舵机编号会停掉 `robotd`，改用板上的舵机串口。硬件测试看 IMU 姿态、麦克风电平和喇叭鸭叫。舵机编号在这条总线上扫描、改号；目标编号已被占用时对调那两颗，也可以把单颗当前位置写成 2048。不另接飞特 URT 调试板。
- **手机。** APK 的「网上」页用 UDP 把官方手柄状态发给鸭子上的 `netpadd`，和蓝牙盖世小鸡页互斥。对话键仍发 R3。鸭子上还可以跑 `firmware/console/mobile_web.py`，手机浏览器打开 `http://鸭子IP:8091/`。这一页的 AI 标签还没有接上语音服务。
- **Windows 上看舵机有没有回应。** 运行 `03-DuckCode/microduck-hd1910/firmware/tools/feetech_bus_scan.py`。它通过 USB 舵机板询问编号 0–253，结果留在窗口里，不会转动舵机。鸭子本机对应的是 `firmware/tools/bus_monitor.py --scan`，跑之前先停 `robotd`。
- **外壳。** 脸换成 IMX219 摄像头版本 `脸-IMX219.stl`。躯体增加香蕉形 PCB 锁扣；电池仓换成 `电池仓_加厚卡扣_HUB优化_IMU定位_香蕉板优化.stl`。旧的 `电池背板-香蕉板加强-支持1.6mmHUB.stl` 已换掉。HD-1910 的老版 STL 和仓库根上的 `0位支架.stp` 已从仓库移除。

## 项目目标

- **可打印复刻** —— 将注塑外壳改为适合 FDM/SLA 的分件模型，并按打印工艺调整公差与受力结构
- **硬件可采购** —— 控制板、IMU、舵机、电池等均给出可下单的型号与链接
- **两种舵机路线** —— 保留 XL330 原版方案，同时提供价格更低的 HD-1910-C001 方案
- **固件可用** —— 保留调试、标定、行走与训练流程，可通过电脑或手机浏览器操作
- **社区共建** —— 模型、PCB、固件、文档均开放修改与提交

## 仓库结构

```
MicroDuck-BoBoRedesign/
├── 01-3DPrint/       # 3D 打印外壳：XL330 与 HD-1910 两套舵机方案
├── 02-PCB/           # 电路板：IMU 模块、HAT 驱动板、舵机 Hub 板（嘉立创 EDA 专业版工程）
├── 03-DuckCode/      # 鸭子固件与机器人中控（microduck-hd1910）
├── 04-TrainCode/     # 训练中控（training-console）
├── 05-BOM/           # 采购清单、Radxa ZERO 3W 主板资料、飞特舵机资料
├── 06-tools/         # 舵机调试工具、CH340 串口驱动等
├── assets/           # Logo 与图片素材
├── .gitignore
├── README.md         # 中文主文档（本文件）
└── README_EN.md      # 英文文档
```

### 目录一览

| 目录 | 放什么 | 建议先看 |
|------|--------|----------|
| `01-3DPrint` | 两套外壳 STL：`01-XL330-M288-T/`（原版舵机）、`02-HD-1910-C001/`（飞特舵机） | `01-3DPrint/02-HD-1910-C001/README.md` |
| `02-PCB` | `01-IMU/`（IMU 板工程与固件）、`02-HAT/`（HAT 驱动板工程）、`03-HUB/`（舵机 Hub 电源优化板 v2） | `02-PCB/01-IMU/README.md`、`02-PCB/02-HAT/README.md`、`02-PCB/03-HUB/README.md` |
| `03-DuckCode` | `microduck-hd1910/`：Rust 固件、Python 中控、`console-apk/` 手机中控 | `03-DuckCode/microduck-hd1910/README.md`、`firmware/R18-使用方法.md` |
| `04-TrainCode` | `training-console/`：Python 训练中控（含竖叉 splits 等任务） | `04-TrainCode/training-console/README.md` |
| `05-BOM` | 采购清单、自行购买的工具清单、`01-主板资料整理/01-radxa` 与 `02-orangepi`、飞特舵机资料 | `05-BOM/MicroDuck购买清单.md`、`05-BOM/BoBoDuck 套件需要自行购买的工具清单.docx` |
| `06-tools` | `02-feite/`：飞特调试工具、CH340 驱动、HD-1910 手册；`01-XL330-M288-T/` 为空 | `06-tools/02-feite/` |
| `assets` | `logo.jpg`（文档抬头图）、`wechat.jpg` | — |

## 目录说明

### 01-3DPrint —— 3D 打印外壳

按舵机型号分为两套，**两套模型不能混用**：选择哪套取决于你买的是 XL330 还是 HD-1910。

- **`01-XL330-M288-T/`** —— 适配原版 Dynamixel XL330-M288-T 的 STL。文件名带数量后缀（如 `左脚x1.stl`、`大腿固定件x2.stl`、`舵盘x4.stl`），共 28 个 STL 文件；目录内 `CHANGELOG.md` 记录了 2026-09-19 的装配与结构改进。
- **`02-HD-1910-C001/`** —— 适配飞特 HD-1910-C001 的 STL，是当前主推方案。原版已验证打印装配，本次更新的头盖与头下壳尚待实机试装。
  - `stl模型/`：按颜色/材料分盘——`TPU部分/`（脚底、滑轮）、`支撑部分/`、`橙色部分/`、`躯体部分/`、`黑色部分/`；
  - `支撑部分/脸-IMX219.stl`：IMX219 摄像头脸壳；`躯体部分/banana_pcb_locker_香蕉形PCB锁扣.stl`：香蕉形 PCB 锁扣；`躯体部分/电池仓_加厚卡扣_HUB优化_IMU定位_香蕉板优化.stl`：加厚卡扣、Hub、IMU 定位和香蕉板一体的电池仓；
  - 打印建议：外壳件 PLA/PETG、层高 0.2 mm、填充 ≥20%；TPU 件 85A–95A、填充 15%–20%；支撑建议树状支撑。详见该目录 README。

### 02-PCB —— 电路板

两个子目录均使用**嘉立创 EDA 专业版（LCEDA Pro）** 的 `.epro2` 工程格式，标准版无法打开。

- **`01-IMU/`** —— 六轴 IMU 模块。板上把加速度计 + 陀螺仪模拟为 Dynamixel 2.0 设备，直接挂在舵机总线上，主控无需额外通信接口。
  - `MicroDuck-BoBo-IMU-2026-09-22.epro2`：初始版本；
  - `MicroDuck-kissqy-imu_to_dxl-2026-10-15.epro2`：IMU 转 Dynamixel 接口版本（最新）；
  - `firmware/imu_to_feetech_ReVA_FT6_SYNC15_UART_IRQ_v1.bin`：可直接烧录的 IMU 固件；
  - `firmware/Microduck-Robotd-FT6-R17.tar.gz`：完整固件包。
- **`02-HAT/`** —— Radxa ZERO 3W 的 HAT 扩展板（Rev.A 原理图 `Microduck-kissqy-HAT_REVA_SCH_2026-10-15.epro2`）。功能为舵机总线驱动（最多 15 路）、电源分配、IMU 接口，直接对接 ZERO 3W 的 40pin 排针。
- **`03-HUB/`** —— 舵机 Hub 电源优化板 v2（工程 [`MicroDuck-Hub-v2-20261202.epro2`](02-PCB/03-HUB/MicroDuck-Hub-v2-20261202.epro2)，2026-12-02）。把 4 路舵机总线合并成一条再接到 HAT，并加大电容，避免舵机动作时电压下跌导致重启断电。说明见 [`03-HUB/README.md`](02-PCB/03-HUB/README.md)。

> 注意：两个子目录的 README 中列出的工程文件名与实际文件名略有出入，请以目录中的实际文件为准。

### 03-DuckCode —— 固件与中控

目前只有 **`microduck-hd1910/`** 一个子项目：基于 Microduck 官方 0.15.1 的飞特 HD1910 适配。当前系统镜像面向 **香橙派 Zero 3W** + 15 个 HD1910 舵机。使用说明见 [`microduck-hd1910/README.md`](03-DuckCode/microduck-hd1910/README.md)。

| 组成 | 内容 | 入口 |
|------|------|------|
| `firmware/` | Rust workspace：`robotd`、`bobo`（语音）、`padd`、`netpadd`（UDP 手柄）、`console`、`configd`、`btd`、`mediad`、`tofd`、`updaterd` 等 | `firmware/console/start.cmd` / `start.command` |
| `firmware/bobo/` | 早期 BoBo 语音（现已改由板上 `xiaozhi-bobotd` / py-xiaozhi 通话） | R3 仍经 `robotd` 的 `/run/xiaozhi-bobotd/control.sock` |
| `firmware/deploy2tf/xiaozhi-bobotd/` | py-xiaozhi 语音进程：AIC3104 48 kHz、多地址 WebSocket 每 3 秒轮询 | `firmware/deploy2tf/xiaozhi-bobotd/README.md` |
| `console-apk/` | Flutter 手机中控：内嵌桌面 console、蓝牙 HID 手柄（GameSir-Nova 2 Lite）、「网上」UDP 手柄 | `console-apk/README.md` |
| `tools/` | 本地编译脚本 | `tools/build-firmware.sh` |
| `LICENSES/` | `Apache-2.0.txt`、`Personal-NonCommercial.txt` | — |

#### 手柄按键映射

**先更新两端。** 使用本仓库的[桌面中控包](03-DuckCode/microduck-hd1910/firmware/Microduck-BoBoMaker-Console.zip)，鸭子端需配套更新 `robotd`、`padd`、`netpadd`。解压中控包不会更新 TF 卡里的程序。板端部署和默认键位见 [R18 使用方法](03-DuckCode/microduck-hd1910/firmware/R18-使用方法.md#手柄按键映射)。

1. 连接鸭子，进入「运行」。退出自由溜达，松开按键，让摇杆回中，在模拟手柄下方展开「手柄按键映射」。
2. 选一个按键，从鸭子返回的列表里选动作，点击该行「保存」。等中控回读确认，约 1 秒后生效。「恢复」只还原当前按键。
3. 更换设备、切换策略或增删技能后点「刷新」。方向键绑定动作后会替代原功能，恢复默认后原功能重新生效。Y 和 B 仍分别控制头部与身体姿态。

可绑定的是单次动作及已配置的技能。行走、站立等持续策略不能直接绑定成单次动作。「鸭子技能」页安装技能后不会自动执行。商店需要单独运行的服务，默认连接 `http://127.0.0.1:8765`，可用 `BOBO_SKILL_STORE` 指定地址。

#### 自由溜达

需要新版 `robotd` 和 `tofd` 提供的 8×8 深度数据。启用行走策略、站稳后，在「运行」页选择「开启自由溜达」。按 Esc、操作手柄或点击「停止溜达」可退出，退出后仍保持平衡控制。使用条件和传感器限制见 [R18 自由溜达说明](03-DuckCode/microduck-hd1910/firmware/R18-使用方法.md#自由溜达桌面中控)。

#### BoBo 语音

- 当前通话由 `xiaozhi-bobotd` 里的 py-xiaozhi 完成。R3 / 菜单键（及网页手柄 R3）接通/挂断。
- AIC3104 采集和播放锁在 48000 Hz，避免麦克风开着时喇叭按 44100 Hz 打开失败、通话接通却没有声音。
- 主地址和备用 WebSocket 地址按 3 秒超时轮流尝试，直到连上或挂断。
- 空闲时 Python 不占声卡；接通时停 `duckmix-capture`，挂断后再开，LT/RT 叫声可继续。
- 说话时按 `llm.emotion` 做稀疏头部动作；关键词表可在中控编辑，热更新到 `/var/lib/robot/bobo-keywords.json`。

#### BoBoMaker 系统镜像与中控包

- 系统镜像：百度网盘「[Microduck-BoBoR18-20261202-v2.xz](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm)」，提取码 `8arm`。下载后解压，用 Win32 Disk Imager 直接选择 `img` 写入 TF 卡，卡容量不小于 29.1GB。镜像按约 32GB 的卡制作；64GB 或更大的卡也可以写，写入只占用前面约 29.1GB，多出来的空间不会自动扩成整张卡。
- 机器人中控：[`firmware/Microduck-BoBoMaker-Console.zip`](03-DuckCode/microduck-hd1910/firmware/Microduck-BoBoMaker-Console.zip)。解压后运行 `start.cmd` 或 `bash start.command`，页面 `http://127.0.0.1:8090`。
- 训练中控：[`04-TrainCode/Microduck-Training-Studio.zip`](04-TrainCode/Microduck-Training-Studio.zip)。解压后运行 `start-training.cmd` 或 `bash start-training.command`，页面 `http://127.0.0.1:8092`。
- 源码安装说明仍在 `firmware/R18-使用方法.md`、`firmware/R18-TF卡安装.md`。`pack-R18.bat` / `pack-R18.sh` 可本地打出 `Microduck-R18.zip`（大文件不入库）。

> 版本说明：中控版本号仍是 R17 V167（`CONSOLE_VERSION = '1.0.167'`）。R18 是板端安装包的名字，不是把中控版本改成 R18。BoBoMaker 是当前发布的 Zero 3W 系统镜像。

### 04-TrainCode —— 训练中控

存放独立的 Python 训练中控 `training-console/`（Microduck Training Studio R1.5.27），用于组织训练任务、查看奖励曲线与日志、评估仿真并导出 ONNX 与模型包。

| 组成 | 内容 | 入口 |
|------|------|------|
| `training-console/` | `studio.py`、`training_console.py`、`training/`（训练调度、模型导入、部署、SSH 等） | `training-console/start-training.cmd` / `start-training.command` |

- 配套固件为 0.15.1，骨架为官方骨架 + HD1910；含行走、起坐、捡物、滚翻、踢球等，并增加**竖叉（splits）**等任务配方与部署槽位。
- 运行中控页面的电脑需要 Python 3.10 或以上；训练本身需要 NVIDIA GPU + Linux/WSL2（或通过 SSH 连接训练服务器）。
- 训练中控不是机器人固件，不刷写板子、不直接控制舵机；导出策略后部署到机器人的 `policies/` 由 `robotd` 加载。
- 详细规则见 `training-console/README.zh-CN.md`。

```
04-TrainCode/
└── training-console/
    ├── start-training.cmd / start-training.command
    ├── training_console.py
    ├── studio.py
    ├── training/
    └── tests/
```

### 05-BOM —— 采购清单与硬件资料

- **`MicroDuck购买清单.md`** —— 逐项列出主板、舵机、TF 卡、驱动板、IMU、轴承、螺丝、摄像头、ToF、扬声器、手柄、电池、舵机线的型号、记录价格与购买链接；舵机分 XL330 与 HD1910 二选一。价格为清单内记录价，下单前请以商品页为准。
- **`BoBoDuck 套件需要自行购买的工具清单.docx`** —— 套件不含、需要自行购买的工具（2026-12-02）：飞特舵机板、多批头螺丝刀、可调电源（SPS-C3010S）、TF 读卡器、电烙铁、热熔枪。表内有购买指数、参考价格、用途和购买链接。
- **`01-主板资料整理/`** —— 按板子分子目录：`01-radxa/`（ZERO 3W 原理图、40pin、smb 包）、`02-orangepi/`（Orange Pi Zero 2W 相关资料）。
- **`02-飞特舵机/`** —— HD-1910 舵机手册 `HD-1910..07.pdf`。

### 06-tools —— 调试工具

- **`02-feite/`** —— `飞特舵机调试工具1.9.8.5(250729).7z`（飞特舵机上位机）、`CH340_URT.rar`（USB 转串口驱动）、`HD-1910..07.pdf`（舵机手册）。压缩包需自行解压后使用。
- **`01-XL330-M288-T/`** —— 目前为空目录。

### assets —— 素材

`logo.jpg` 用于文档抬头；`wechat.jpg` 为微信交流相关图片。

## 模块之间的关系

```
                ┌─────────────────────────────┐
                │ 05-BOM  采购：主板/舵机/... │
                └──────────────┬──────────────┘
                               │ 按清单买料
        ┌──────────────────────┼───────────────────────┐
        ▼                      ▼                       ▼
 01-3DPrint 外壳         02-PCB 电路板            舵机 + Radxa ZERO 3W
 （按舵机二选一）     （IMU + HAT + HUB）                │
        │                      │                        │
        └──────────装配────────┴────────────────────────┘
                               ▼
                 03-DuckCode 固件（当前镜像跑在香橙派 Zero 3W 上）
                 robotd + bobo 语音；控制 15 舵机 + IMU + 音频
                               │
              ┌────────────────┼────────────────┐
              ▼                ▼                ▼
       机器人中控 console   console-apk     04-TrainCode 训练中控
       （电脑浏览器 SSH）   （手机）        （训练并部署新策略）
```

- 外壳与舵机型号强绑定：`01-XL330-M288-T` 配 XL330，`02-HD-1910-C001` 配 HD-1910-C001。
- HAT 负责舵机总线与供电；HUB 把 4 路舵机总线合成一条再接到 HAT，并用大电容稳住供电。IMU 挂在同一条总线上（imu_to_dxl / imu_to_feetech）。
- 固件跑在板子上；中控通过 SSH 连机器人；BoBo 语音走云端，板端 `[bobo]` + `[audio]` 需开启。
- 训练中控产出策略，部署到 `policies/` 后由 `robotd` 加载。
- `06-tools` 用于舵机 ID/零点/限位与串口驱动，属装配标定阶段工具。

## 根目录文件说明

| 文件 | 作用 |
|------|------|
| `README.md` | 中文主文档（本文件），仓库入口 |
| `README_EN.md` | 英文文档，内容与本文对应 |
| `.gitignore` | 忽略 OS 文件（`.DS_Store`、`Thumbs.db`）、IDE 配置、构建产物（`build/`、`dist/`、`__pycache__/`）、切片文件（`*.gcode`、`*.3mf`）、训练输出（`runs/`、`*.pt`、`*.onnx`）、虚拟环境与临时文件等 |
| `LICENSE` | 根目录**没有**独立 LICENSE 文件；许可条款见下文及各子目录（如 `03-DuckCode/microduck-hd1910/LICENSE`） |

## 快速开始

### 前置条件

- 一台 3D 打印机（FDM 或 SLA），能打印 PLA/PETG，最好能打印 TPU
- 基本电子装配与焊接能力
- 会使用舵机调试上位机完成 ID、零点与限位设置
- （可选）训练自定义策略需要 NVIDIA GPU 与 Linux/WSL2 环境

### 制作顺序

1. **买料** —— 按 `05-BOM/MicroDuck购买清单.md` 采购零件；套件不含的螺丝刀、读卡器、电烙铁等工具见 `05-BOM/BoBoDuck 套件需要自行购买的工具清单.docx`。先确定舵机路线（XL330 或 HD-1910）。
2. **打印外壳** —— HD-1910 方案用 `01-3DPrint/02-HD-1910-C001/stl模型/`；XL330 方案用 `01-3DPrint/01-XL330-M288-T/`。
3. **打板与贴片** —— 用嘉立创 EDA 专业版打开 `02-PCB/01-IMU/`、`02-PCB/02-HAT/`、`02-PCB/03-HUB/` 下的 `.epro2` 工程下单。
4. **烧录 IMU** —— 使用 `02-PCB/01-IMU/firmware/imu_to_feetech_ReVA_FT6_SYNC15_UART_IRQ_v1.bin` 烧录 IMU 固件。
5. **装配** —— 装舵机、HAT、IMU、电池与外壳；用 `06-tools/02-feite/` 中的调试工具设置舵机 ID 与零点。
6. **准备系统** —— 下载 BoBoMaker 镜像（百度网盘「Microduck-BoBoR18-20261202-v2.xz」，提取码 `8arm`）。下载后解压，用 Win32 Disk Imager 直接选择 `img` 写入 TF 卡，卡容量不小于 29.1GB。更大的卡只会用到前面约 29.1GB。没有家庭 Wi-Fi 时连接热点 Microduck / 12345678，打开 http://10.42.0.1:8088。
7. **调试运行** —— 解压并启动 `Microduck-BoBoMaker-Console.zip` 里的 `start.cmd`（或 `start.command`），填写 `用户名@机器人IP`，按 **HOME → 保持 → 行走**。页面是 `http://127.0.0.1:8090`。
8. **训练（可选）** —— 解压并启动 `Microduck-Training-Studio.zip` 里的 `start-training.cmd`，页面是 `http://127.0.0.1:8092`。

> 每台机器人都需要核对自己的关节零位、方向、限位与 IMU，不能直接套用他人的标定结果。

## 版本与硬件对应

| 项目 | 当前版本 / 型号 | 位置 |
|------|------------------|------|
| 系统镜像 | BoBoMaker · 香橙派 Zero 3W | 百度网盘「Microduck-BoBoR18-20261202-v2.xz」 |
| 机器人固件 | 官方 0.15.1 · control.43 · API40 · BoBo 语音 | `03-DuckCode/microduck-hd1910/firmware/` |
| 板端安装包 | R18（`pack-R18` / `install-R18.sh`） | `firmware/R18-使用方法.md` |
| 机器人中控 | R17 V167（1.0.167）· BoBoMaker 中控包 | `firmware/Microduck-BoBoMaker-Console.zip` |
| 手机中控 | Flutter `console-apk` | `03-DuckCode/microduck-hd1910/console-apk/` |
| 训练中控 | R1.5.27 | `04-TrainCode/Microduck-Training-Studio.zip` |
| HAT 驱动板 | Rev.A（2026-10-15） | `02-PCB/02-HAT/` |
| 舵机 Hub 板 | v2（2026-12-02） | `02-PCB/03-HUB/` |
| IMU 模块 | imu_to_dxl（2026-10-15） | `02-PCB/01-IMU/` |
| 外壳 | XL330 版 / HD-1910 版 | `01-3DPrint/` |
| 当前主控 | 香橙派 Zero 3W（系统镜像） | `05-BOM/` |

## 致谢

本项目基于 [Pollen Robotics](https://pollen-robotics.com/) 的 [MicroDuck](https://github.com/pollen-robotics/microduck) 进行二次开发，感谢其在开源机器人领域的开创性工作。

同时感谢 [@kissqy](https://github.com/kissqy) 的 [Microduck-kissqy](https://github.com/kissqy/Microduck-kissqy) 项目：本仓库的外壳模型、HAT、IMU 与固件适配均以其为基础上继续改进；也感谢 [@fanhao375](https://github.com/fanhao375) 的 [microduck-replica](https://github.com/fanhao375/microduck-replica) 提供的早期模型参考。

- **原始项目：** [pollen-robotics/microduck](https://github.com/pollen-robotics/microduck)
- **参考项目：** [kissqy/Microduck-kissqy](https://github.com/kissqy/Microduck-kissqy)
- **RL 训练仓库：** [pollen-robotics/microduck_rl](https://github.com/pollen-robotics/microduck_rl)

## 开源协议

根目录未放置独立 LICENSE 文件，各部分遵循其来源项目的许可：

- **代码与固件：** Apache License 2.0（`03-DuckCode/microduck-hd1910/LICENSE`、`LICENSES/Apache-2.0.txt`）
- **本项目作者原创部分：** 个人非商业许可（`03-DuckCode/microduck-hd1910/LICENSES/Personal-NonCommercial.txt`）
- **3D 模型与设计：** 遵循原始 MicroDuck 项目的 CC BY-SA-NC 条款

完整条款请参阅原始项目的 [LICENSE](https://github.com/pollen-robotics/microduck/blob/main/LICENSE) 及上述子目录中的许可文件。

## 声明

本项目是基于官方 MicroDuck 0.15.1 的个人学习与开发项目，并非 Pollen Robotics 官方发布。除明确标注的官方及第三方代码、模型、素材外，本项目新增的固件适配、控制板、工具与文档为作者原创（部分使用 AI 工具辅助）。

作者原创部分仅供个人学习、研究与非商业使用；商业使用需事先取得作者书面授权。官方 Apache-2.0、第三方 MIT 及官方几何模型等仍遵循各自原许可证，不被本项目条款覆盖。

## 参与贡献

1. Fork 本仓库
2. 创建分支（`git checkout -b feature/YourFeature`）
3. 提交修改（`git commit -m 'Add YourFeature'`）
4. 推送分支（`git push origin feature/YourFeature`）
5. 发起 Pull Request

问题反馈与制作交流：

- **Issues：** [AiBoBoMaker/MicroDuck-BoBoRedesign Issues](https://github.com/AiBoBoMaker/MicroDuck-BoBoRedesign/issues)
- **Discussions：** [AiBoBoMaker/MicroDuck-BoBoRedesign Discussions](https://github.com/AiBoBoMaker/MicroDuck-BoBoRedesign/discussions)

---

<p align="center">
  由 <a href="http://opc.bobomaker.com">BoBoMaker</a> 社区维护
</p>

## 作者与交流

BoBoMaker，AI 硬件开发者

- 小红书：BoBoMaker
- 视频号：BoBoMaker
- 抖音：BoBoMaker

选型、装配、调试上遇到问题都欢迎来聊；加微信扫码即可，备注一下具体问题会更快对上。

![BoBoMaker 微信二维码](assets/wechat.jpg)

