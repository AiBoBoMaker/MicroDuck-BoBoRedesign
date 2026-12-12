#!/usr/bin/env bash
# Build Zero 3W boot0 + boot_package with the HAT UART0 autoboot patch.
# Run in WSL/Linux as root. Does not flash the duck.
set -euo pipefail

HERE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
UP="$HERE/_upstream-uboot"
SRC="$UP/u-boot-orangepi"
TREE="$UP/orangepi-build"
OUT="$HERE/deploy2tf/uboot-zero3w-hat"
PATCH="$HERE/patches/u-boot-orangepi-v2018.05-sun60iw2-hat-uart0.patch"
# NTFS/drvfs 上编 U-Boot 容易坏权限；拷到 WSL ext4。
WORK="${MICRODUCK_UBOOT_WORK:-/root/microduck-orangepi-build}"

if [ "$(id -u)" -ne 0 ]; then
	echo "需要 root：sudo $0"
	exit 1
fi
if [ ! -f "$PATCH" ]; then
	echo "缺少 $PATCH"
	exit 1
fi
if [ -f "$SRC/common/autoboot.c" ] && ! grep -q 'MicroDuck HAT' "$SRC/common/autoboot.c"; then
	echo "autoboot.c 未含 HAT 补丁，正在应用 $PATCH"
	patch -d "$SRC" -p1 < "$PATCH"
fi
if [ ! -d "$TREE/.git" ]; then
	echo "clone orangepi-build …"
	git clone --depth 1 https://github.com/orangepi-xunlong/orangepi-build.git "$TREE"
fi

# 不要从 /mnt/k 整树 rsync：drvfs→ext4 会把 WSL 盘打成只读。在 Linux 盘上 clone。
if [ ! -x "$WORK/build.sh" ]; then
	echo "在 $WORK clone orangepi-build …"
	git clone --depth 1 https://github.com/orangepi-xunlong/orangepi-build.git "$WORK"
fi
touch "$WORK/.ignore_changes"
# 原厂脚本拒绝 WSL；编 Zero 3W 的 u-boot 包在 WSL2 上可以跑。
sed -i 's/exit_with_error "Windows subsystem for Linux is not a supported build environment"/display_alert "WSL2 allowed for MicroDuck u-boot" "" "wrn"/' \
	"$WORK/scripts/general.sh"
mkdir -p "$WORK/userpatches/u-boot/u-boot-sunxi"
cp -f "$PATCH" "$WORK/userpatches/u-boot/u-boot-sunxi/0001-microduck-hat-uart0-autoboot.patch"

cd "$WORK"
# Windows PATH 里的 Program Files (x86) 会把 orangepi-build 的 eval 弄崩。
export PATH="/usr/lib/ccache:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# 本机代理端口没开时不要走 127.0.0.1:7897
if [ -n "${http_proxy:-}${https_proxy:-}" ]; then
	proxy_host=$(printf '%s' "${https_proxy:-${http_proxy}}" | sed -E 's#https?://##' | cut -d/ -f1)
	proxy_port=${proxy_host##*:}
	proxy_addr=${proxy_host%:*}
	if ! timeout 1 bash -c "echo >/dev/tcp/${proxy_addr:-127.0.0.1}/${proxy_port:-7897}" 2>/dev/null; then
		echo "代理 ${proxy_host} 不可用，改直连"
		unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
	fi
fi
export DEBIAN_FRONTEND=noninteractive
export KERNEL_CONFIGURE=no
export MERGE_UBOOT=yes
export DOWNLOAD_MIRROR=china
# 系统 gcc-11 会把 2018 U-Boot 的 -Werror 打爆。只拉 Linaro 7.4.1，不要十几套工具链。
python3 - <<'PY'
from pathlib import Path
p = Path("scripts/general.sh")
t = p.read_text()
needle = '"ky-toolchain-linux-glibc-x86_64-v1.0.1.tar.xz"'
idx = t.find(needle)
if idx < 0:
    print("toolchains already trimmed")
else:
    start = t.rfind("local toolchains=(", 0, idx)
    end = t.find(")", t.find("gcc-arm-11.2-2022.02-x86_64-aarch64-none-linux-gnu.tar.xz"))
    if start < 0 or end < 0:
        raise SystemExit("toolchains array not found")
    t = t[:start] + 'local toolchains=(\n\t\t\t\t"gcc-linaro-7.4.1-2019.02-x86_64_arm-linux-gnueabi.tar.xz"\n\t\t\t' + t[end:]
    p.write_text(t)
    print("toolchains trimmed to linaro 7.4.1")
PY
# 官方 Zero 3W：BOARD=orangepizero3w BOOTCONFIG=sun60iw2p1_t736_defconfig
./build.sh BOARD=orangepizero3w BRANCH=current BUILD_OPT=u-boot KERNEL_CONFIGURE=no MERGE_UBOOT=yes DOWNLOAD_MIRROR=china

mkdir -p "$OUT"
# 只从本次编译目录取包；pack-uboot 树里有别的 SoC 的 17 字节 stub。
UBOOT_OUT=$(find "$WORK" -type d -path '*/u-boot/v2018.05-sun60iw2' | head -1)
if [ -z "${UBOOT_OUT:-}" ] || [ ! -f "$UBOOT_OUT/boot_package.fex" ]; then
	echo "没有编译目录里的 boot_package.fex"
	exit 1
fi
cp -f "$UBOOT_OUT/boot0_sdcard.fex" "$UBOOT_OUT/boot_package.fex" "$OUT/"
if [ -f "$WORK/output/debs/u-boot/u-boot-orangepizero3w-merged.bin" ]; then
	dd if=/dev/zero of="$OUT/u-boot-orangepizero3w-merged.bin" bs=1M count=20 status=none
	dd if="$OUT/boot0_sdcard.fex" of="$OUT/u-boot-orangepizero3w-merged.bin" bs=8k seek=1 conv=notrunc,fsync
	dd if="$OUT/boot_package.fex" of="$OUT/u-boot-orangepizero3w-merged.bin" bs=8k seek=2050 conv=notrunc,fsync
fi
echo "产物 boot0_sdcard.fex ($(stat -c%s "$OUT/boot0_sdcard.fex") bytes)"
echo "产物 boot_package.fex ($(stat -c%s "$OUT/boot_package.fex") bytes)"
found=1

ls -lh "$OUT" || true
if [ "$found" -eq 0 ] && [ ! -f "$OUT/boot_package.fex" ]; then
	echo "没有 boot_package.fex。看 $WORK/output/debug/"
	exit 1
fi
echo "刷写：把 $OUT 拷到鸭子后执行  sudo sh flash-on-duck.sh"
