#!/usr/bin/env bash
# 在 Ubuntu 上把整张鸭子 TF 卡做成 xz 镜像。
#
# 不缩小分区，不跑 zerofree，不改开机扩容。
# 只做两件事：清掉已保存的 Wi-Fi，删掉正在使用的标定文件。
# 已有的 hd1910-calibration.bac 不动。
#
# 用法：
#   鸭子关机，拔 TF 卡，插到 Ubuntu 读卡器
#   lsblk
#   sudo bash make-tf-image.sh /dev/sdb
#
# 刷回一张不小于源卡的卡：
#   sudo xz -dc ~/Microduck-TF-*.img.xz | sudo dd of=/dev/sdX bs=4M status=progress conv=fsync

set -euo pipefail

die() { printf '错误: %s\n' "$*" >&2; exit 1; }
say() { printf '==> %s\n' "$*"; }
warn() { printf '注意: %s\n' "$*" >&2; }

if [ "$(id -u)" -ne 0 ]; then
  die "请用 root：sudo bash $0 /dev/sdX"
fi

DEV="${1:-}"
if [ -z "$DEV" ] || [ "$DEV" = "-h" ] || [ "$DEV" = "--help" ]; then
  cat <<'EOF'
用法: sudo bash make-tf-image.sh <整张 TF 卡>

示例:
  lsblk
  sudo bash make-tf-image.sh /dev/sdb

整盘拷贝后 xz。不缩小分区。
会删除已保存的 Wi-Fi，以及正在使用的舵机标定。
EOF
  exit 0
fi

case "$DEV" in
  /dev/sd[a-z]|/dev/mmcblk[0-9]|/dev/nvme[0-9]n[0-9]) ;;
  *) die "请给整盘设备，例如 /dev/sdb。不要带分区号。" ;;
esac
[ -b "$DEV" ] || die "不是块设备: $DEV"

root_src=$(findmnt -no SOURCE / 2>/dev/null || true)
if [ -n "$root_src" ]; then
  root_disk=$(lsblk -no PKNAME "$root_src" 2>/dev/null || true)
  if [ "/dev/$root_disk" = "$DEV" ] || [ "$root_src" = "$DEV" ]; then
    die "拒绝操作系统盘 $DEV"
  fi
fi

command -v xz >/dev/null 2>&1 || die "需要 xz"

SIZE_B=$(blockdev --getsize64 "$DEV")
NAME=$(lsblk -dno NAME,SIZE,MODEL,TRAN "$DEV" 2>/dev/null || true)
echo
echo "即将整盘镜像："
echo "  $NAME"
echo "  路径 $DEV ，约 $((SIZE_B / 1024 / 1024 / 1024)) GiB"
lsblk "$DEV"
echo
echo "只改这两处，源卡和镜像一样："
echo "  - 已保存的 Wi-Fi"
echo "  - 正在使用的舵机标定（已有的 .bac 不删）"
echo "不缩小分区，不改开机扩容。"
echo "没有已保存的家庭 Wi-Fi 时，开机由 wifi-provision-button 自动开热点"
echo "Microduck / 12345678 ，页面 http://10.42.0.1:8088"
echo
read -r -p "确认设备无误后输入 YES: " ans
[ "$ans" = "YES" ] || die "已取消"

STAMP=$(date +%Y%m%d-%H%M)
OUT="${OUT:-$HOME/Microduck-TF-${STAMP}.img.xz}"
case "$OUT" in
  *.xz) ;;
  *) OUT="${OUT}.img.xz" ;;
esac
mkdir -p "$(dirname "$OUT")"

