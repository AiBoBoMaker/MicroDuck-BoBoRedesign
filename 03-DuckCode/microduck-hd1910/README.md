**简体中文** | [English](README.en.md)

# Microduck HD1910

基于 Microduck 官方 **0.15.1** 的飞特 HD1910 适配，包含机器人固件、BoBoMaker 控制台和独立训练中控。当前发布的系统固件是 **BoBoMaker**，面向香橙派 Zero 3W、官方骨架、15 个 HD1910。社区个人项目，与 Pollen Robotics 无官方隶属关系。

**源码公开；作者原创部分仅供个人非商业使用。第三方内容保留原许可证，范围见 [LICENSE](LICENSE)。**

**BoBoMaker 系统镜像已编译好**，可直接刷入 TF 卡。下载见下方「下载与使用」。

## 当前版本与源码

| 内容 | 当前版本 | 源码位置 |
| --- | --- | --- |
| 机器人固件与设备服务 | 官方 0.15.1 · control.43 · API40 | [firmware/](firmware/) |
| 机器人中控 | R17 V167（1.0.167） | [firmware/console/](firmware/console/) |
| 训练中控 | R1.5.27 | [04-TrainCode/training-console/](../../04-TrainCode/training-console/) |
| 公开系统镜像 | BoBoMaker · 香橙派 Zero 3W | [百度网盘「Microduck-BoBoR18-20261202-v2.xz」](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm) |

当前系统镜像是 **BoBoMaker**，写入香橙派 Zero 3W 的 TF 卡后即可启动。镜像不含已保存的家庭 Wi-Fi；开机没有家庭网络时会打开配网热点。

## 下载与使用

1. 下载 BoBoMaker 系统镜像。百度网盘分享「Microduck-BoBoR18-20261202-v2.xz」：[打开网盘](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm)，提取码 `8arm`。下载后解压，用 win32diskimager 直接选择 `img` 写入 TF 卡，卡容量不小于 29.1GB。
2. 没有已保存的家庭 Wi-Fi 时，开机连接热点 `Microduck`（密码 `12345678`），打开 `http://10.42.0.1:8088` 填写家庭 Wi-Fi。
3. 鸭子能 SSH 之后，把配置脚本传到板上执行。它会写入标定路径、HD1910 策略、语音对话、LT/RT 叫声，并打开板载声卡。声卡设备树有改动，或蓝牙没有控制器时，会重启整机，SSH 会断开。没有控制器时不要 `systemctl restart bluetooth`。IP 按这只鸭子的实际地址修改：

```powershell
scp "k:\MicroDuck-BoBoRedesign\03-DuckCode\microduck-hd1910\firmware\scripts\apply-r18-robotd-toml.sh" root@192.168.1.152:/tmp/
ssh root@192.168.1.152 "sed -i 's/\r$//' /tmp/apply-r18-robotd-toml.sh && sh /tmp/apply-r18-robotd-toml.sh"
```

4. [下载 BoBoMaker 中控](firmware/Microduck-BoBoMaker-Console.zip)，完整解压后运行 `start.cmd`；macOS/Linux 运行 `bash start.command`。页面地址为 `http://127.0.0.1:8090`。
5. 填写自己的 `用户名@机器人IP` 和 SSH 登录信息，连接后核对本机标定，按 **HOME → 保持 → 行走** 使用。镜像已预装机器人服务；已有系统需要升级时，可在中控“系统维护”安装随包固件。
6. 需要训练时，[下载本仓库的训练中控](../../04-TrainCode/Microduck-Training-Studio.zip)，运行 `start-training.cmd` 或 `bash start-training.command`，打开 `http://127.0.0.1:8092`。

训练使用 NVIDIA GPU + Linux/WSL2，先安装 git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。首次准备环境会下载固定版本的训练引擎和依赖。当前提供 14 类动作、35 种任务配方；具体使用见 [训练中控说明](../../04-TrainCode/training-console/README.zh-CN.md)。

## 近期改动

- 配网：Zero 3W 用 `hostapd` 开热点；扫描走 `iw`；页面可重新扫描或手填 SSID。家庭网由 `microduck-wpa.service` 保持，并可按优先级保存多个账号。
- Zero 3W 串口时钟改为 96 MHz、`baud_base` 6000000，舵机 1 Mbps 与蓝牙 1.5 Mbps 同时精确。蓝牙等 AIC 上电后再挂 UART1。`earlycon=off`。没有控制器时不要 `systemctl restart bluetooth`。
- BoBo 语音由 `firmware/deploy2tf/xiaozhi-bobotd` 的 py-xiaozhi 通话；AIC3104 收发都用 48000 Hz；多个 WebSocket 地址每个试 3 秒并轮询。
- 中控顶栏四个入口：硬件测试、舵机编号、调试、运行。前两个会停掉 `robotd`，用板上串口看 IMU、麦克风和喇叭，或扫描并改舵机编号。不另接 URT 调试板。
- 手机 APK 增加「网上」UDP 手柄，对应板上的 `netpadd`。鸭子也可以跑 `firmware/console/mobile_web.py`，浏览器打开 `http://鸭子IP:8091/`。该页的 AI 标签还没有接上语音。
- Windows 上检测舵机回应：运行 [firmware/tools/feetech_bus_scan.py](firmware/tools/feetech_bus_scan.py)。

## 从源码使用

- 机器人中控启动入口：`firmware/console/start.cmd` 或 `start.command`。
- 训练中控启动入口：`../../04-TrainCode/training-console/start-training.cmd` 或 `start-training.command`。
- 固件编译：[BUILD.md](docs/BUILD.md)。编译不是日常使用的前置要求。
- 发布版本与验证范围：[BASELINE.md](docs/BASELINE.md)。完整来源及校验记录：[PUBLICATION-MANIFEST.json](PUBLICATION-MANIFEST.json)。
- 许可与第三方来源：[LICENSE](LICENSE) · [THIRD-PARTY.md](docs/THIRD-PARTY.md)。

每台机器人都需要核对自己的关节零位、方向、限位和 IMU。程序、模型和原有控制实现按交付包同步；本次源码公开不扩大原有模型的实机验收范围。
