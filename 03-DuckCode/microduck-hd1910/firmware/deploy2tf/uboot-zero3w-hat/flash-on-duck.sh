#!/bin/sh
# Run ON the Orange Pi Zero 3W. Writes HAT-safe U-Boot to the TF whole disk.
# Usage: sudo sh flash-on-duck.sh [/dev/mmcblk0]
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
root_part=$(findmnt -n -o SOURCE / 2>/dev/null || true)
root_disk=
case "$root_part" in
	/dev/mmcblk*[0-9]p[0-9]*) root_disk=${root_part%%p[0-9]*} ;;
	/dev/sd*[0-9]) root_disk=$(printf '%s' "$root_part" | sed 's/[0-9]*$//') ;;
esac
dev=${1:-${root_disk:-}}

if [ "$(id -u)" -ne 0 ]; then
	echo "需要 root： sudo sh $0 [整盘，例如 /dev/mmcblk1]"
	exit 1
fi
if [ -z "$dev" ]; then
	echo "说不清启动盘。请执行： lsblk ；然后 sudo sh $0 /dev/mmcblk1"
	exit 1
fi
if [ ! -b "$dev" ]; then
	echo "没有块设备 $dev"
	exit 1
fi
case "$dev" in
	*p[0-9]|*p[0-9][0-9])
		echo "必须是整盘（$dev 像是分区）。根分区在 ${root_part:-?}，整盘用 ${root_disk:-/dev/mmcblk1}"
		exit 1
		;;
esac

boot0=$here/boot0_sdcard.fex
pkg=$here/boot_package.fex
if [ ! -f "$boot0" ]; then
	if [ -f "$here/boot0_sdcard_orangepizero3w.fex" ]; then
		boot0=$here/boot0_sdcard_orangepizero3w.fex
	fi
fi
if [ ! -f "$boot0" ] || [ ! -f "$pkg" ]; then
	echo "缺少 boot0_sdcard.fex / boot_package.fex。先在电脑上跑 scripts/build-uboot-zero3w-hat.sh"
	exit 1
fi
pkg_size=$(wc -c < "$pkg")
if [ "$pkg_size" -lt 100000 ]; then
	echo "boot_package.fex 只有 ${pkg_size} 字节，不是编好的包。"
	exit 1
fi

echo "设备："
lsblk "$dev"
backup=/root/uboot-backup-20m.bin
echo "备份前 20MB → $backup （不要放 /tmp，重启会丢）"
dd if="$dev" of="$backup" bs=1M count=20 status=none conv=fsync
# 1GB Zero 3W 的 DRAM 初始化在 boot0 里。HAT 补丁只在 boot_package（U-Boot）。
# 默认不覆盖 boot0，避免 2400MHz 的 boot0 把 1GB 颗粒训挂。
if [ "${FLASH_BOOT0:-no}" = yes ]; then
	echo "写入 boot0 (8k seek=1) 和 boot_package (8k seek=2050)"
	dd if="$boot0" of="$dev" bs=8k seek=1 conv=fsync
else
	echo "只写 boot_package (8k seek=2050)，保留厂版 boot0"
fi
dd if="$pkg" of="$dev" bs=8k seek=2050 conv=fsync
sync
echo "完成。sudo reboot 后不应再停在 Hit any key。进 U-Boot 请连敲三次 s。"
echo "若变砖：另一台电脑把 uboot-backup-20m.bin 按 bs=1M 写回 TF 开头。"
