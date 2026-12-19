#!/bin/sh
# Attach the AIC8800 UART only after the kernel has powered the BT core.
#
# Orange Pi's hardware optimization script calls hciattach as soon as
# /proc/bluetooth/sleep/btwrite exists. On Zero 3W that node appears before
# aicbt_set_power, so the HCI Reset is sent to a controller that is not
# listening yet. The command times out and bluetoothctl stays at
# "No default controller available" for the rest of the boot.
set -u

REAL=/usr/bin/hciattach_opi.real
if [ ! -x "$REAL" ]; then
    REAL=/usr/bin/hciattach_opi
fi

rfkill unblock bluetooth >/dev/null 2>&1 || true

i=0
while [ "$i" -lt 45 ]; do
    if dmesg | grep -q "subsys: AIC_BLUETOOTH, state to: 1"; then
        break
    fi
    i=$((i + 1))
    sleep 1
done
# Let the UART firmware finish the power-on that produced the line above.
sleep 2

if [ -w /proc/bluetooth/sleep/btwrite ]; then
    echo 1 > /proc/bluetooth/sleep/btwrite || true
fi

# Official images bring hci0 up on the stock 24 MHz UART, where 1.5 Mbps is
# exact. This board's servos share that clock and need 96 MHz; baud_base must
# be 6 MHz or hciattach's 1500000 lands off-rate and bluetoothctl has no controller.
if [ -w /sys/class/sunxi_dump/write ]; then
    echo "0x02002538 0x04000004" > /sys/class/sunxi_dump/write || true
fi
if command -v setserial >/dev/null 2>&1 && [ -c /dev/ttyS1 ]; then
    setserial /dev/ttyS1 baud_base 6000000 || true
fi

exec "$REAL" -n -s 1500000 /dev/ttyS1 aic
