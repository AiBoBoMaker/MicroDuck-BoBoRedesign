#!/bin/sh
# gamesir-xboxd needs /dev/uinput before it can create the virtual Xbox pad.
# This kernel does not ship uinput, so load the module installed under
# /lib/modules/$(uname -r)/kernel/drivers/input/misc/uinput.ko.
if [ -e /dev/uinput ]; then
	exit 0
fi
modprobe uinput 2>/dev/null && exit 0
ko=/lib/modules/$(uname -r)/kernel/drivers/input/misc/uinput.ko
if [ -s "$ko" ]; then
	insmod "$ko" 2>/dev/null || true
fi
[ -e /dev/uinput ]
