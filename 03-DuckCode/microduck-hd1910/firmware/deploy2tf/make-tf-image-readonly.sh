#!/bin/bash
# Read-only TF image: no deletes, no zerofree, no lost+found touches.
# Usage: sudo bash make-tf-image-readonly.sh /dev/sda /path/out.img.xz
set -euo pipefail

dev=${1:-}
out=${2:-}
pw=${SUDO_PASS:-}

die() { echo "错误: $*" >&2; exit 1; }
say() { echo "==> $*"; }

[ "$(id -u)" -eq 0 ] || die "需要 root"
[ -n "$dev" ] && [ -b "$dev" ] || die "用法: $0 /dev/sda /path/out.img.xz"
[ -n "$out" ] || die "需要输出路径"

case "$out" in
  *.img.xz) ;;
  *.img) out=$out.xz ;;
  *.xz) ;;
  *) out=$out.img.xz ;;
esac

disk=$(basename "$dev")
case "$disk" in
  *p[0-9]|sd[a-z][0-9]|nvme*p[0-9]*) die "$dev 是分区，请用整盘" ;;
esac

root_src=$(findmnt -n -o SOURCE / 2>/dev/null || true)
case "$root_src" in
  "$dev"|"$dev"p*|"$dev"[0-9]*) die "拒绝：不能镜像本机系统盘" ;;
esac

bak=$(dirname "$out")/$(basename "$out" .img.xz)-calibration
log=$(dirname "$out")/$(basename "$out" .img.xz)-image.log
mkdir -p "$(dirname "$out")" "$bak"
: >"$log"
exec > >(tee -a "$log") 2>&1

say "盘信息"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT,MODEL "$dev"

# Find root partition and mount RO only for calib backup copy
work=$(mktemp -d /tmp/microduck-ro-XXXXXX)
cleanup() {
  set +e
  if mountpoint -q "$work/root" 2>/dev/null; then
    umount "$work/root" 2>/dev/null || umount -l "$work/root" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

say "卸载 $dev 上已有挂载"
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
  mkdir -p "$work/root"
  if mount -o ro "$part" "$work/root" 2>/dev/null; then
    if [ -d "$work/root/etc" ] && { [ -f "$work/root/etc/orangepi-release" ] || [ -f "$work/root/etc/robot/robotd.toml" ]; }; then
      root_part=$part
      break
    fi
    umount "$work/root" 2>/dev/null || true
  fi
done <<EOF
$(lsblk -lnpo NAME,TYPE "$dev" | awk '$2=="part"{print $1}')
EOF
[ -n "$root_part" ] || die "找不到鸭子根分区"

say "只读备份标定相关（含 /root/calib-backup-*）到 $bak"
found=0
if [ -d "$work/root/etc/robot/feetech-ft5" ]; then
  cp -a "$work/root/etc/robot/feetech-ft5/." "$bak/" 2>/dev/null || true
fi
for d in "$work/root"/root/calib-backup-*; do
  if [ -d "$d" ]; then
    name=$(basename "$d")
    mkdir -p "$bak/$name"
    cp -a "$d/." "$bak/$name/"
    found=$((found + 1))
    say "已复制 $name"
  fi
done
# empty feetech dir is expected after clear; backup folder should exist
ls -la "$bak" || true
umount "$work/root"
trap - EXIT
rm -rf "$work"

start=$(cat "/sys/class/block/$(basename "$root_part")/start")
psize=$(cat "/sys/class/block/$(basename "$root_part")/size")
img_bytes=$(((start + psize) * 512))
count=$(((img_bytes + 4194303) / 4194304))
say "只读 dd：从盘头到分区结束，$img_bytes 字节 → $out （不改 TF 任何文件）"
df -h "$(dirname "$out")"

rm -f "$out"
dd if="$dev" bs=4M iflag=fullblock count="$count" status=progress | xz -T0 -6 -c >"$out"
sync
xz -t "$out"
ls -lh "$out" "$bak"
if [ -n "${SUDO_USER:-}" ]; then
  chown -R "$SUDO_USER:$SUDO_USER" "$out" "$bak" "$log" 2>/dev/null || true
fi
say "完成。TF 卡未做任何写入。输出 $out"
