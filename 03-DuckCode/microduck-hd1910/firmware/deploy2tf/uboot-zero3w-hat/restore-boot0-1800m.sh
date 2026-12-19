#!/bin/sh
# On a PC with the TF inserted (NOT on a bricked duck). Restores 1GB Zero 3W boot0 only.
# Usage: sudo sh restore-boot0-1800m.sh /dev/sdX
# sdX = the whole TF (58G class), never a partition like sdb1, never the PC system disk.
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
boot0=$here/boot0_sdcard_orangepizero3w_1800M.fex
dev=${1:-}

if [ "$(id -u)" -ne 0 ]; then
	echo "需要 root"
	exit 1
fi
if [ -z "$dev" ] || [ ! -b "$dev" ]; then
	echo "用法： sudo sh $0 /dev/sdX"
	echo "先 lsblk 看 58G 左右的 TF 整盘。"
	exit 1
fi
case "$dev" in
	*p[0-9]|*[0-9])
		# allow mmcblk1 but not mmcblk1p1; allow sdb not sdb1
		case "$dev" in
			*p[0-9]|*p[0-9][0-9]|/dev/sd*[0-9]|/dev/nvme*p[0-9]*)
				echo "必须是整盘，不要分区：$dev"
				exit 1
				;;
		esac
		;;
esac
if [ ! -f "$boot0" ]; then
	echo "缺少 $boot0"
	exit 1
fi
echo "将把 1800M boot0 写到 $dev 的 8k seek=1（不动分区、不改 boot_package）"
lsblk "$dev"
echo "5 秒后开始，Ctrl-C 取消"
sleep 5
dd if="$boot0" of="$dev" bs=8k seek=1 conv=fsync
sync
echo "完成。TF 插回鸭子上电。"
