[简体中文](README.md) | **English**

# Microduck HD1910

A Feetech HD1910 adaptation based on official Microduck **0.15.1**, including robot firmware, the BoBoMaker console, and an independent Training Studio. The current system firmware is **BoBoMaker** for the Orange Pi Zero 3W, the official chassis, and 15 HD1910 servos. This is a personal community project with no official affiliation to Pollen Robotics.

**Source is published; the author's original work is licensed for personal noncommercial use only. Third-party content retains its original licenses. See [LICENSE](LICENSE).**

**The BoBoMaker system image is already built** and can be flashed to a microSD card. The download is in Download and use below.

**Flash STM32 FT6 separately on a newly built IMU:** [download and flashing guide](../hardware/IMU-FIRMWARE.en.md); installing control.43 on ZERO does not program the external IMU.

## Current versions and source

| Component | Current version | Source |
| --- | --- | --- |
| Robot firmware and device services | Official 0.15.1 · control.43 · API40 | [firmware/](firmware/README.en.md) |
| Robot Console | R17 V167 (1.0.167) | [Robot Console guide](firmware/console/README.en.md) |
| Training Studio | R1.5.27 | [04-TrainCode/training-console/](../../04-TrainCode/training-console/) |
| Public system image | BoBoMaker · Orange Pi Zero 3W | [Baidu Pan “Microduck-BoBoR18-20261202-v2.xz”](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm) |

The current system image is **BoBoMaker**. Flash it to a microSD card and boot it on an Orange Pi Zero 3W. The image has no saved home Wi-Fi; with no home network it opens the setup hotspot.

## Download and use

1. Download the BoBoMaker system image. Baidu Pan share “Microduck-BoBoR18-20261202-v2.xz”: [open the share](https://pan.baidu.com/s/1wVs9DvYbNtQNYwfujdzZhg?pwd=8arm), extraction code `8arm`. After downloading, decompress it and use Win32 Disk Imager to write the `img` to a TF card of at least 29.1 GB.
2. With no saved home Wi-Fi, join `Microduck` (password `12345678`) and open `http://10.42.0.1:8088` to enter the home network.
3. Once the duck accepts SSH, copy the config script to the board and run it. It writes the calibration path, the HD1910 policies, voice chat, and the LT/RT sounds, and it enables the onboard sound card. If the sound-card device tree changes, or Bluetooth has no controller, the board reboots and the SSH session drops. Do not `systemctl restart bluetooth` when the controller is missing. Replace the IP with this duck's address:

```powershell
scp "k:\MicroDuck-BoBoRedesign\03-DuckCode\microduck-hd1910\firmware\scripts\apply-r18-robotd-toml.sh" root@192.168.1.152:/tmp/
ssh root@192.168.1.152 "sed -i 's/\r$//' /tmp/apply-r18-robotd-toml.sh && sh /tmp/apply-r18-robotd-toml.sh"
```

4. [Download the BoBoMaker console](firmware/Microduck-BoBoMaker-Console.zip), extract it, and run `start.cmd`; on macOS / Linux run `bash start.command`. The local page is `http://127.0.0.1:8090`.
5. Enter your own `username@robot-IP` and SSH details. Check your robot's calibration, then follow **HOME → hold → walk**. The image preinstalls robot services; upgrade an existing system using “系统维护 → 随包固件” (System Maintenance → Bundled Firmware).
6. For training, [download this repository's Training Studio](../../04-TrainCode/Microduck-Training-Studio.zip), run `start-training.cmd` or `bash start-training.command`, and open `http://127.0.0.1:8092`.

Training uses an NVIDIA GPU and Linux / WSL2. Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) first. Initial environment preparation downloads a pinned training engine and dependencies. There are currently 14 action categories and 35 task recipes; see the [training console README](../../04-TrainCode/training-console/README.en.md).

## Recent changes

- Setup: the Zero 3W hotspot is `hostapd`. Scanning uses `iw`. The page can rescan or take a typed SSID. `microduck-wpa.service` keeps home Wi-Fi up, and several saved networks can be ranked by priority.
- Zero 3W UART clock is 96 MHz with `baud_base` 6000000, so servo 1 Mbps and Bluetooth 1.5 Mbps are both exact. Bluetooth attaches UART1 only after the AIC core is powered. `earlycon=off`. Do not `systemctl restart bluetooth` when the controller is missing.
- BoBo voice is the py-xiaozhi client in `firmware/deploy2tf/xiaozhi-bobotd`. AIC3104 capture and playback both use 48000 Hz. Several WebSocket URLs are tried for 3 seconds each, in rotation.
- The console top bar has four entries: hardware test, servo numbering, debug, and run. The first two stop `robotd` and use the board UART to check the IMU, microphone, and speaker, or to scan and renumber servos. A separate URT board is not required.
- The phone APK adds a “Network” UDP gamepad, which talks to `netpadd` on the duck. The duck can also run `firmware/console/mobile_web.py`; a browser opens `http://<duck-ip>:8091/`. The AI tab on that page is not connected to voice yet.
- On Windows, check which servos answer by running [firmware/tools/feetech_bus_scan.py](firmware/tools/feetech_bus_scan.py).

## Using the source

- Robot Console launcher: `firmware/console/start.cmd` or `start.command`.
- Training Studio launcher: `../../04-TrainCode/training-console/start-training.cmd` or `start-training.command`.
- Firmware compilation: [BUILD.md](docs/BUILD.en.md). Compilation is not required for daily use.
- Release versions and validation scope: [BASELINE.md](docs/BASELINE.en.md). Provenance and checksums: [PUBLICATION-MANIFEST.json](PUBLICATION-MANIFEST.json).
- Licensing and third-party sources: [LICENSE](LICENSE) · [THIRD-PARTY.md](docs/THIRD-PARTY.en.md).

Each robot needs its own joint zero, direction, limit, and IMU checks. Programs, models, and existing control implementation were synchronized from the delivery packages; publication of source does not expand the original real-robot acceptance scope.
