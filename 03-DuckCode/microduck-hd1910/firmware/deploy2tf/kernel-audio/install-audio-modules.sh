#!/bin/sh
# Install the A733 AIC3104 codec modules built for 5.15.147-sun60iw2.
# They override the in-tree modules via /lib/modules/<kver>/updates.
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
EXPECT=5.15.147-sun60iw2
kver=$(uname -r)

if [ "$(id -u)" -ne 0 ]; then
	echo "请用 root：sudo sh $0"
	exit 1
fi
if [ "$kver" != "$EXPECT" ]; then
	echo "当前内核是 $kver，这两个模块只给 $EXPECT。不安装。"
	exit 1
fi
for name in snd-soc-tlv320aic3x.ko snd-soc-tlv320aic3x-i2c.ko; do
	if [ ! -f "$HERE/$name" ]; then
		echo "缺少 $HERE/$name"
		exit 1
	fi
done

dest="/lib/modules/$kver/updates"
mkdir -p "$dest"
install -m 644 "$HERE/snd-soc-tlv320aic3x.ko" "$dest/snd-soc-tlv320aic3x.ko"
install -m 644 "$HERE/snd-soc-tlv320aic3x-i2c.ko" "$dest/snd-soc-tlv320aic3x-i2c.ko"
depmod -a "$kver"
echo "音频模块已装到 $dest。重启后覆盖原来的 aic3104 驱动。"
