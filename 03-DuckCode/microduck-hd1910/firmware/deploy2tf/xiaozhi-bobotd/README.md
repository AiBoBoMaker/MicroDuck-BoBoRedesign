# xiaozhi-bobotd：鸭子上的 py-xiaozhi

BoBo 语音不再嵌在 `robotd` 里开关 `arecord`/`aplay`。通话走独立的 **py-xiaozhi** Python 进程（本目录的 `bobotd.py` + `py-xiaozhi/`）。

手柄 **R3** 和 **菜单键（Guide）** 不变：`padd` → `robot.voice` → `robotd` 往 Unix socket 写 `toggle`。第一次接通，再按挂断。

参考实现：`F:\workspace\opcWorkStation\cankao\py-xiaozhi-main`（[huangjunsen0406/py-xiaozhi](https://github.com/huangjunsen0406/py-xiaozhi)）。

## 和以前的差别

| | 旧：bobo 编进 robotd | 现在：xiaozhi-bobotd |
|---|---|---|
| 谁连小智 | Rust `bobo` crate | Python `AudioPlugin` + websocket |
| 麦/喇叭 | 每句 TTS 杀 `arecord` 再开 `aplay` | sounddevice 在**一次通话**里保持流 |
| 空闲声卡 | robotd 鸭叫 | 挂断后关掉 codec，鸭叫可继续 |
| 唤醒 | 仍是 R3 / 菜单键 | 同左；不跑 Sherpa 唤醒词 |

idle 时 Python **不占** AIC3104。接通时会 `systemctl stop duckmix-capture`，挂断再 start。

## 部署到鸭子

1. 把 **整份** `py-xiaozhi-main` 拷进本目录的 `py-xiaozhi/`（见下一节）。
2. 把本文件夹拷到鸭子，例如 `/tmp/xiaozhi-bobotd`。
3. SSH 上鸭子：

```sh
cd /tmp/xiaozhi-bobotd
sudo sh install.sh
sudo editor /etc/xiaozhi-bobotd.env   # 填 OTA / token，与 robotd.toml [bobo] 一致
sudo systemctl restart xiaozhi-bobotd
```

4. 打开 `robotd` 的语音开关（`/etc/robotd.toml` 或现有配置）：

```toml
[bobo]
enabled = true
url = "http://music.ota.bobomaker.com/xiaozhi/ota/"
token = ""
```

`url` 和 `/etc/xiaozhi-bobotd.env` 里的 `XIAOZHI_OTA_URL` 应是同一套小智 OTA。`robotd` 不再自己连 websocket，但仍用 `enabled` / `url` 决定按键是否有效。

5. 按 R3。日志：

```sh
journalctl -u xiaozhi-bobotd -f
journalctl -u robotd -f | grep 语音
cat /run/xiaozhi-bobotd/status.json
```

## 如何放进 `py-xiaozhi/`

安装脚本要求：

```
xiaozhi-bobotd/
  bobotd.py
  install.sh
  py-xiaozhi/          ← 这里是上游客户端
    main.py
    src/
    libs/
```

在 **Windows 开发机**上（PowerShell）：

```powershell
$src = "F:\workspace\opcWorkStation\cankao\py-xiaozhi-main"
$dst = "K:\MicroDuck-BoBoRedesign\03-DuckCode\microduck-hd1910\firmware\deploy2tf\xiaozhi-bobotd\py-xiaozhi"
robocopy $src $dst /E /XD .git .github .vscode .unifypy documents __pycache__ node_modules
```

在 **鸭子**上若已有 zip：

```sh
unzip -q py-xiaozhi-main.zip -d /tmp
cp -a /tmp/py-xiaozhi-main /opt/xiaozhi-bobotd/py-xiaozhi
```

不要拷 GUI 文档站点（`documents/`）也能跑；`src/` 和 `libs/`（libopus）必须在。

## 鸭子上还要有什么

- Python **3.9–3.12**、`python3-venv`、`python3-pip`
- PortAudio（`sounddevice`）：Debian/Armbian 一般 `sudo apt install libportaudio2`
- 系统 `libopus0`；若没有，py-xiaozhi 会找 `libs/libopus/linux/arm64`
- 已经能出声的 AIC3104（`aplay -l | grep aic3104`）
- 能访问小智 OTA / websocket 的网络

`pip` 用 `requirements-duck.txt`（无 PyQt、无 Sherpa、无 OpenCV），适合 Zero 内存。

首次 `pip install` 在板上会较慢。可在同架构机器做好 venv 再拷 `/opt/xiaozhi-bobotd/venv`。

## 按键路径

```
手柄 R3 / Guide
    → padd  Call::RobotVoice
    → robotd  voice_toggle
    → UnixStream  /run/xiaozhi-bobotd/control.sock   "toggle\n"
    → bobotd.py
         idle → 停 duckmix → 开 sounddevice → start_auto_conversation()
         通话中 → abort + 关 websocket + 关 codec → 启 duckmix
    → 每 200 ms robotd 读 status.json
         phase / call_active / emotion / stt
         关键词仍由 robotd 匹配 [[bobo.keyword]]
```

网页手柄的「对话」键仍是同一条 `robot.voice`。

## 常见问题

**按 R3 没反应，robotd 打「xiaozhi-bobotd 没接到按键」**  
服务没起来，或 socket 不在。`systemctl status xiaozhi-bobotd`，确认 `/run/xiaozhi-bobotd/control.sock`。

**Device busy / 没声音**  
通话中不要同时跑硬件测试、编号、`arecord`。挂断后再鸭叫。确认 `XIAOZHI_ALSA_HINT=aic3104` 能匹配 `python3 -c "import sounddevice as sd; print(sd.query_devices())"`。

**连上就断、OTA 失败**  
`XIAOZHI_OTA_URL` 与中控/小智后台设备 MAC 一致。Device-Id 仍是 WLAN MAC（小智激活用）。

**不想用 Python**  
不要 enable `xiaozhi-bobotd`；旧的 Rust `bobo` 源码还在 `firmware/bobo/src/session.rs`，但 `robotd` 已改为只走本桥。要回切需把 `lib.rs` 的 `run` 改回 `session`。
