#!/bin/sh
# Orange Pi Zero 3W (A733): apb-uart 160 MHz + baud_base 10 MHz so UART0 is 1 Mbps.
#
# 不要 unbind/bind uart-ng（本内核 I/O error，还会弄丢 /dev/ttyS0）。
# 此脚本必须成功退出：失败会让 robotd 每次重启都再拉起它。
set +e

ADDR=0x02002538
VAL=0x04000002
DUMP=/sys/class/sunxi_dump

i=0
while [ ! -w "$DUMP/write" ] && [ "$i" -lt 50 ]; do
    i=$((i + 1))
    sleep 0.1
done

if [ -w "$DUMP/write" ]; then
    echo "$ADDR" > "$DUMP/dump"
    echo "ccu $ADDR before $(cat "$DUMP/dump" 2>/dev/null)"
    echo "$ADDR $VAL" > "$DUMP/write"
    cat "$DUMP/write" >/dev/null 2>&1
    echo "$ADDR" > "$DUMP/dump"
    echo "ccu $ADDR after  $(cat "$DUMP/dump" 2>/dev/null)"
else
    echo "orangepi-a733-apb-uart-160m: no $DUMP/write (continue, setserial still)" >&2
fi

if command -v setserial >/dev/null 2>&1 && [ -c /dev/ttyS0 ]; then
    setserial /dev/ttyS0 baud_base 10000000
    setserial -ag /dev/ttyS0 | grep Baud_base
else
    echo "orangepi-a733-apb-uart-160m: setserial or /dev/ttyS0 missing" >&2
fi

exit 0
