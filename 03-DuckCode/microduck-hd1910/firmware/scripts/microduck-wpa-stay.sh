#!/bin/bash
# Keep the saved home Wi-Fi up in its own systemd unit.
# wifi-provision-button.service uses KillMode=control-group, so a
# wpa_supplicant it starts itself dies when the provision page exits.
set -u
WLAN="${WIFI_PROVISION_WLAN:-wlan0}"
CONF=/etc/microduck-wpa.conf
if [ ! -f "$CONF" ]; then
  echo "missing $CONF" >&2
  exit 1
fi
nmcli device set "$WLAN" managed no || true
ip link set "$WLAN" up || true
wpa_supplicant -i "$WLAN" -c "$CONF" -P /run/microduck-wpa.pid &
wpa_pid=$!
for _ in $(seq 1 80); do
  if wpa_cli -i "$WLAN" status 2>/dev/null | grep -q "wpa_state=COMPLETED"; then
    break
  fi
  if ! kill -0 "$wpa_pid" 2>/dev/null; then
    wait "$wpa_pid"
    exit 1
  fi
  sleep 0.5
done
if command -v dhclient >/dev/null 2>&1; then
  dhclient -1 -v "$WLAN" || true
elif command -v dhcpcd >/dev/null 2>&1; then
  dhcpcd -4 -w "$WLAN" || true
fi
wait "$wpa_pid"
