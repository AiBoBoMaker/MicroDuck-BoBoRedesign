#!/bin/sh
# 在另一台 Linux 上，把读卡器里的鸭子 TF 卡做成 xz 镜像。
# 不要在鸭子本机上对正在启动的那张卡运行。
#
# 不改分区表，不缩小文件系统。只读整张卡，从盘开头读到最后一个分区结束
# （分区前面的 U-Boot 会一起进去）。空闲块先写成 0，xz 才会小。
#
# 会改源卡里的两样内容：删掉已保存的 Wi-Fi；标定留在卡上，并复制一份到电脑。
#
# 用法：
#   sudo sh make-tf-image.sh /dev/sdb
#   sudo sh make-tf-image.sh --yes /dev/sdb /home/me/duck.img.xz
#
# 写回另一张不小于该镜像解压尺寸的卡：
#   xz -dc duck.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
set -eu

yes=0
if [ "${1:-}" = "--yes" ]; then
	yes=1
	shift
fi

dev=${1:-}
out=${2:-}

die() {
	printf '错误: %s\n' "$*" >&2
	exit 1
}

say() {
	printf '==> %s\n' "$*"
}

if [ "$(id -u)" -ne 0 ]; then
	die "需要 root： sudo sh $0 /dev/sdb"
fi
if [ -z "$dev" ]; then
	echo "用法： sudo sh $0 [--yes] /dev/sdb [/path/duck.img.xz]"
	echo "先 lsblk，确认读卡器对应的整盘，不要选带分区号的那一项。"
	exit 1
fi
if [ ! -b "$dev" ]; then
	die "没有块设备 $dev"
fi
disk_name=$(basename "$dev")
case "$disk_name" in
	mmcblk[0-9]*p[0-9]*|nvme[0-9]*p[0-9]*|sd[a-z][0-9]*)
		die "$dev 是分区。请改用整盘，例如 /dev/sdb 或 /dev/mmcblk0"
		;;
esac
command -v xz >/dev/null 2>&1 || die "需要 xz"

root_src=$(findmnt -n -o SOURCE / 2>/dev/null || true)
case "$root_src" in
	"$dev"|"$dev"p[0-9]|"$dev"p[0-9][0-9]|"$dev"[0-9]|"$dev"[0-9][0-9])
		die "拒绝： $dev 是当前系统的启动盘。把 TF 卡插到另一台 Linux 的读卡器上再运行。"
		;;
esac

if [ -z "$out" ]; then
	home_dir=${SUDO_USER:+/home/$SUDO_USER}
	if [ -z "$home_dir" ] || [ ! -d "$home_dir" ]; then
		home_dir=$HOME
	fi
	out=$home_dir/Microduck-TF-$(date +%Y%m%d-%H%M).img.xz
fi
case "$out" in
	*.img.xz) ;;
	*.xz) ;;
	*.img) out=$out.xz ;;
	*) out=$out.img.xz ;;
esac
backup=$(dirname "$out")/$(basename "$out" .img.xz)-calibration
mkdir -p "$(dirname "$out")" "$backup"

echo "==== 盘 ===="
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT,MODEL "$dev"
echo
echo "不改分区表，不缩小文件系统。"
echo "输出： $out"
echo "标定备份： $backup"
echo

if [ "$yes" -ne 1 ]; then
	printf "确认要读取 %s 。输入设备名继续： " "$dev"
	read -r answer
	if [ "$answer" != "$dev" ]; then
		echo "已取消"
		exit 1
	fi
fi

work=$(mktemp -d /tmp/microduck-tf-image-XXXXXX)
root_mnt=""
cleanup() {
	set +e
	if [ -n "$root_mnt" ]; then
		umount "$root_mnt" 2>/dev/null || umount -l "$root_mnt" 2>/dev/null || true
	fi
	rm -rf "$work"
}
trap cleanup EXIT

say "卸载 $dev"
while read -r mp; do
	[ -n "$mp" ] || continue
	umount -R "$mp" || umount -l "$mp" || die "卸不掉 $mp"
done <<EOF
$(lsblk -lnpo MOUNTPOINT "$dev" | awk 'NF')
EOF
sleep 1

root_part=""
while read -r part; do
	[ -b "$part" ] || continue
	mnt=$work/$(basename "$part")
	mkdir -p "$mnt"
	if mount -o rw "$part" "$mnt" 2>/dev/null; then
		if [ -d "$mnt/etc" ] && { [ -f "$mnt/etc/orangepi-release" ] || [ -f "$mnt/etc/robot/robotd.toml" ] || [ -d "$mnt/opt/robot" ]; }; then
			root_mnt=$mnt
			root_part=$part
			break
		fi
		umount "$mnt" 2>/dev/null || true
	fi
done <<EOF
$(lsblk -lnpo NAME,TYPE "$dev" | awk '$2=="part"{print $1}')
EOF
[ -n "$root_part" ] || die "没有在 $dev 上找到鸭子的根分区"
say "根分区 $root_part"

say "备份标定到 $backup"
found=0
for name in hd1910-calibration.toml hd1910-calibration.saved.toml hd1910-calibration.previous.toml hd1910-midpoint-invalidated.json; do
	src=$root_mnt/etc/robot/feetech-ft5/$name
	if [ -f "$src" ]; then
		cp -a "$src" "$backup/$name"
		found=$((found + 1))
		say "已备份 /etc/robot/feetech-ft5/$name"
	fi
done
if [ "$found" -eq 0 ]; then
	die "没有找到标定文件，停止"
fi

say "清除已保存的 Wi-Fi"
rm -f "$root_mnt"/etc/NetworkManager/system-connections/* 2>/dev/null || true
mkdir -p "$root_mnt/etc/NetworkManager/system-connections"
chmod 700 "$root_mnt/etc/NetworkManager/system-connections" 2>/dev/null || true
rm -f "$root_mnt"/var/lib/NetworkManager/* 2>/dev/null || true
mkdir -p "$root_mnt/var/lib/NetworkManager"
rm -f "$root_mnt"/var/lib/dhcp/*.leases "$root_mnt"/var/lib/dhcpcd5/*.lease 2>/dev/null || true
rm -f "$root_mnt/root/microduck-hotspot.log"
sync
umount "$root_mnt"
root_mnt=""

if command -v zerofree >/dev/null 2>&1; then
	say "把空闲块写成 0，方便 xz 变小。不改分区。"
	zerofree -v "$root_part" || say "zerofree 没做成，继续读盘"
fi

start=$(cat "/sys/class/block/$(basename "$root_part")/start")
psize=$(cat "/sys/class/block/$(basename "$root_part")/size")
end=$((start + psize - 1))
img_bytes=$(((end + 1) * 512))
say "从盘头读到分区结束，$img_bytes 字节 → $out"
rm -f "$out"
dd if="$dev" bs=4M iflag=fullblock status=progress count=$(((img_bytes + 4194303) / 4194304)) | xz -T0 "-${XZ_LEVEL:-6}" -c > "$out"
sync
if [ -n "${SUDO_USER:-}" ]; then
	chown -R "$SUDO_USER:$SUDO_USER" "$out" "$backup" 2>/dev/null || true
fi
xz -t "$out"
ls -lh "$out" "$backup"
echo
echo "完成。分区表没有改。"
echo "标定仍在源卡里，备份在 $backup"
echo "源卡上的已保存 Wi-Fi 已去掉。"
echo "刷卡： xz -dc $(basename "$out") | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress"
