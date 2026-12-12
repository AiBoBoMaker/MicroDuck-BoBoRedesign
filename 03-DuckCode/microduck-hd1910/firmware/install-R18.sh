#!/bin/sh
# R18 board installer. Run from the unpacked package:
#   sudo sh install-R18.sh
#
# Delegates to scripts/install-local.sh, which:
#   - installs binaries under /opt/robot/daemon/current/bin
#   - links robotctl into /usr/local/bin
#   - installs systemd sysusers (padd/btd/mediad/tofd/robot)
#   - installs GameSir→Xbox bridge (gamesir-xboxd) + uinput
#   - strips leftover R17 startup_gate drop-ins on padd / gamesir-xboxd
#     (timeout 60 + RestartPreventExitStatus=78 left padd failed at boot)
#   - on Radxa/OPi writes /var/lib/robot/weird-ble so pad pair pauses btd
#   - waits for hci0 and runs bluetoothctl power on. A missing controller is
#     cleared by a full reboot, never by systemctl restart bluetooth
#   - installs the GStreamer runtime mediad needs (libgstwebrtc, port 8443)
#   - on Orange Pi Zero 3W loads vin_v4l2 + imx219, then installs
#     deploy/opi3w-camera (GStreamer 1.26, ISP-aware v4l2src, NV12 mediad)
#   - writes /etc/robot/robotd.toml (port / IMU)
#   - Radxa ZERO 3W: uart2-m0 + aic3104 I2C overlays
#   - Orange Pi Zero 2W: free UART0 for Feetech (no serial console),
#     apb2-300m for exact-enough 1 Mbps, aic3104-h616 audio overlay + mixer
#   - Orange Pi Zero 3W (A733): free UART0, CCU apb-uart 160 MHz via sunxi_dump,
#     uart0-160m overlay (do not use apb2-300m)
#   - ONNX Runtime 1.28.0 (libonnxruntime) so policies can load
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
exec sh "$here/scripts/install-local.sh" "$@"
