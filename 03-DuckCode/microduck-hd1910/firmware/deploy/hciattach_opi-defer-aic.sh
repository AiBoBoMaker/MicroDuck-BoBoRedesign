#!/bin/sh
# Orange Pi calls this from orangepi-hardware-optimization while the AIC8800
# BT core is still off. Opening the UART then makes the later attach fail.
# aic-bluetooth.service performs the real attach after power-on.
for arg in "$@"; do
    if [ "$arg" = aic ]; then
        exit 0
    fi
done
exec /usr/bin/hciattach_opi.real "$@"