WORK=$(mktemp -d /tmp/microduck-tf-image-XXXXXX)
ROOT_MNT=""
LOOP_DEV=""
cleanup() {
  set +e
  sync
  if [ -n "$ROOT_MNT" ]; then
    umount "$ROOT_MNT" 2>/dev/null || umount -l "$ROOT_MNT" 2>/dev/null || true
  fi
  if [ -n "$LOOP_DEV" ]; then
    losetup -d "$LOOP_DEV" 2>/dev/null || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

say "卸载 $DEV"
while read -r mp; do
  [ -n "$mp" ] || continue
  umount -R "$mp" || umount -l "$mp" || die "卸不掉 $mp"
done < <(lsblk -lnpo MOUNTPOINT "$DEV" | awk 'NF')
if command -v partprobe >/dev/null 2>&1; then
  partprobe "$DEV" 2>/dev/null || true
fi
command -v udevadm >/dev/null 2>&1 && udevadm settle || true
sleep 1
if ! dd if="$DEV" of=/dev/null bs=512 count=1 status=none 2>/dev/null; then
  die "$DEV 读不到卡。重新插好后用 lsblk 确认。"
fi

ROOT_PART=""
PART_NODE=""
while read -r part; do
  [ -b "$part" ] || continue
  mnt="$WORK/$(basename "$part")"
  mkdir -p "$mnt"
  node="$part"
  loop=""
  if ! mount -o rw "$node" "$mnt" 2>/dev/null; then
    start=$(cat "/sys/class/block/$(basename "$part")/start" 2>/dev/null || true)
    len=$(cat "/sys/class/block/$(basename "$part")/size" 2>/dev/null || true)
    if [ -z "$start" ] || [ -z "$len" ]; then
      continue
    fi
    loop=$(losetup -f --show -o $((start * 512)) --sizelimit $((len * 512)) "$DEV" 2>/dev/null || true)
    if [ -z "$loop" ] || ! mount -o rw "$loop" "$mnt" 2>/dev/null; then
      [ -n "$loop" ] && losetup -d "$loop" 2>/dev/null || true
      continue
    fi
    node=$loop
  fi
  if [ -d "$mnt/etc" ] && { [ -f "$mnt/etc/orangepi-release" ] || [ -f "$mnt/etc/robot/robotd.toml" ] || [ -d "$mnt/opt/robot" ]; }; then
    ROOT_MNT=$mnt
    ROOT_PART=$node
    PART_NODE=$part
    LOOP_DEV=$loop
    break
  fi
  umount "$mnt" 2>/dev/null || true
  [ -n "$loop" ] && losetup -d "$loop" 2>/dev/null || true
done < <(lsblk -lnpo NAME,TYPE "$DEV" | awk '$2=="part"{print $1}')

if [ -z "$ROOT_MNT" ]; then
  lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL "$DEV" >&2 || true
  die "没有在 $DEV 上挂上根分区。"
fi
say "根分区 $PART_NODE"

say "清除已保存的 Wi-Fi"
rm -f "$ROOT_MNT"/etc/NetworkManager/system-connections/* 2>/dev/null || true
mkdir -p "$ROOT_MNT/etc/NetworkManager/system-connections"
chmod 700 "$ROOT_MNT/etc/NetworkManager/system-connections" 2>/dev/null || true
rm -f "$ROOT_MNT"/etc/wpa_supplicant/wpa_supplicant.conf 2>/dev/null || true
find "$ROOT_MNT/etc/wpa_supplicant" -maxdepth 1 -type f -name '*.conf' -delete 2>/dev/null || true
if [ -d "$ROOT_MNT/etc/netplan" ]; then
  find "$ROOT_MNT/etc/netplan" -maxdepth 1 -type f -name '*.yaml' ! -name '*example*' -delete 2>/dev/null || true
fi
rm -f "$ROOT_MNT"/var/lib/NetworkManager/* 2>/dev/null || true
mkdir -p "$ROOT_MNT/var/lib/NetworkManager"
rm -f "$ROOT_MNT"/var/lib/dhcp/*.leases "$ROOT_MNT"/var/lib/dhcpcd5/*.lease 2>/dev/null || true
rm -f "$ROOT_MNT/root/microduck-hotspot.log"

say "删除正在使用的标定"
removed=0
while IFS= read -r -d '' path; do
  rm -f "$path"
  removed=$((removed + 1))
  say "已删 ${path#"$ROOT_MNT"}"
done < <(find "$ROOT_MNT/etc/robot" -type f \
  \( -name '*calibration*' -o -name 'hd1910-midpoint-invalidated.json' \) \
  ! -name '*.bac' -print0 2>/dev/null || true)
if [ "$removed" -eq 0 ]; then
  warn "没有找到正在使用的标定文件"
fi

sync
umount "$ROOT_MNT"
ROOT_MNT=""
if [ -n "$LOOP_DEV" ]; then
  losetup -d "$LOOP_DEV" 2>/dev/null || true
  LOOP_DEV=""
fi

say "整盘读出并压缩 $((SIZE_B / 1024 / 1024)) MiB → $OUT"
dd if="$DEV" bs=4M status=progress iflag=fullblock | xz -T1 "-${XZ_LEVEL:-6}" -c > "$OUT"
sync
got=$(xz -l --robot "$OUT" | awk -F '\t' 'NR==2 {print $5}')
if [ "$got" != "$SIZE_B" ]; then
  die "只读出 ${got:-0} 字节，整张卡是 $SIZE_B 字节。镜像不完整，不要拿去刷卡。"
fi
say "校验压缩包"
xz -t "$OUT"
say "完成: $OUT"
ls -lh "$OUT"
cat <<EOF

刷到不小于源卡的新卡（先 lsblk，把 /dev/sdX 换成那张卡）：
  sudo xz -dc "$OUT" | sudo dd of=/dev/sdX bs=4M status=progress conv=fsync

源卡上的 Wi-Fi 和正在使用的标定已经去掉。
没有已保存的家庭 Wi-Fi 时，开机会进入配网热点
（Microduck / 12345678，http://10.42.0.1:8088）。

EOF
