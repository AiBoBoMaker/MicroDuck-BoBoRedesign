#!/usr/bin/env python3
"""Dump what the Feetech IMU (ID 200) actually puts on the servo UART.

Does not move motors. Stop robotd first:

    sudo systemctl stop robotd
    sudo python3 imu_bus_spy.py --port /dev/ttyS0
    sudo python3 imu_bus_spy.py --port /dev/ttyS0 --repeat

Prints idle noise, ping/identity, unicast 56/15, diagnostic 124/20, one
Sync Read of ID 200, and a ping of servo 14 so you can see if the IMU is
jamming the bus. Every RX burst is hex-dumped, even when checksums fail.
"""

from __future__ import annotations

import argparse
import math
import os
import select
import struct
import sys
import termios
import time

BAUD = 1_000_000
IMU_ID = 200
SERVO_PROBE_ID = 14
BROADCAST = 254
PING = 1
READ = 2
SYNC_READ = 0x82
SYNC_ADDRESS = 56
SYNC_LENGTH = 15
DIAG_ADDRESS = 124
DIAG_LENGTH = 20
IDENTITY = bytes((6, 0, 0, 0, 0xF2))
GYRO_DPS_PER_COUNT = 0.0175
MOUNT_QUAT = (math.cos(math.pi / 4), 0.0, math.sin(math.pi / 4), 0.0)


def packet(dev_id, instruction, params=b""):
    body = bytes((dev_id, len(params) + 2, instruction)) + params
    return b"\xff\xff" + body + bytes((~sum(body) & 0xFF,))


def hexdump(data, width=16):
    if not data:
        return "  (empty)"
    lines = []
    for i in range(0, len(data), width):
        chunk = data[i : i + width]
        hx = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"  {i:04x}  {hx:<{width * 3}}  {asc}")
    return "\n".join(lines)


def split_frames(buf):
    """Yield (offset, frame_or_None, note) walking FF FF candidates."""
    i = 0
    while i + 4 <= len(buf):
        if buf[i : i + 2] != b"\xff\xff":
            i += 1
            continue
        dev_id, length = buf[i + 2], buf[i + 3]
        total = length + 4
        if length < 2 or i + total > len(buf):
            yield i, None, f"short/id={dev_id} len={length} need={total} have={len(buf) - i}"
            break
        frame = bytes(buf[i : i + total])
        ok = (sum(frame[2:]) & 0xFF) == 0xFF
        err = frame[4]
        data = frame[5 : total - 1]
        note = (
            f"id={dev_id} len={length} err/instr=0x{err:02x} data={len(data)}b "
            f"csum={'ok' if ok else 'BAD'}"
        )
        yield i, frame, note
        i += total if ok else 1


class Port:
    def __init__(self, path, baud=BAUD):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            import fcntl

            fcntl.ioctl(self.fd, termios.TIOCEXCL)
        except OSError:
            pass
        if not hasattr(termios, f"B{baud}"):
            raise SystemExit(f"termios has no B{baud}")
        speed = getattr(termios, f"B{baud}")
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0
        attrs[4] = speed
        attrs[5] = speed
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def write(self, data):
        view = memoryview(data)
        deadline = time.monotonic() + 0.05
        while view:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("serial write timeout")
            _, w, _ = select.select([], [self.fd], [], left)
            if not w:
                raise TimeoutError("serial write timeout")
            try:
                n = os.write(self.fd, view)
            except BlockingIOError:
                continue
            view = view[n:]

    def collect(self, timeout):
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            left = deadline - time.monotonic()
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                break
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                break
            buf += chunk
            # keep draining while bytes keep arriving
            deadline = min(deadline, time.monotonic() + 0.008)
        return bytes(buf)

    def flush(self):
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def half_to_float(raw):
    sign = -1.0 if raw & 0x8000 else 1.0
    exponent = (raw >> 10) & 0x1F
    mantissa = raw & 0x3FF
    if exponent == 0:
        return sign * mantissa * 2.0**-24
    if exponent == 31:
        return math.inf if mantissa == 0 else math.nan
    return sign * (1.0 + mantissa / 1024.0) * 2.0 ** (exponent - 15)


def quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def euler_deg(quat):
    w, x, y, z = quat
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def decode_fast(block15):
    lines = []
    if len(block15) != 15:
        return [f"  not 15 bytes ({len(block15)})"]
    if block15[14] != 0 or block15[13] & 0xF0:
        lines.append(f"  status/reserved unusual: [13]=0x{block15[13]:02x} [14]=0x{block15[14]:02x}")
    gx, gy, gz = struct.unpack_from("<3h", block15, 0)
    gyro = [v * GYRO_DPS_PER_COUNT for v in (gx, gy, gz)]
    x, y, z = (half_to_float(struct.unpack_from("<H", block15, 6 + 2 * i)[0]) for i in range(3))
    w = math.sqrt(max(0.0, 1.0 - (x * x + y * y + z * z)))
    quat = quat_mul((w, x, y, z), (MOUNT_QUAT[0], -MOUNT_QUAT[1], -MOUNT_QUAT[2], -MOUNT_QUAT[3]))
    roll, pitch, yaw = euler_deg(quat)
    seq = block15[12]
    status = block15[13]
    ready = status & 0x07 == 0
    lines.append(f"  seq={seq} status=0x{status:02x} ready={'yes' if ready else 'NO'}")
    lines.append(f"  gyro_raw=({gx},{gy},{gz})  gyro_dps=({gyro[0]:.1f},{gyro[1]:.1f},{gyro[2]:.1f})")
    lines.append(f"  quat_xyz_half=({x:.4f},{y:.4f},{z:.4f}) w={w:.4f}")
    lines.append(f"  rpy_deg=({roll:.1f},{pitch:.1f},{yaw:.1f})")
    return lines


def decode_diag(block20):
    if len(block20) != 20:
        return [f"  not 20 bytes ({len(block20)})"]
    seq = struct.unpack_from("<I", block20, 12)[0]
    age = struct.unpack_from("<H", block20, 16)[0]
    flags = block20[18]
    schema = block20[19]
    lines = [
        f"  seq_u32={seq} age_ms={age} flags=0x{flags:02x} schema={schema}",
        f"  schema_ok={schema == 1}",
    ]
    lines.extend(decode_fast(block20[:12] + bytes((seq & 0xFF, flags, 0))))
    return lines


def section(title):
    print()
    print(f"== {title} ==")


def show_rx(label, tx, rx):
    print(f"-- {label}")
    print(f"TX {len(tx)} bytes:\n{hexdump(tx)}")
    print(f"RX {len(rx)} bytes:\n{hexdump(rx)}")
    found = False
    for off, frame, note in split_frames(rx):
        found = True
        print(f"  frame @{off}: {note}")
        if frame is not None:
            print(hexdump(frame))
    if rx and not found:
        print("  no FF FF frame candidates")
    return rx


def transact(port, label, tx, wait):
    port.flush()
    port.write(tx)
    rx = port.collect(wait)
    show_rx(label, tx, rx)
    return rx


def status_payloads(rx, expect_id=None, expect_data=None):
    out = []
    for _, frame, _ in split_frames(rx):
        if frame is None:
            continue
        if (sum(frame[2:]) & 0xFF) != 0xFF:
            continue
        dev_id, length, err = frame[2], frame[3], frame[4]
        data = frame[5 : length + 3]
        if expect_id is not None and dev_id != expect_id:
            continue
        if err == READ or err == PING:
            continue
        if expect_data is not None and len(data) != expect_data:
            continue
        out.append((dev_id, err, data))
    return out


