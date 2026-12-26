#!/usr/bin/env python3
"""Boot-time Wi-Fi provision button.

Header pin 7 on the Radxa ZERO 3W is reserved for this. That pin is GPIO3_C4
(Linux gpio 116, line 20 on the gpiochip labelled gpio3). Wire a momentary
button between pin 7 and pin 9 (GND). Pins 3 and 5 are the codec I2C bus, and
pins 8 and 10 are UART2, which this board uses as the servo port — neither
pair can be the button.

The line is active-low. Each sample asks the kernel for a pull-up, so an
unconnected pin reads released and does not open the hotspot. A reader that
cannot request that pull-up refuses to decide, because a floating pin would
otherwise look like a press and take the robot off its network.

The window is the first 5 seconds of uptime. A press in that window — or a
button still held when this process starts late — opens the same hotspot the
first-boot page uses (Microduck / 12345678, http://10.42.0.1:8088) and
speaks a prompt. The hotspot profile is marked not to reconnect on later boots.

If no saved home Wi-Fi profile exists (factory image / after a clone wipe),
the same hotspot opens automatically. Set WIFI_PROVISION_AUTO=0 to disable.
``--force`` skips the button window and enters provision immediately.
"""

from __future__ import annotations

import glob
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

HEADER_PIN = 7
GPIO_BANK_LABEL = "gpio3"
GPIO_LINE = 20
WINDOW_S = 5.0
# Two lows, 20 ms apart: a tap counts, one floating sample does not.
DEBOUNCE = 2
SAMPLE_S = 0.02
POLL_CAP = 400

SSID = "Microduck"
AP_PSK = "12345678"
HOTSPOT_CON = "microduck-provision"
PORT = 8088
PROVISION_S = 600
# wlan0 on the ZERO 3W. Another board sets WIFI_PROVISION_WLAN in
# /etc/wifi-provision.env (see install-wifi-provision.sh).
WLAN = os.environ.get("WIFI_PROVISION_WLAN", "wlan0")
PHRASE = "进入配网模式。请连接热点，密码一二三四五六七八。然后打开十点四十二点零点一，端口八零八八。"

_stop = False


def next_action(uptime_s, pressed, streak, samples, window_s=WINDOW_S, need=DEBOUNCE):
    """Decide what one sample means.

    Returns ``(action, streak, samples)`` where action is ``poll``, ``enter``
    or ``stop``. Inside the boot window a released button keeps the watch
    open. After the window only a button that is still down can finish the
    debounce; a released one means the chance has passed.
    """
    samples += 1
    streak = streak + 1 if pressed else 0
    if streak >= need:
        return "enter", streak, samples
    if uptime_s <= window_s:
        return "poll", streak, samples
    if pressed:
        return "poll", streak, samples
    return "stop", streak, samples


def parse_gpioget(text):
    """Line level from ``gpioget`` stdout. 0 is electrical low."""
    raw = text.strip().lower()
    if not raw:
        raise ValueError("empty gpioget output")
    # "inactive" contains "active"; the longer word has to win.
    if "inactive" in raw:
        return 0
    if "active" in raw:
        return 1
    for token in raw.replace("=", " ").replace(":", " ").split():
        if token in ("0", "1"):
            return int(token)
    raise ValueError("unrecognised gpioget output: %r" % text.strip())


def chip_from_detect(text):
    """gpiochip name whose label is ``gpio3``, from ``gpiodetect`` output."""
    for line in text.splitlines():
        if "[%s]" % GPIO_BANK_LABEL in line:
            name = line.split()[0]
            if name.startswith("gpiochip"):
                return name
    return None


def uptime_s():
    with open("/proc/uptime", "r", encoding="ascii") as handle:
        return float(handle.read().split()[0])


def log(message):
    print("wifi-provision: %s" % message, file=sys.stderr, flush=True)


def _run(args, timeout, check=False):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
    )


def find_chip():
    override = os.environ.get("WIFI_PROVISION_GPIO_CHIP")
    if override:
        return override
    if shutil.which("gpiodetect") is None:
        return None
    found = _run(["gpiodetect"], 5)
    return chip_from_detect(found.stdout)


def gpioget_args(chip, line):
    """Argument lists to try, bias first. A no-bias read is not offered."""
    line_s = str(line)
    return [
        ["gpioget", "--bias=pull-up", chip, line_s],
        ["gpioget", "-c", chip, "-B", "pull-up", line_s],
        ["gpioget", "-B", "pull-up", chip, line_s],
    ]


class GpioReader:
    """One working ``gpioget`` invocation, chosen on the first successful read."""

    def __init__(self, chip, line):
        self.chip = chip
        self.line = line
        self.command = None

    def level(self):
        commands = [self.command] if self.command else gpioget_args(self.chip, self.line)
        last = "gpioget failed"
        for command in commands:
            if command is None or shutil.which(command[0]) is None:
                last = "gpioget is not installed"
                continue
            try:
                found = _run(command, 2)
            except (OSError, subprocess.TimeoutExpired) as exc:
                last = str(exc)
                continue
            if found.returncode != 0:
                last = (found.stderr or found.stdout or "gpioget failed").strip()
                continue
            try:
                level = parse_gpioget(found.stdout)
            except ValueError as exc:
                last = str(exc)
                continue
            self.command = command
            return level
        raise RuntimeError(last)


def watch_button(reader, uptime=uptime_s, sleep=time.sleep):
    """True when the button was pressed inside the boot window."""
    streak = 0
    samples = 0
    while samples < POLL_CAP:
        try:
            now = uptime()
        except (OSError, ValueError) as exc:
            log("no uptime (%s); not entering provision mode" % exc)
            return False
        try:
            level = reader.level()
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            # The gpiochip can show up a moment after userspace. Keep trying
            # until the boot window has passed, then give up rather than
            # treating a missing pin as a press.
            if now > WINDOW_S:
                log("button unreadable (%s); not entering provision mode" % exc)
                return False
            sleep(SAMPLE_S)
            continue
        action, streak, samples = next_action(now, level == 0, streak, samples)
        if action == "enter":
            return True
        if action == "stop":
            return False
        sleep(SAMPLE_S)
    log("button watch exceeded its sample cap")
    return False


