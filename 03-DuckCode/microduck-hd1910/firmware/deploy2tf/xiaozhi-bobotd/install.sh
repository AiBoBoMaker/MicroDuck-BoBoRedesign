#!/bin/sh
# Install py-xiaozhi bobotd next to robotd. Run on the duck as root.
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
DEST=/opt/xiaozhi-bobotd

if [ "$(id -u)" -ne 0 ]; then
  echo "请用 root 运行：sudo sh install.sh" >&2
  exit 1
fi

if [ ! -d "$HERE/py-xiaozhi/src" ]; then
  echo "缺少 $HERE/py-xiaozhi （先按 README 拷贝 py-xiaozhi-main）" >&2
  exit 1
fi

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' \
  || { echo "需要 Python 3.9–3.12"; exit 1; }

mkdir -p "$DEST"
cp -a "$HERE/bobotd.py" "$DEST/bobotd.py"
chmod +x "$DEST/bobotd.py"
rm -rf "$DEST/py-xiaozhi"
cp -a "$HERE/py-xiaozhi" "$DEST/py-xiaozhi"

if [ ! -x "$DEST/venv/bin/python" ]; then
  python3 -m venv "$DEST/venv"
fi
"$DEST/venv/bin/pip" install -U pip wheel
"$DEST/venv/bin/pip" install -r "$HERE/requirements-duck.txt"

if [ ! -f /etc/xiaozhi-bobotd.env ]; then
  cp "$HERE/xiaozhi-bobotd.env.example" /etc/xiaozhi-bobotd.env
  echo "已写入 /etc/xiaozhi-bobotd.env ，请填 OTA 地址和 token"
fi

install -m 644 "$HERE/xiaozhi-bobotd.service" /etc/systemd/system/xiaozhi-bobotd.service
systemctl daemon-reload
systemctl enable --now xiaozhi-bobotd.service

echo "已启动 xiaozhi-bobotd。R3 / 菜单键仍由 robotd 转发。"
echo "检查：systemctl status xiaozhi-bobotd --no-pager"
echo "       ls -l /run/xiaozhi-bobotd/"
