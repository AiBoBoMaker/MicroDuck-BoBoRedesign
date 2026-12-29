#!/bin/sh
# One-shot on the duck: wipe old daemon/xiaozhi bins, install R18, then xiaozhi-bobotd.
# Usage: sudo sh /tmp/microduck-r18-bobo/install-all.sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)

if [ "$(id -u)" -ne 0 ]; then
	echo "请用 root：sudo sh $0"
	exit 1
fi
if [ ! -f "$HERE/r18/install-R18.sh" ]; then
	echo "缺少 $HERE/r18/install-R18.sh"
	exit 1
fi
if [ ! -f "$HERE/xiaozhi-bobotd/install.sh" ]; then
	echo "缺少 $HERE/xiaozhi-bobotd/install.sh"
	exit 1
fi

echo "==> 停止并清掉旧鸭子程序（模型目录保留，再用包内 models 补齐）"
for u in robotd padd netpadd btd mediad tofd updaterd configd gamesir-xboxd \
	xiaozhi-bobotd aic3104-init duckmix-capture; do
	systemctl stop "$u" 2>/dev/null || true
	systemctl disable "$u" 2>/dev/null || true
done
rm -rf /opt/robot/daemon /opt/xiaozhi-bobotd
rm -f /usr/local/bin/robotctl /usr/local/bin/robotd /usr/local/sbin/gamesir-xboxd

if [ -d "$HERE/models" ]; then
	echo "==> 放入策略模型 /opt/robot/feetech-ft5-r5/models"
	mkdir -p /opt/robot/feetech-ft5-r5/models
	cp -a "$HERE/models/." /opt/robot/feetech-ft5-r5/models/
fi

echo "==> 安装 R18（Zero 3W 选 3，其余回车，写 UART/ONNX 选 y）"
sh "$HERE/r18/install-R18.sh"
if [ ! -f /opt/robot/daemon/current/bin/robotd ]; then
	echo "R18 装完仍没有 /opt/robot/daemon/current/bin/robotd，停止。"
	exit 1
fi

python3 "$HERE/motion-plaza/install.py"

echo "==> 安装 xiaozhi-bobotd"
export DEBIAN_FRONTEND=noninteractive
apt-get install -y python3-venv python3-pip libportaudio2 libopus0 >/dev/null 2>&1 || true
sh "$HERE/xiaozhi-bobotd/install.sh"

if [ -f "$HERE/kernel-audio/install-audio-modules.sh" ]; then
	echo "==> 安装 A733 音频模块（snd-soc-tlv320aic3x）"
	sh "$HERE/kernel-audio/install-audio-modules.sh"
fi

systemctl daemon-reload
systemctl enable --now robotd.service padd.service gamesir-xboxd.service 2>/dev/null || true
systemctl enable --now xiaozhi-bobotd.service 2>/dev/null || true
systemctl enable aic3104-init.service 2>/dev/null || true

if [ -f "$HERE/uboot-zero3w-hat/flash-on-duck.sh" ]; then
	root_part=$(findmnt -n -o SOURCE / 2>/dev/null || true)
	case "$root_part" in
		/dev/mmcblk*)
			echo "==> 写入 U-Boot（底层 UART 1 Mbps），先备份前 20MB"
			sh "$HERE/uboot-zero3w-hat/flash-on-duck.sh"
			;;
		*)
			echo "根分区是 ${root_part:-未知}，不是 TF 卡，不写 U-Boot。"
			exit 1
			;;
	esac
fi

echo
echo "完成。现在执行：sudo reboot"
echo "重启后 U-Boot 和 aic3104 模块才生效。"
echo "OTA：sudo editor /etc/xiaozhi-bobotd.env"
echo "自检：systemctl status robotd xiaozhi-bobotd --no-pager"