def wait_wlan(timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not _stop:
        if shutil.which("nmcli") is None:
            time.sleep(1)
            continue
        found = _run(["nmcli", "-t", "-f", "DEVICE", "device", "status"], 10)
        if any(line.strip() == WLAN for line in found.stdout.splitlines()):
            return True
        time.sleep(1)
    return False


def auto_provision_enabled():
    raw = os.environ.get("WIFI_PROVISION_AUTO", "1").strip().lower()
    return raw not in ("0", "no", "false", "off")


def wifi_mode(name):
    mode = _run(["nmcli", "-g", "802-11-wireless.mode", "connection", "show", name], 15)
    if mode.returncode != 0:
        return ""
    return mode.stdout.strip().lower()


def has_home_wifi(nmcli_out):
    """True when NetworkManager already has a non-AP Wi-Fi profile.

    ``nmcli_out`` is from ``nmcli -t -f NAME,TYPE[,mode] connection show``.
    Some NetworkManager builds reject ``802-11-wireless.mode`` in ``-f``, so
    the mode may be absent and is then read per connection. AP profiles do
    not count as home Wi-Fi.
    """
    for line in nmcli_out.splitlines():
        parts = line.split(":")
        if len(parts) < 2:
            continue
        name = parts[0].replace(r"\:", ":")
        typ = parts[1]
        if typ != "802-11-wireless":
            continue
        mode = parts[2].lower() if len(parts) > 2 else wifi_mode(name)
        if "ap" in mode:
            continue
        return True
    return False


def no_home_wifi(timeout=60):
    """Wait for nmcli, then True if there is no saved home Wi-Fi."""
    if not auto_provision_enabled():
        return False
    deadline = time.monotonic() + timeout
    logged_wait = False
    while time.monotonic() < deadline and not _stop:
        if shutil.which("nmcli") is None:
            if not logged_wait:
                log("waiting for nmcli / NetworkManager")
                logged_wait = True
            time.sleep(1)
            continue
        listed = _run(
            [
                "nmcli",
                "-t",
                "-f",
                "NAME,TYPE",
                "connection",
                "show",
            ],
            15,
        )
        if listed.returncode != 0:
            if not logged_wait:
                detail = (listed.stderr or listed.stdout or "nmcli failed").strip()
                log("nmcli connection show failed: %s" % detail)
                logged_wait = True
            time.sleep(1)
            continue
        return not has_home_wifi(listed.stdout)
    log("NetworkManager did not answer in time; opening hotspot anyway")
    return True


def wlan_has_ipv4():
    shown = _run(["ip", "-4", "-br", "addr", "show", "dev", WLAN], 10)
    # e.g. "wlan0 UP 192.168.1.5/24"
    return bool(re.search(r"\b\d+\.\d+\.\d+\.\d+/\d+", shown.stdout or ""))


def wait_home_online(timeout=45):
    """True if wlan0 gets an IPv4 lease (saved profile actually works)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not _stop:
        if wlan_has_ipv4():
            return True
        time.sleep(1)
    return False


def purge_failed_home_profiles():
    """Remove leftover station profiles from a failed join that block the hotspot."""
    listed = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], 15)
    if listed.returncode != 0:
        # Fall back to deleting known keyfiles written by this script.
        folder = "/etc/NetworkManager/system-connections"
        try:
            for name in os.listdir(folder):
                if name.startswith("microduck-home-") and name.endswith(".nmconnection"):
                    try:
                        os.remove(os.path.join(folder, name))
                        log("removed leftover profile file %s" % name)
                    except OSError:
                        pass
        except OSError:
            pass
        return
    for line in listed.stdout.splitlines():
        parts = line.split(":")
        if len(parts) < 2:
            continue
        name, typ = parts[0], parts[1]
        if typ != "802-11-wireless":
            continue
        if not name.startswith("microduck-home-"):
            continue
        _run(["nmcli", "connection", "delete", name], 15)
        log("removed leftover home profile %s" % name)


def _signal_from_dbm(dbm):
    try:
        value = float(dbm)
    except ValueError:
        return dbm or "—"
    pct = max(0, min(100, int(2 * (value + 100))))
    return "%s%% (%s dBm)" % (pct, int(value))


def parse_iw_scan(text):
    rows = []
    seen = set()
    ssid = None
    signal = ""
    security = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("BSS ") and ssid is not None:
            if ssid and ssid not in seen and ssid != SSID:
                seen.add(ssid)
                rows.append((ssid, signal or "—", security))
            ssid, signal, security = None, "", ""
        if line.startswith("SSID:"):
            ssid = line.split(":", 1)[1].strip()
        elif line.startswith("signal:"):
            part = line.split(":", 1)[1].strip().split()[0]
            signal = _signal_from_dbm(part)
        elif line.startswith("RSN:") or line.startswith("WPA:"):
            security = "WPA"
        elif line.startswith("capability:") and "Privacy" in line and not security:
            security = "secured"
    if ssid and ssid not in seen and ssid != SSID:
        rows.append((ssid, signal or "—", security))
    rows.sort(key=lambda item: item[1], reverse=True)
    return rows


def scan_networks_nmcli():
    _run(["nmcli", "radio", "wifi", "on"], 10)
    _run(["nmcli", "device", "wifi", "rescan", "ifname", WLAN], 20)
    time.sleep(3)
    found = _run(
        ["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", WLAN],
        15,
    )
    if found.returncode != 0:
        detail = (found.stderr or found.stdout or "nmcli list failed").strip()
        log("nmcli wifi list failed: %s" % detail)
        return []
    rows = []
    seen = set()
    for line in found.stdout.splitlines():
        parts = line.split(":")
        if len(parts) < 2:
            continue
        ssid = parts[0].replace(r"\:", ":").strip()
        if not ssid or ssid in seen or ssid == SSID:
            continue
        seen.add(ssid)
        signal = parts[1]
        security = parts[2] if len(parts) > 2 else ""
        rows.append((ssid, signal, security))
    return rows


def scan_networks():
    """Scan before SoftAP. Prefer iw: nmcli wifi list fails on AIC8800 SoftAP boards."""
    _run(["ip", "link", "set", WLAN, "up"], 10)
    rows = []
    if shutil.which("iw") is not None:
        found = _run(["iw", "dev", WLAN, "scan"], 45)
        if found.returncode == 0 and found.stdout.strip():
            rows = parse_iw_scan(found.stdout)
            log("iw scan found %s networks" % len(rows))
        else:
            detail = (found.stderr or found.stdout or ("exit %s" % found.returncode)).strip()
            log("iw scan failed: %s" % detail[:300])
    if not rows:
        rows = scan_networks_nmcli()
        log("nmcli scan found %s networks" % len(rows))
    if not rows:
        log("scan returned no SSIDs; page will use manual name entry")
    return rows


def ensure_wlan_managed(timeout=90):
    """Claim wlan0 from NetworkManager; AP create fails while unmanaged."""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline and not _stop:
        _run(["nmcli", "radio", "wifi", "on"], 10)
        _run(["nmcli", "device", "set", WLAN, "managed", "yes"], 10)
        st = _run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"], 10)
        for line in st.stdout.splitlines():
            parts = line.split(":")
            if len(parts) < 3 or parts[0] != WLAN:
                continue
            typ, state = parts[1], parts[2]
            last = "type=%s state=%s" % (typ, state)
            log("wlan0 %s" % last)
            if typ == "wifi" and state != "unmanaged":
                return True
        time.sleep(1)
    raise RuntimeError("wlan0 stayed unmanaged (%s)" % (last or "no status"))


def _kill_pidfile(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            pid = int(fh.read().strip() or "0")
    except (OSError, ValueError):
        return
    if pid <= 1:
        return
    _run(["kill", str(pid)], 5)
    time.sleep(0.2)
    _run(["kill", "-9", str(pid)], 5)
    try:
        os.remove(path)
    except OSError:
        pass


def stop_hostapd_hotspot():
    _kill_pidfile("/run/microduck-hostapd.pid")
    _kill_pidfile("/run/microduck-dnsmasq.pid")
    _run(["pkill", "-x", "hostapd"], 5)
    _run(["ip", "addr", "flush", "dev", WLAN], 10)
    _run(["nmcli", "device", "set", WLAN, "managed", "yes"], 10)


def start_hotspot_hostapd():
    """AIC8800 SoftAP via NetworkManager is broken; use hostapd + dnsmasq."""
    if shutil.which("hostapd") is None:
        raise RuntimeError("hostapd missing")
    if shutil.which("dnsmasq") is None:
        raise RuntimeError("dnsmasq missing")

    stop_hostapd_hotspot()
    _run(["nmcli", "device", "disconnect", WLAN], 15)
    _run(["nmcli", "device", "set", WLAN, "managed", "no"], 10)
    time.sleep(0.5)

    hostapd_conf = "/run/microduck-hostapd.conf"
    dnsmasq_conf = "/run/microduck-dnsmasq.conf"
    with open(hostapd_conf, "w", encoding="utf-8") as fh:
        fh.write(
            "\n".join(
                [
                    "interface=%s" % WLAN,
                    "driver=nl80211",
                    "ssid=%s" % SSID,
                    "hw_mode=g",
                    "channel=6",
                    "ieee80211n=1",
                    "ignore_broadcast_ssid=0",
                    "auth_algs=1",
                    "wpa=2",
                    "wpa_passphrase=%s" % AP_PSK,
                    "wpa_key_mgmt=WPA-PSK",
                    "rsn_pairwise=CCMP",
                    "",
                ]
            )
        )
    with open(dnsmasq_conf, "w", encoding="utf-8") as fh:
        fh.write(
            "\n".join(
                [
                    "interface=%s" % WLAN,
                    "bind-interfaces",
                    "except-interface=lo",
                    "dhcp-range=10.42.0.10,10.42.0.200,255.255.255.0,12h",
                    "dhcp-option=3,10.42.0.1",
                    "dhcp-option=6,10.42.0.1",
                    "address=/#/10.42.0.1",
                    "",
                ]
            )
        )

    _run(["ip", "link", "set", WLAN, "down"], 10)
    _run(["ip", "addr", "flush", "dev", WLAN], 10)
    up = _run(["ip", "link", "set", WLAN, "up"], 10)
    if up.returncode != 0:
        raise RuntimeError((up.stderr or up.stdout or "ip link up failed").strip())
    addr = _run(["ip", "addr", "add", "10.42.0.1/24", "dev", WLAN], 10)
    if addr.returncode != 0 and "File exists" not in (addr.stderr or ""):
        raise RuntimeError((addr.stderr or addr.stdout or "ip addr add failed").strip())

    hap = _run(
        ["hostapd", "-B", "-P", "/run/microduck-hostapd.pid", hostapd_conf],
        20,
    )
    if hap.returncode != 0:
        detail = (hap.stderr or hap.stdout or "hostapd failed").strip()
        raise RuntimeError(detail)

    dns = _run(
        [
            "dnsmasq",
            "--conf-file=%s" % dnsmasq_conf,
            "--pid-file=/run/microduck-dnsmasq.pid",
            "--user=root",
        ],
        15,
    )
    if dns.returncode != 0:
        detail = (dns.stderr or dns.stdout or "dnsmasq failed").strip()
        stop_hostapd_hotspot()
        raise RuntimeError(detail)
    log("hostapd AP up on %s (%s / %s) at 10.42.0.1" % (WLAN, SSID, AP_PSK))


def start_hotspot_fallback():
    """Create an AP profile when `nmcli device wifi hotspot` rejects wlan0."""
    _run(["nmcli", "connection", "delete", HOTSPOT_CON], 20)
    added = _run(
        [
            "nmcli",
            "connection",
            "add",
            "type",
            "wifi",
            "ifname",
            WLAN,
            "con-name",
            HOTSPOT_CON,
            "autoconnect",
            "no",
            "ssid",
            SSID,
            "mode",
            "ap",
        ],
        30,
    )
    if added.returncode != 0:
        detail = (added.stderr or added.stdout or "connection add failed").strip()
        raise RuntimeError(detail)
    for args in (
        ["nmcli", "connection", "modify", HOTSPOT_CON, "802-11-wireless.mode", "ap"],
        ["nmcli", "connection", "modify", HOTSPOT_CON, "802-11-wireless.band", "bg"],
        ["nmcli", "connection", "modify", HOTSPOT_CON, "ipv4.method", "shared"],
        ["nmcli", "connection", "modify", HOTSPOT_CON, "ipv6.method", "ignore"],
        [
            "nmcli",
            "connection",
            "modify",
            HOTSPOT_CON,
            "wifi-sec.key-mgmt",
            "wpa-psk",
            "wifi-sec.psk",
            AP_PSK,
        ],
        ["nmcli", "connection", "modify", HOTSPOT_CON, "connection.autoconnect", "no"],
    ):
        mod = _run(args, 20)
        if mod.returncode != 0:
            detail = (mod.stderr or mod.stdout or "modify failed").strip()
            raise RuntimeError(detail)
    up = _run(["nmcli", "connection", "up", HOTSPOT_CON], 40)
    if up.returncode != 0:
        detail = (up.stderr or up.stdout or "connection up failed").strip()
        raise RuntimeError(detail)


def start_hotspot():
    # Prefer hostapd on boards where NM SoftAP reports "not a Wi-Fi device".
    try:
        start_hotspot_hostapd()
        return
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        log("hostapd path failed (%s); trying nmcli" % exc)

    ensure_wlan_managed()
    _run(["nmcli", "radio", "wifi", "on"], 10)
    _run(["nmcli", "connection", "down", HOTSPOT_CON], 20)
    _run(["nmcli", "connection", "delete", HOTSPOT_CON], 20)
    made = _run(
        [
            "nmcli",
            "device",
            "wifi",
            "hotspot",
            "ifname",
            WLAN,
            "con-name",
            HOTSPOT_CON,
            "ssid",
            SSID,
            "password",
            AP_PSK,
        ],
        40,
    )
    if made.returncode == 0:
        for name in (HOTSPOT_CON, "Hotspot"):
            mode = _run(["nmcli", "-g", "802-11-wireless.mode", "connection", "show", name], 15)
            if mode.returncode == 0 and "ap" in mode.stdout.lower():
                _run(
                    ["nmcli", "connection", "modify", name, "connection.autoconnect", "no"],
                    15,
                )
        return
    detail = (made.stderr or made.stdout or "hotspot failed").strip()
    log("nmcli hotspot rejected (%s); trying AP profile" % detail)
    try:
        start_hotspot_fallback()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc2:
        raise RuntimeError("nmcli=%s; profile=%s" % (detail, exc2))


def stop_hotspot():
    stop_hostapd_hotspot()
    names = [HOTSPOT_CON]
    active = _run(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], 15)
    for line in active.stdout.splitlines():
        name = line.strip()
        if name and name not in names:
            ssid = _run(["nmcli", "-g", "802-11-wireless.ssid", "connection", "show", name], 10)
            mode = _run(["nmcli", "-g", "802-11-wireless.mode", "connection", "show", name], 10)
            if ssid.stdout.strip() == SSID and "ap" in mode.stdout.lower():
                names.append(name)
    for name in names:
        _run(["nmcli", "connection", "down", name], 20)
        _run(["nmcli", "connection", "modify", name, "connection.autoconnect", "no"], 15)


def redirect_http(install):
    if shutil.which("iptables") is None:
        return
    rule = [
        "iptables",
        "-t",
        "nat",
        "-i",
        WLAN,
        "-p",
        "tcp",
        "--dport",
        "80",
        "-j",
        "REDIRECT",
        "--to-ports",
        str(PORT),
    ]
    if install:
        have = _run(rule[:3] + ["-C", "PREROUTING"] + rule[3:], 10)
        if have.returncode != 0:
            _run(rule[:3] + ["-A", "PREROUTING"] + rule[3:], 10)
    else:
        _run(rule[:3] + ["-D", "PREROUTING"] + rule[3:], 10)


def redact(text, secret):
    if secret:
        return text.replace(secret, "********")
    return text


def _escape_nm_ssid(ssid):
    # NetworkManager keyfile uses semicolon escaping for ; and \.
    return ssid.replace("\\", "\\\\").replace(";", "\\;")


def save_home_nmconnection(ssid, psk, priority=50):
    """Persist a station profile for the next boot (NM SoftAP path is unusable)."""
    import uuid

    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in ssid)[:40] or "home"
    path = "/etc/NetworkManager/system-connections/microduck-home-%s.nmconnection" % safe
    try:
        priority = int(priority)
    except (TypeError, ValueError):
        priority = 50
    lines = [
        "[connection]",
        "id=microduck-home-%s" % safe,
        "uuid=%s" % uuid.uuid4(),
        "type=wifi",
        "interface-name=%s" % WLAN,
        "autoconnect=true",
        "autoconnect-priority=%s" % priority,
        "",
        "[wifi]",
        "mode=infrastructure",
        "ssid=%s" % _escape_nm_ssid(ssid),
        "",
    ]
    if psk:
        lines.extend(
            [
                "[wifi-security]",
                "key-mgmt=wpa-psk",
                "psk=%s" % psk,
                "",
            ]
        )
    else:
        lines.extend(["[wifi-security]", "key-mgmt=none", ""])
    lines.extend(
        [
            "[ipv4]",
            "method=auto",
            "",
            "[ipv6]",
            "method=ignore",
            "",
        ]
    )
    try:
        os.makedirs("/etc/NetworkManager/system-connections", mode=0o700, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        os.chmod(path, 0o600)
        log("saved home Wi-Fi profile %s" % path)
        return True
    except OSError as exc:
        log("could not save NM profile (%s)" % exc)
        return False


def _wait_wpa_completed(timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not _stop:
        st = _run(["wpa_cli", "-i", WLAN, "status"], 5)
        if "wpa_state=COMPLETED" in st.stdout:
            return True
        time.sleep(0.5)
    return False


def connect_home_wpa(ssid, psk, priority=100, persist=True):
    """Join with wpa_supplicant. NM device wifi connect is broken on this radio."""
    if shutil.which("wpa_supplicant") is None:
        return False, "wpa_supplicant missing"
    # Keep NetworkManager off this iface while hostapd/wpa own it.
    _run(["nmcli", "device", "set", WLAN, "managed", "no"], 10)
    _run(["pkill", "-x", "wpa_supplicant"], 5)
    _kill_pidfile("/run/microduck-wpa.pid")
    time.sleep(0.3)

    if persist and not save_home_nmconnection(ssid, psk, priority=priority):
        return False, "无法保存 Wi-Fi 配置，请检查磁盘空间和写入权限"
    networks = list_saved_home_networks()
    if not any(item.get("ssid") == ssid for item in networks):
        networks.insert(
            0, {"ssid": ssid, "psk": psk or "", "priority": int(priority or 0)}
        )
        networks.sort(key=lambda item: (-int(item.get("priority") or 0), item.get("ssid") or ""))
    try:
        conf = write_wpa_conf(networks)
    except OSError as exc:
        return False, "write wpa conf failed: %s" % exc
    log(
        "wpa profiles: %s"
        % ", ".join("%s(p=%s)" % (item["ssid"], item.get("priority") or 0) for item in networks)
    )

    # Own unit: the provision service kills its cgroup on exit, which used to
    # drop wpa_supplicant and the 192.168.1.5 address a moment after "joined".
    stay = "/usr/local/sbin/microduck-wpa-stay.sh"
    unit = "/etc/systemd/system/microduck-wpa.service"
    if os.path.isfile(stay) and os.path.isfile(unit):
        _run(["systemctl", "daemon-reload"], 20)
        _run(["systemctl", "enable", "microduck-wpa.service"], 15)
        started = _run(["systemctl", "restart", "microduck-wpa.service"], 20)
        if started.returncode != 0:
            detail = (started.stderr or started.stdout or "systemctl restart failed").strip()
            return False, redact(detail, psk)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and not _stop:
            if wlan_has_ipv4():
                break
            time.sleep(1)
        else:
            st = _run(["systemctl", "status", "microduck-wpa.service", "--no-pager", "-l"], 10)
            return False, redact((st.stdout or st.stderr or "no address")[:300], psk)
    else:
        _run(["ip", "addr", "flush", "dev", WLAN], 10)
        _run(["ip", "link", "set", WLAN, "up"], 10)
        started = _run(
            [
                "wpa_supplicant",
                "-B",
                "-i",
                WLAN,
                "-c",
                conf,
                "-P",
                "/run/microduck-wpa.pid",
            ],
            20,
        )
        if started.returncode != 0:
            return False, redact((started.stderr or started.stdout or "wpa_supplicant failed").strip(), psk)
        if not _wait_wpa_completed(40):
            st = _run(["wpa_cli", "-i", WLAN, "status"], 5)
            return False, redact(
                "Wi-Fi 认证失败（%s）" % ((st.stdout or "no status").strip().replace("\n", "; ")[:240]),
                psk,
            )
        leased = False
        if shutil.which("dhclient") is not None:
            lease = _run(["dhclient", "-1", "-v", WLAN], 35)
            leased = lease.returncode == 0
        if not leased and shutil.which("dhcpcd") is not None:
            lease = _run(["dhcpcd", "-4", "-w", WLAN], 35)
            leased = lease.returncode == 0
        if not leased and not wlan_has_ipv4():
            return False, "已连上热点但没有拿到 IP"
    addrs = _run(["ip", "-4", "-br", "addr", "show", "dev", WLAN], 10)
    log("joined home Wi-Fi via wpa_supplicant: %s addr=%s" % (ssid, (addrs.stdout or "none").strip()))
    return True, ""


def list_saved_home_networks():
    """All microduck-home profiles, highest autoconnect-priority first."""
    folder = "/etc/NetworkManager/system-connections"
    networks = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return networks
    for name in names:
        if not (name.startswith("microduck-home-") and name.endswith(".nmconnection")):
            continue
        ssid = ""
        psk = ""
        priority = 0
        section = ""
        try:
            with open(os.path.join(folder, name), "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        for line in lines:
            if line.startswith("[") and line.endswith("]"):
                section = line
                continue
            if section == "[connection]" and line.startswith("autoconnect-priority="):
                try:
                    priority = int(line.split("=", 1)[1].strip())
                except ValueError:
                    priority = 0
            elif section == "[wifi]" and line.startswith("ssid="):
                ssid = line.split("=", 1)[1]
            elif section == "[wifi-security]" and line.startswith("psk="):
                psk = line.split("=", 1)[1]
        if ssid:
            networks.append({"ssid": ssid, "psk": psk, "priority": priority, "file": name})
    networks.sort(key=lambda item: (-int(item.get("priority") or 0), item.get("ssid") or ""))
    return networks


def saved_home_credentials():
    networks = list_saved_home_networks()
    if not networks:
        return None
    top = networks[0]
    return top["ssid"], top.get("psk") or ""


def write_wpa_conf(networks):
    """Write multi-network wpa_supplicant conf; higher priority connects first when visible."""
    blocks = ["ctrl_interface=/run/wpa_supplicant", "update_config=0"]
    for item in networks:
        ssid = item.get("ssid") or ""
        psk = item.get("psk") or ""
        try:
            priority = int(item.get("priority") or 0)
        except (TypeError, ValueError):
            priority = 0
        ssid_esc = ssid.replace("\\", "\\\\").replace('"', '\\"')
        if psk:
            made = _run(["wpa_passphrase", ssid, psk], 15)
            if made.returncode == 0 and "psk=" in made.stdout:
                net = made.stdout.strip()
                if "priority=" not in net:
                    net = net.replace("\n}", "\n\tpriority=%s\n}" % priority)
                blocks.append(net)
            else:
                psk_esc = psk.replace("\\", "\\\\").replace('"', '\\"')
                blocks.append(
                    "network={\n"
                    '\tssid="%s"\n'
                    '\tpsk="%s"\n'
                    "\tpriority=%s\n"
                    "}" % (ssid_esc, psk_esc, priority)
                )
        else:
            blocks.append(
                "network={\n"
                '\tssid="%s"\n'
                "\tkey_mgmt=NONE\n"
                "\tpriority=%s\n"
                "}" % (ssid_esc, priority)
            )
    body = "\n".join(blocks) + "\n"
    conf = "/run/microduck-wpa.conf"
    persist = "/etc/microduck-wpa.conf"
    with open(conf, "w", encoding="utf-8") as fh:
        fh.write(body)
    with open(persist, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.chmod(persist, 0o600)
    return persist


def bring_up_saved_home():
    """NetworkManager cannot drive this radio. Rejoin with saved profiles (priority order)."""
    networks = list_saved_home_networks()
    if not networks:
        return False
    names = ", ".join(
        "%s(p=%s)" % (item["ssid"], item.get("priority") or 0) for item in networks
    )
    log("bringing up saved Wi-Fi: %s" % names)
    top = networks[0]
    ok, detail = connect_home_wpa(
        top["ssid"], top.get("psk") or "", priority=top.get("priority") or 100, persist=False
    )
    if ok:
        return True
    log("saved Wi-Fi failed: %s" % detail)
    return False


def connect_home(ssid, psk):
    stop_hotspot()
    time.sleep(0.5)
    ok, detail = connect_home_wpa(ssid, psk, priority=100, persist=True)
    if ok:
        return True, ""
    log("wpa join failed (%s); reopening hotspot" % detail)
    try:
        start_hotspot()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        detail = "%s；热点也没有重新打开：%s" % (detail, exc)
    return False, detail


def _play(wav, device):
    try:
        played = subprocess.run(
            ["aplay", "-D", device, "-q", wav],
            timeout=12,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        played = None
    if played is not None and played.returncode == 0:
        return True
    try:
        fallback = subprocess.run(["aplay", "-q", wav], timeout=12, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return fallback.returncode == 0


def _espeak(phrase, device):
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if exe is None or shutil.which("aplay") is None:
        return False
    wav = "/tmp/wifi-provision-prompt.wav"
    for voice in ("cmn", "zh", None):
        args = [exe]
        if voice:
            args.extend(["-v", voice])
        args.extend(["-w", wav, phrase])
        try:
            made = subprocess.run(args, timeout=25, check=False, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if made.returncode != 0:
            continue
        return _play(wav, device)
    return False


def announce():
    """Duck greet, then a spoken sentence, once the codec is up."""
    try:
        device = os.environ.get("WIFI_PROVISION_ALSA", "plughw:aic3104")
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline and not _stop:
            try:
                cards = open("/proc/asound/cards", "r", encoding="utf-8", errors="replace").read()
            except OSError:
                cards = ""
            if "aic3104" in cards.lower() or "tlv320" in cards.lower():
                break
            time.sleep(0.5)
        bank = os.environ.get("WIFI_PROVISION_BANK", "/var/lib/robot/sounds")
        wavs = sorted(glob.glob(os.path.join(bank, "greet", "*.wav")))
        if wavs and shutil.which("aplay"):
            _play(wavs[0], device)
        if not _espeak(PHRASE, device):
            log("spoken prompt unavailable; page is http://10.42.0.1:%s" % PORT)
    except Exception as exc:  # noqa: BLE001 — voice must never kill provision
        log("spoken prompt failed (%s); page is http://10.42.0.1:%s" % (exc, PORT))


_MARK = (
    '<svg class="brand-mark" viewBox="0 0 64 64" aria-hidden="true">'
    '<rect class="mark-paper" x="4" y="6" width="56" height="50" rx="16"/>'
    '<path class="mark-drip" d="M18 54c1 7 4 11 2 16-1-6-3-10-2-16zm12 0c2 8 5 13 2 18-2-6-4-11-2-18zm14 0c1 6 3 9 1 14-1-5-2-8-1-14z"/>'
    '<rect class="mark-ink" x="16" y="24" width="32" height="22" rx="7"/>'
    '<circle class="mark-spray" cx="27" cy="35" r="3.4"/>'
    '<circle class="mark-spray" cx="37" cy="35" r="3.4"/>'
    '<rect class="mark-ink" x="29" y="14" width="6" height="11" rx="3"/>'
    '<circle class="mark-ink" cx="32" cy="12" r="3.5"/>'
    '<path class="mark-spray" d="M50 16l1.4 3.2 3.4.3-2.6 2.2.8 3.4-3-1.8-3 1.8.8-3.4-2.6-2.2 3.4-.3z"/>'
    "</svg>"
)


def page(rows, message):
    """Phone page in the console's BoBo sticker chrome. The hotspot name is Microduck."""
    nets = []
    for ssid, signal, _security in rows:
        nets.append(
            '<label class="net"><input type="radio" name="ssid" value="%s">'
            "<span>%s</span><small>信号 %s</small></label>"
            % (
                html.escape(ssid, quote=True),
                html.escape(ssid),
                html.escape(signal or "—"),
            )
        )
    if nets:
        choice = (
            '<div class="nets" role="radiogroup" aria-label="附近的网络">%s</div>'
            % "".join(nets)
        )
    else:
        choice = (
            '<p class="empty">没有扫到附近网络。可点「重新扫描」，或在下方直接填写名称。</p>'
        )
    if message:
        if message.startswith("已连上"):
            kind = "ok"
        elif message.startswith("正在"):
            kind = "ok"
        else:
            kind = "warn"
        note = '<p class="banner %s" role="status">%s</p>' % (kind, html.escape(message))
    else:
        note = ""
    # Do NOT nest forms: a rescan <form> inside /connect breaks the Connect
    # button on many phones (click appears to do nothing).
    html_doc = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>MicroDuck · 配置 Wi-Fi</title>
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;background:#0c0c0c;color:#f4f1ea;
 font:15px/1.55 "Microsoft YaHei",Arial,sans-serif;
 background-image:
  radial-gradient(circle at 8% 12%,#ffffff22 0 10px,transparent 12px),
  radial-gradient(circle at 92% 80%,#ffffff18 0 18px,transparent 20px),
  radial-gradient(circle at 18% 92%,#e8ff4722 0 9px,transparent 11px)}
.wrap{max-width:32rem;margin:0 auto;padding:22px 16px 32px}
.brand{display:flex;align-items:flex-start;gap:12px}
.brand-mark{width:52px;height:52px;flex:none}
.mark-paper{fill:#f7f7f7}.mark-ink{fill:#141414}.mark-spray{fill:#e8ff47}.mark-drip{fill:#8a8a8a}
.brand-lockup{display:block;font-family:Arial Black,"Microsoft YaHei",sans-serif;font-size:20px;
 font-weight:900;letter-spacing:-.04em;line-height:1;color:#fff;text-shadow:3px 3px 0 #7a7a7a}
.brand-sub{display:block;margin-top:6px;font-size:13px;font-weight:800}
h1{margin:22px 0 8px;font-family:Arial Black,"Microsoft YaHei",sans-serif;font-size:28px;
 font-weight:900;letter-spacing:-.04em;color:#fff;text-shadow:4px 4px 0 #6d6d6d}
.lead{margin:0 0 8px;color:#f4f1ea}
.lead.hint{margin:0 0 16px;color:#bdbdbd}
.chip{display:inline-block;margin:0 6px 0 0;padding:2px 8px;border-radius:999px;
 border:1px solid #f4f1ea55;color:#e8ff47;font-weight:800}
.panel{background:#161616;border:3px solid #f4f1ea;border-radius:18px;
 box-shadow:6px 6px 0 #5a5a5a;padding:16px}
.banner{margin:0 0 14px;padding:11px 14px;border-radius:12px;font-size:14px}
.banner.warn{border:2px solid #ffb4a8;background:#2c201c;color:#ffd0c8}
.banner.ok{border:2px solid #e8ff47;background:#1c2414;color:#e8ff47}
.nets{display:grid;gap:8px;margin-bottom:14px}
.net{display:flex;align-items:center;gap:10px;padding:10px 12px;border:2px solid #f4f1ea;
 border-radius:14px;background:#101010}
.net:has(input:checked){border-color:#e8ff47;box-shadow:3px 3px 0 #5c5c5c}
.net input{accent-color:#e8ff47;width:18px;height:18px;flex:none}
.net span{font-weight:700;overflow-wrap:anywhere}
.net small{margin-left:auto;color:#bdbdbd;white-space:nowrap}
.empty{margin:0 0 14px;color:#bdbdbd}
label.field{display:block;margin:12px 0;font-size:13px;font-weight:700;color:#f4f1ea}
input[type=text],input[type=password]{display:block;width:100%;margin-top:6px;padding:10px 12px;
 background:#101010;color:#f4f1ea;border:2px solid #f4f1ea;border-radius:10px;font:inherit}
button{display:block;width:100%;margin-top:8px;padding:12px 16px;border:2px solid #141414;
 border-radius:999px;background:#e8ff47;color:#141414;font:inherit;font-weight:800;cursor:pointer;
 box-shadow:3px 3px 0 #5c5c5c}
button.secondary{background:#101010;color:#e8ff47;border-color:#e8ff47}
button:hover{background:#f4ff8a;color:#141414}
footer{margin-top:18px;color:#9a9a9a;font-size:11px;letter-spacing:.14em}
</style></head><body>
<div class="wrap">
<div class="brand">@@MARK@@<span><span class="brand-lockup">MicroDuck</span><span class="brand-sub">鸭子配网</span></span></div>
<h1>配置 Wi-Fi</h1>
<p class="lead">热点 <span class="chip">@@SSID@@</span>密码 <span class="chip">@@PSK@@</span></p>
<p class="lead hint">点连接后手机会暂时离开这个热点；失败后请重新连上 Microduck 再打开本页。</p>
<section class="panel">@@NOTE@@
@@CHOICE@@
<form method="post" action="/rescan" style="margin:0 0 14px">
<button class="secondary" type="submit">重新扫描</button>
</form>
<form method="post" action="/connect">
@@RADIOS@@
<label class="field">网络名称<input type="text" name="ssid_manual" autocomplete="off" placeholder="上面没有就自己填"></label>
<label class="field">密码<input type="password" name="psk" autocomplete="off"></label>
<button type="submit">连接</button>
</form></section>
<footer>BOBOMAKER / MICRODUCK</footer>
</div></body></html>"""
    # Radio inputs must live inside the /connect form; the visible list above
    # is only for layout when we duplicate — keep a single copy inside connect.
    radios = ""
    if nets:
        radios = (
            '<div class="nets" role="radiogroup" aria-label="附近的网络">%s</div>'
            % "".join(nets)
        )
        choice = ""
    return (
        html_doc.replace("@@MARK@@", _MARK)
        .replace("@@SSID@@", html.escape(SSID))
        .replace("@@PSK@@", html.escape(AP_PSK))
        .replace("@@NOTE@@", note)
        .replace("@@CHOICE@@", choice)
        .replace("@@RADIOS@@", radios)
    )


class Portal:
    def __init__(self, rows):
        self.rows = rows
        self.message = ""
        self.done = False
        self.lock = threading.Lock()


def make_handler(portal):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code, body):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            try:
                self.wfile.flush()
            except OSError:
                pass

        def do_GET(self):
            with portal.lock:
                body = page(portal.rows, portal.message)
            self._send(200, body)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(min(length, 4096)).decode("utf-8", "replace")
            form = parse_qs(raw, keep_blank_values=True)
            if path == "/rescan":
                log("rescan requested from provision page")
                # Reply first: stopping the AP drops the phone immediately.
                with portal.lock:
                    portal.message = (
                        "正在重新扫描。热点会短暂关闭，请十几秒后重新连接 Microduck，"
                        "再打开 http://10.42.0.1:%s 查看结果。" % PORT
                    )
                    body = page(portal.rows, portal.message)
                self._send(200, body)
                try:
                    stop_hotspot()
                    time.sleep(0.5)
                    rows = scan_networks()
                    start_hotspot()
                    with portal.lock:
                        portal.rows = rows
                        portal.message = "已重新扫描，找到 %s 个网络。" % len(rows)
                    log("rescan finished with %s networks" % len(rows))
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    log("rescan failed: %s" % exc)
                    try:
                        start_hotspot()
                    except Exception as exc2:  # noqa: BLE001
                        log("could not restore hotspot after rescan: %s" % exc2)
                    with portal.lock:
                        portal.message = "重新扫描失败：%s" % exc
                return
            if path != "/connect":
                self._send(404, page(portal.rows, "未知地址"))
                return
            manual = (form.get("ssid_manual") or [""])[0].strip()
            chosen = (form.get("ssid") or [""])[0].strip()
            ssid = manual or chosen
            psk = (form.get("psk") or [""])[0]
            if not ssid:
                with portal.lock:
                    portal.message = "请填写网络名称。"
                    body = page(portal.rows, portal.message)
                self._send(400, body)
                return
            log("joining a network named %s" % ssid)
            # Reply before tearing down the AP, otherwise the phone never sees feedback.
            with portal.lock:
                portal.message = (
                    "正在连接 %s。手机会暂时断开热点；失败后请重新连接 Microduck 再打开本页。"
                    % ssid
                )
                body = page(portal.rows, portal.message)
            self._send(200, body)
            try:
                ok, detail = connect_home(ssid, psk)
            except (OSError, subprocess.TimeoutExpired) as exc:
                ok, detail = False, str(exc)
            with portal.lock:
                if ok:
                    portal.done = True
                    portal.message = "已连上 %s。热点会关闭，请把手机连回这个网络。" % ssid
                else:
                    portal.message = detail or "没有连上，热点已重新打开。"
            log("join %s -> %s" % (ssid, "ok" if ok else detail))

    return Handler


def serve(portal):
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(portal))
    except OSError as exc:
        log("cannot listen on port %s (%s)" % (PORT, exc))
        return
    httpd.timeout = 1
    deadline = time.monotonic() + PROVISION_S
    log("provision page on http://10.42.0.1:%s for %s minutes" % (PORT, PROVISION_S // 60))
    while time.monotonic() < deadline and not portal.done and not _stop:
        httpd.handle_request()
    httpd.server_close()
    if not portal.done:
        log("provision window ended without a new network")


def _on_signal(signum, _frame):
    global _stop
    _stop = True
    log("stopping on signal %s" % signum)


def provision():
    log("button pressed; waiting for wlan0")
    threading.Thread(target=announce, name="wifi-provision-voice", daemon=True).start()
    if not wait_wlan():
        log("wlan0 did not appear; provision mode aborted")
        return 1
    try:
        rows = scan_networks()
    except (OSError, subprocess.TimeoutExpired) as exc:
        log("scan failed (%s); the page will take a typed name" % exc)
        rows = []
    try:
        start_hotspot()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        log("hotspot failed: %s" % exc)
        return 1
    redirect_http(True)
    portal = Portal(rows)
    try:
        serve(portal)
    finally:
        redirect_http(False)
        # A successful join leaves wpa_supplicant and its DHCP address in place.
        # stop_hotspot() flushes that address, which is why SSH never appeared.
        if portal.done:
            log("joined; keeping wpa_supplicant and the address")
        else:
            stop_hotspot()
    return 0


def main(argv):
    if "--check" in argv:
        chip = find_chip()
        line = int(os.environ.get("WIFI_PROVISION_GPIO_LINE", str(GPIO_LINE)))
        if not chip:
            log("no gpiochip labelled %s" % GPIO_BANK_LABEL)
            return 1
        try:
            level = GpioReader(chip, line).level()
        except (OSError, RuntimeError) as exc:
            log("%s" % exc)
            return 1
        log(
            "pin %s %s line %s level %s (%s)"
            % (HEADER_PIN, chip, line, level, "pressed" if level == 0 else "released")
        )
        return 0

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    if "--force" in argv or "--provision" in argv:
        log("forced provision mode")
        return provision()

    try:
        boot = uptime_s()
    except (OSError, ValueError) as exc:
        log("no uptime (%s); not entering provision mode" % exc)
        return 0
    if boot > WINDOW_S + 30:
        # A manual restart long after boot is not the power-on window. Holding
        # the button still counts, and next_action allows that. A late start
        # with the button released must leave the network alone — the watch
        # does that in one sample. Nothing extra to refuse here.
        pass
    chip = find_chip()
    line = int(os.environ.get("WIFI_PROVISION_GPIO_LINE", str(GPIO_LINE)))
    if chip:
        if watch_button(GpioReader(chip, line)):
            log("provision mode (button)")
            return provision()
        log("button not pressed in the first %.0fs" % WINDOW_S)
    else:
        log(
            "no gpiochip labelled %s (or WIFI_PROVISION_GPIO_CHIP unset); "
            "button watch skipped" % GPIO_BANK_LABEL
        )

    # Factory / clone wipe: no saved home Wi-Fi → open the same hotspot.
    # This unit starts in sysinit, before NetworkManager. Wait for wlan0
    # first so nmcli is actually usable, otherwise we time out and exit
    # while the radio is still coming up.
    log("checking whether home Wi-Fi is configured")
    if not wait_wlan(180):
        log("wlan0 did not appear; skipping auto provision")
        return 0
    return boot_wifi()


def station_online():
    # A hotspot address alone is not evidence of a station connection.
    if not wlan_has_ipv4():
        return False
    try:
        link = _run(["iw", "dev", WLAN, "link"], 5)
        if link.returncode == 0:
            return link.stdout.lstrip().startswith("Connected to ")
    except (OSError, subprocess.TimeoutExpired):
        pass
    mode = _run(["nmcli", "-g", "GENERAL.STATE", "device", "show", WLAN], 5)
    return mode.stdout.startswith("100") and not any(
        line.strip().startswith("10.42.0.1/") for line in
        _run(["ip", "-4", "-o", "addr", "show", "dev", WLAN], 5).stdout.split()
    )


def boot_wifi():
    if not auto_provision_enabled():
        log("automatic provisioning disabled")
        return 0
    if station_online():
        log("station already connected; leaving it alone")
        return 0
    # The portal writes keyfiles directly. NM may not have loaded them yet.
    saved = list_saved_home_networks()
    if not saved:
        missing = no_home_wifi(timeout=30)
        saved = list_saved_home_networks()
        if not saved and not missing:
            log("waiting for NetworkManager to connect its own profile")
            if wait_home_online(timeout=45) and station_online():
                return 0
    if saved:
        if station_online() or bring_up_saved_home():
            log("home Wi-Fi connected")
            return 0
        log("saved Wi-Fi failed; falling back to setup hotspot")
    else:
        log("no usable home connection; falling back to setup hotspot")
    if _stop or station_online():
        return 0
    return provision()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(0)
