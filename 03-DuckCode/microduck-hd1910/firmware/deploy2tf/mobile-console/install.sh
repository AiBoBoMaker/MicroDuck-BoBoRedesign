#!/bin/sh
# 手机中控安装。不要把本目录 scp 到 /opt：登录用户写不了那里。
# 电脑 PowerShell：
#   scp -r "...\deploy2tf\mobile-console" orangepi@鸭子IP:/tmp/
# 鸭子上：
#   cd /tmp/mobile-console && sudo sh install.sh
# 脚本会把文件拷到 /opt/microduck/console，并启动 microduck-mobile。
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
DEST=/opt/microduck/console
UNIT=/etc/systemd/system/microduck-mobile.service

if [ "$(id -u)" -ne 0 ]; then
	echo "请用 root：sudo sh $0"
	exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
	echo "鸭子上没有 python3"
	exit 1
fi
if ! command -v systemctl >/dev/null 2>&1; then
	echo "鸭子上没有 systemctl"
	exit 1
fi
for name in mobile_web.py mobile_robot.py remote_input.py management-profile.json \
	static/mobile/index.html static/mobile/app.js static/camera.js microduck-mobile.service; do
	if [ ! -f "$HERE/$name" ]; then
		echo "缺少 $HERE/$name"
		exit 1
	fi
done

mkdir -p "$DEST/static/mobile"
cp -a "$HERE/." "$DEST/"
rm -f "$DEST/install.sh"
tr -d '\r' < "$HERE/microduck-mobile.service" > "$UNIT"
chmod 644 "$UNIT"
systemctl daemon-reload
systemctl enable microduck-mobile.service
systemctl restart microduck-mobile.service
if ! systemctl is-active --quiet microduck-mobile.service; then
	systemctl status microduck-mobile.service --no-pager || true
	exit 1
fi
echo "手机中控已装到 $DEST ，服务已启动。"
echo "手机和鸭子同一网络时打开 http://<下面的地址>:8091/"
hostname -I 2>/dev/null || true