def once(port, listen_s):
    section(f"idle listen {listen_s * 1000:.0f} ms (no TX — IMU flooding?)")
    port.flush()
    idle = port.collect(listen_s)
    print(f"RX {len(idle)} bytes:\n{hexdump(idle)}")
    if idle:
        print("  bus is not quiet with IMU attached")
        for off, frame, note in split_frames(idle):
            print(f"  frame @{off}: {note}")
    else:
        print("  quiet")

    section("ping ID 200")
    transact(port, "PING 200", packet(IMU_ID, PING), 0.03)

    section("unicast READ ID 200  addr 0 len 5  (model identity)")
    rx = transact(port, "READ 0/5", packet(IMU_ID, READ, bytes((0, 5))), 0.04)
    for dev_id, err, data in status_payloads(rx, IMU_ID, 5):
        print(f"  identity {data.hex()}  match_FT6={data == IDENTITY}  status_err=0x{err:02x}")

    section("unicast READ ID 200  addr 56 len 15  (fast IMU block)")
    rx = transact(port, "READ 56/15", packet(IMU_ID, READ, bytes((SYNC_ADDRESS, SYNC_LENGTH))), 0.04)
    for _, err, data in status_payloads(rx, IMU_ID, 15):
        print(f"  status_err=0x{err:02x}")
        print("\n".join(decode_fast(data)))

    section("unicast READ ID 200  addr 124 len 20  (diagnostic)")
    rx = transact(port, "READ 124/20", packet(IMU_ID, READ, bytes((DIAG_ADDRESS, DIAG_LENGTH))), 0.05)
    for _, err, data in status_payloads(rx, IMU_ID, 20):
        print(f"  status_err=0x{err:02x}")
        print("\n".join(decode_diag(data)))

    section("Sync Read broadcast, ID list = [200] only")
    params = bytes((SYNC_ADDRESS, SYNC_LENGTH, IMU_ID))
    rx = transact(port, "SYNC_READ 200", packet(BROADCAST, SYNC_READ, params), 0.04)
    for _, err, data in status_payloads(rx, IMU_ID, 15):
        print(f"  status_err=0x{err:02x}")
        print("\n".join(decode_fast(data)))

    section(f"ping servo ID {SERVO_PROBE_ID} (bus still alive?)")
    rx = transact(port, f"PING {SERVO_PROBE_ID}", packet(SERVO_PROBE_ID, PING), 0.02)
    hits = status_payloads(rx, SERVO_PROBE_ID, 0)
    print("  servo answered" if hits else "  servo silent — IMU may be holding the line")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", default="/dev/ttyS0")
    parser.add_argument("--baud", type=int, default=BAUD)
    parser.add_argument("--listen-ms", type=float, default=200.0)
    parser.add_argument("--repeat", action="store_true")
    parser.add_argument("--hz", type=float, default=5.0)
    args = parser.parse_args(argv)

    print(f"{args.port}  {args.baud} baud  IMU id {IMU_ID}")
    print("stop robotd first if this open fails")
    port = Port(args.port, args.baud)
    try:
        once(port, args.listen_ms / 1000.0)
        if not args.repeat:
            return 0
        period = 1.0 / max(args.hz, 0.5)
        print("\n== repeat unicast 56/15  Ctrl-C to stop ==")
        while True:
            started = time.monotonic()
            tx = packet(IMU_ID, READ, bytes((SYNC_ADDRESS, SYNC_LENGTH)))
            port.flush()
            port.write(tx)
            rx = port.collect(0.03)
            payloads = status_payloads(rx, IMU_ID, 15)
            stamp = time.strftime("%H:%M:%S")
            if not payloads:
                print(f"{stamp}  no 56/15  rx={len(rx)}  {rx[:32].hex()}")
            else:
                _, err, data = payloads[0]
                print(f"{stamp}  err=0x{err:02x}  {data.hex()}")
                for line in decode_fast(data):
                    print(line)
            time.sleep(max(0.0, period - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print("\nstopped")
        return 0
    finally:
        port.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
