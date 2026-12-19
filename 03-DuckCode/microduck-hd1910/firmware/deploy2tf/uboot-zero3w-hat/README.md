# Zero 3W HAT UART0 U-Boot

HAT 与板子同时上电时，舵机总线会占用 UART0。原厂 U-Boot 把任意 RX 当“Hit any key”，会停在倒计时。这份包把中断条件改成连敲三次 `s`。

## 电脑上编译（WSL Ubuntu，root）

在 `firmware/` 下：

```
pack-uboot-hat.bat
```

或：

```
wsl -e bash scripts/build-uboot-zero3w-hat.sh
```

首次会装工具链并编 U-Boot，可能要几十分钟。产物写回本目录。

## 鸭子上刷

整盘 `/dev/mmcblk0`，不要 `mmcblk0p1`。

```
sudo sh flash-on-duck.sh
sudo reboot
```

脚本会先把前 20MB 备份成 `uboot-backup-20m.bin`。变砖时在另一台电脑把这份备份按 `bs=1M` 写回 TF 开头。
