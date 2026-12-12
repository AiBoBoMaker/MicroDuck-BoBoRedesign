#!/usr/bin/env python3
"""Read-only Feetech bus monitor for HD1910 / FT6 — works with `robotd` stopped.

Same wire traffic as `duck-control/src/feetech.rs`: one Sync Read of the 15-byte
block at address 56 covering the `imu_to_feetech` board (ID 200) and the fifteen
joints. Nothing here ever sends a write instruction, so it cannot move the robot.

`robotd` owns the UART exclusively, so stop it first:

    sudo systemctl stop robotd
    sudo python3 tools/bus_monitor.py             # live table, Ctrl-C to quit
    sudo python3 tools/bus_monitor.py --once      # one snapshot
    sudo python3 tools/bus_monitor.py --scan      # ping every ID 0..253
    sudo systemctl start robotd

The duck may still be holding its last pose (torque stays on when the daemon is
stopped mid-run); support it before reading if it is standing.

Units are the ones the bus actually reports. Model-specific current/gain units
are deliberately shown raw rather than guessed, matching the Rust decoder.
"""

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
BROADCAST = 254
PING = 1
READ = 2
SYNC_READ = 0x82
SYNC_ADDRESS = 56
SYNC_LENGTH = 15

JOINT_IDS = (20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14)
JOINT_NAMES = (
    "left_hip_yaw",
    "left_hip_roll",
    "left_hip_pitch",
    "left_knee",
    "left_ankle",
    "neck_pitch",
    "head_pitch",
    "head_yaw",
    "head_roll",
    "mouth",
    "right_hip_yaw",
    "right_hip_roll",
    "right_hip_pitch",
    "right_knee",
    "right_ankle",
)

DEFAULT_PORTS = ("/dev/ttyACM0", "/dev/ttyS2", "/dev/ttyUSB0", "/dev/ttyS0")
# The installed service config first, then the legacy location.
CONFIG_PATHS = (
    "/etc/robot/feetech-ft5/robotd.toml",
    "/etc/robot/robotd.toml",
)

# hd1910.rs: SPEED_RAD_S_PER_COUNT = 50 * TAU / 4096, shown here in deg/s.
SPEED_DEG_S_PER_COUNT = 50.0 * 360.0 / 4096.0
# imu.rs: +/-500 dps at 17.5 mdps/LSB.
GYRO_DPS_PER_COUNT = 0.0175
# imu.rs DEFAULT_MOUNT: trunk = [+sensor Z, +sensor Y, -sensor X], +90 deg about Y.
MOUNT_QUAT = (math.cos(math.pi / 4), 0.0, math.sin(math.pi / 4), 0.0)


class BusError(Exception):
    pass


# ── packets ──────────────────────────────────────────────────────────────────


def packet(dev_id, instruction, params=b""):
    """Feetech frame: FF FF ID LEN INSTR PARAMS CHECKSUM (checksum = ~sum)."""
    body = bytes((dev_id, len(params) + 2, instruction)) + params
    return b"\xff\xff" + body + bytes((~sum(body) & 0xFF,))


def find_status(buf, expected_data=None):
    """Pull one checksum-valid status frame off the front of *buf*.

    Returns ((id, error, data) | None, bytes_to_drop). `expected_data` is the
    payload length, so the frame's length byte must be that plus two. Mirrors the
    Rust Decoder: noise and bad checksums cost one byte and a resynchronisation.
    """
    start = 0
    while True:
        if len(buf) - start < 2:
            return None, start
        if buf[start : start + 2] != b"\xff\xff":
            start += 1
            continue
        if len(buf) - start < 4:
            return None, start
        dev_id, length = buf[start + 2], buf[start + 3]
        if (
            dev_id >= BROADCAST
            or length < 2
            or (expected_data is not None and length != expected_data + 2)
        ):
            start += 1
            continue
        total = length + 4
        if len(buf) - start < total:
            return None, start
        frame = buf[start : start + total]
        if sum(frame[2:]) & 0xFF != 0xFF:
            start += 1
            continue
        return (dev_id, frame[4], bytes(frame[5 : total - 1])), start + total


# ── serial ───────────────────────────────────────────────────────────────────


class BusPort:
    def __init__(self, path, baud=BAUD):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            raise BusError(
                f"cannot open {path}: {exc}\n"
                "  robotd owns the UART: sudo systemctl stop robotd\n"
                "  and check permissions (the board is root, a desktop user needs dialout)."
            ) from exc
        try:
            # Like the Rust Bus: refuse a second reader rather than interleave frames.
            import fcntl

            fcntl.ioctl(self.fd, termios.TIOCEXCL)
        except OSError:
            pass
        if not hasattr(termios, f"B{baud}"):
            raise BusError(f"termios has no B{baud} on this system")
        speed = getattr(termios, f"B{baud}")
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0  # iflag: raw
        attrs[1] = 0  # oflag: raw
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0  # lflag: no echo/canonical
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
                raise BusError("serial write timeout")
            _, writable, _ = select.select([], [self.fd], [], left)
            if not writable:
                raise BusError("serial write timeout")
            try:
                written = os.write(self.fd, view)
            except BlockingIOError:
                continue
            view = view[written:]

    def read(self, timeout):
        if timeout <= 0:
            return b""
        readable, _, _ = select.select([self.fd], [], [], timeout)
        if not readable:
            return b""
        try:
            return os.read(self.fd, 4096)
        except BlockingIOError:
            return b""

    def flush_input(self):
        try:
            termios.tcflush(self.fd, termios.TCIFLUSH)
        except termios.error as exc:
            raise BusError(
                f"{self.path}: tty flush failed ({exc}) — the port is hung up or is "
                "not a usable UART; check the node name, `fuser -v`, `dmesg | grep -i tty`"
            ) from exc

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


# ── transactions ─────────────────────────────────────────────────────────────


def exchange(port, dev_id, instruction, params, timeout, expected_data=None):
    """Unicast request/reply, skipping the instruction echo a READ/PING leaves."""
    port.flush_input()
    port.write(packet(dev_id, instruction, params))
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        buf += port.read(deadline - time.monotonic())
        while True:
            status, drop = find_status(buf, expected_data)
            del buf[:drop]
            if status is None:
                break
            sid, error, data = status
            if sid != dev_id:
                continue
            if error == instruction and data == params:
                continue  # the echoed request, not a status
            if error:
                raise BusError(f"ID {dev_id}: status error 0x{error:02x}")
            if expected_data is not None and len(data) != expected_data:
                raise BusError(
                    f"ID {dev_id}: short status {len(data)}/{expected_data} bytes"
                )
            return data
    raise BusError(f"ID {dev_id}: response timeout")


def sync_read(port, ids, address=SYNC_ADDRESS, length=SYNC_LENGTH, timeout=0.030):
    """One Sync Read. Partial answers are normal on a bus with a missing device."""
    params = bytes((address, length)) + bytes(ids)
    port.flush_input()
    port.write(packet(BROADCAST, SYNC_READ, params))
    deadline = time.monotonic() + timeout
    pending = set(ids)
    blocks = {}
    errors = {}
    buf = bytearray()
    while pending and time.monotonic() < deadline:
        buf += port.read(deadline - time.monotonic())
        while True:
            status, drop = find_status(buf, length)
            del buf[:drop]
            if status is None:
                break
            sid, error, data = status
            if sid not in pending:
                continue
            pending.discard(sid)
            if error:
                errors[sid] = error
            elif len(data) == length:
                blocks[sid] = data
            else:
                errors[sid] = 0xFF
    return blocks, errors, sorted(pending)


def ping(port, dev_id, timeout=0.006):
    try:
        exchange(port, dev_id, PING, b"", timeout, expected_data=0)
    except BusError:
        return False
    return True


def looks_alive(port, timeout=0.008):
    """Ping a few known IDs: tells a live bus from an unrelated tty node."""
    return any(ping(port, dev_id, timeout) for dev_id in (IMU_ID, 20, 30))


# ── decoding ─────────────────────────────────────────────────────────────────


def u16(block, offset):
    return block[offset] | (block[offset + 1] << 8)


def signed_magnitude(raw, sign_bit):
    """HD1910 signed-magnitude register: the top bit is the sign, not two's complement."""
    sign = 1 << sign_bit
    magnitude = raw & (sign - 1)
    return -magnitude if raw & sign else magnitude


def decode_servo(block):
    return {
        "position": signed_magnitude(u16(block, 0), 15),
        "speed": signed_magnitude(u16(block, 2), 15),
        "load": signed_magnitude(u16(block, 4), 10),
        "volts": block[6] * 0.1,
        "temp": block[7],
        "moving": block[10] != 0,
        "current": signed_magnitude(u16(block, 13), 15),
    }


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


def decode_imu(block):
    """12-byte SFLP block: gyro i16 x3, then x/y/z half-float, w = sqrt(1 - x^2-y^2-z^2)."""
    gyro_raw = struct.unpack_from("<3h", block, 0)
    gyro_sensor = [value * GYRO_DPS_PER_COUNT for value in gyro_raw]
    x, y, z = (
        half_to_float(struct.unpack_from("<H", block, 6 + 2 * index)[0])
        for index in range(3)
    )
    w = math.sqrt(max(0.0, 1.0 - (x * x + y * y + z * z)))
    # imu.rs: trunk quaternion = sensor quaternion x mount-inverse.
    quat = quat_mul(
        (w, x, y, z),
        (MOUNT_QUAT[0], -MOUNT_QUAT[1], -MOUNT_QUAT[2], -MOUNT_QUAT[3]),
    )
    # imu.rs mount: trunk = [+sensor Z, +sensor Y, -sensor X].
    gyro_trunk = (gyro_sensor[2], gyro_sensor[1], -gyro_sensor[0])
    return {
        "gyro": gyro_trunk,
        "euler": euler_deg(quat),
        "quat": quat,
        # feetech.rs ImuSample: low three status bits carry staleness, bit 14 reserved.
        "ready": block[13] & 0x07 == 0,
        "sequence": block[12],
    }


# ── reporting ────────────────────────────────────────────────────────────────


def read_all(port, timeout=0.030):
    ids = (IMU_ID,) + JOINT_IDS
    return sync_read(port, ids, timeout=timeout)


def render(blocks, errors, missing, port_path, rate=None):
    lines = []
    header = f"{port_path}  {BAUD} baud  block {SYNC_ADDRESS}/{SYNC_LENGTH}"
    if rate is not None:
        header += f"  {rate:4.1f} Hz"
    lines.append(header)
    lines.append(
        f"{'id':>4} {'joint':<15} {'pos':>7} {'deg':>8} {'speed':>9} "
        f"{'load':>6} {'volts':>6} {'temp':>5} {'cur':>6}  state"
    )
    volts = []
    temps = []
    for dev_id in JOINT_IDS:
        name = JOINT_NAMES[JOINT_IDS.index(dev_id)]
        block = blocks.get(dev_id)
        if block is None:
            why = f"error 0x{errors[dev_id]:02x}" if dev_id in errors else "no reply"
            lines.append(f"{dev_id:>4} {name:<15} {'-':>7} {'-':>8} {'-':>9} "
                         f"{'-':>6} {'-':>6} {'-':>5} {'-':>6}  {why}")
            continue
        servo = decode_servo(block)
        volts.append(servo["volts"])
        temps.append(servo["temp"])
        lines.append(
            f"{dev_id:>4} {name:<15} {servo['position']:>7} "
            f"{servo['position'] * 360.0 / 4096.0:>7.1f} "
            f"{servo['speed'] * SPEED_DEG_S_PER_COUNT:>9.1f} "
            f"{servo['load'] * 100.0 / 1023.0:>5.0f}% "
            f"{servo['volts']:>5.1f}V {servo['temp']:>4}C "
            f"{servo['current']:>6}  {'moving' if servo['moving'] else 'hold'}"
        )

    imu_block = blocks.get(IMU_ID)
    if imu_block is None:
        why = (
            f"error 0x{errors[IMU_ID]:02x}" if IMU_ID in errors else "no reply"
        )
        lines.append(f"{IMU_ID:>4} {'imu':<15} {'-':>7} {'-':>8} {'-':>9} "
                     f"{'-':>6} {'-':>6} {'-':>5} {'-':>6}  {why}")
    else:
        imu = decode_imu(imu_block)
        gx, gy, gz = imu["gyro"]
        roll, pitch, yaw = imu["euler"]
        lines.append(
            f"{IMU_ID:>4} {'imu':<15} seq={imu['sequence']:<3} "
            f"ready={'yes' if imu['ready'] else 'NO '}  "
            f"gyro=({gx:6.1f},{gy:6.1f},{gz:6.1f}) deg/s  "
            f"rpy=({roll:6.1f},{pitch:6.1f},{yaw:6.1f}) deg"
        )

    answers = len(blocks)
    total = len(JOINT_IDS) + 1
    footer = f"{answers}/{total} devices"
    if missing:
        footer += f"  missing {','.join(str(dev_id) for dev_id in missing)}"
    if volts:
        footer += f"  pack {min(volts):.1f}..{max(volts):.1f} V"
        footer += f"  hottest {max(temps)} C"
    lines.append(footer)
    return "\n".join(lines)


def scan(port, timeout=0.006):
    lines = [f"pinging IDs 0..253 on {port.path} ({timeout * 1000:.0f} ms each)"]
    found = [dev_id for dev_id in range(BROADCAST) if ping(port, dev_id, timeout)]
    if not found:
        lines.append(
            "no device answered — wrong port/baud, or the line is held by "
            f"agetty/robotd (`fuser -v {port.path}`)"
        )
        return "\n".join(lines)
    lines.append(f"answered: {', '.join(str(dev_id) for dev_id in found)}")
    lines.append(f"{'id':>4} {'guess':<15} {'block 56/15':<28} note")
    for dev_id in found:
        blocks, errors, missing = sync_read(port, (dev_id,), timeout=0.030)
        if dev_id == IMU_ID:
            guess = "imu"
        elif dev_id in JOINT_IDS:
            guess = JOINT_NAMES[JOINT_IDS.index(dev_id)]
        elif dev_id in (0, 1):
            guess = "factory-id?"
        else:
            guess = "unknown"
        block = blocks.get(dev_id)
        if block is None:
            detail = "no 56/15 answer"
            note = f"error 0x{errors[dev_id]:02x}" if dev_id in errors else "ping only"
        elif dev_id == IMU_ID:
            imu = decode_imu(block)
            detail = f"imu seq={imu['sequence']} ready={'yes' if imu['ready'] else 'NO'}"
            note = block.hex()
        else:
            servo = decode_servo(block)
            detail = (f"pos={servo['position']} {servo['volts']:.1f}V "
                      f"{servo['temp']}C")
            note = "servo" if dev_id in JOINT_IDS else "unknown device, servo-like block"
        lines.append(f"{dev_id:>4} {guess:<15} {detail:<28} {note}")
    return "\n".join(lines)


# ── main ─────────────────────────────────────────────────────────────────────


def configured_port():
    """`[bus] port` from the installed config, so the default matches robotd."""
    text = None
    for path in CONFIG_PATHS:
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            break
        except OSError:
            continue
    if text is None:
        return None
    in_bus = False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("["):
            in_bus = line == "[bus]"
            continue
        if in_bus and line.startswith("port"):
            _, _, value = line.partition("=")
            return value.strip().strip('"')
    return None


def candidate_ports():
    """Configured port first, then the usual nodes. `--port` bypasses this list."""
    ordered = []
    saved = configured_port()
    if saved:
        ordered.append(saved)
    ordered.extend(DEFAULT_PORTS)
    unique = []
    for path in ordered:
        if path not in unique and os.path.exists(path):
            unique.append(path)
    return unique or [saved or DEFAULT_PORTS[0]]


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", help="serial port (default: installed [bus] port)")
    parser.add_argument("--baud", type=int, default=BAUD)
    parser.add_argument("--scan", action="store_true", help="ping every ID 0..253")
    parser.add_argument("--once", action="store_true", help="one snapshot, then exit")
    parser.add_argument("--hz", type=float, default=10.0, help="refresh rate")
    parser.add_argument("--timeout-ms", type=float, default=30.0)
    parser.add_argument("--no-clear", action="store_true", help="no ANSI clear between frames")
    args = parser.parse_args(argv)

    paths = [args.port] if args.port else candidate_ports()
    port = None
    error = None
    for path in paths:
        candidate = None
        try:
            candidate = BusPort(path, args.baud)
            candidate.flush_input()  # surfaces a hung-up or dead tty before we read it
            if len(paths) > 1 and not looks_alive(candidate):
                # An unrelated node (debug UART, getty) opens fine but has no bus.
                candidate.close()
                error = BusError(f"{path}: opened but nothing answered on the bus")
                print(f"skip {path}: nothing answered", file=sys.stderr)
                continue
        except BusError as exc:
            error = exc
            if candidate is not None:
                candidate.close()
            if len(paths) > 1:
                print(f"skip {path}: {exc}", file=sys.stderr)
            continue
        port, port_path = candidate, path
        break
    if port is None:
        print(f"error: {error}", file=sys.stderr)
        return 1

    timeout = args.timeout_ms / 1000.0
    try:
        if args.scan:
            print(scan(port))
            return 0

        if args.once:
            blocks, errors, missing = read_all(port, timeout)
            print(render(blocks, errors, missing, port_path))
            return 0 if not missing else 2

        period = 1.0 / max(args.hz, 1.0)
        clear = "" if args.no_clear else "\x1b[2J\x1b[H"
        try:
            while True:
                started = time.monotonic()
                blocks, errors, missing = read_all(port, timeout)
                elapsed = max(time.monotonic() - started, 1e-6)
                sys.stdout.write(clear + render(
                    blocks, errors, missing, port_path, 1.0 / elapsed
                ) + "\n")
                sys.stdout.flush()
                time.sleep(max(0.0, period - elapsed))
        except KeyboardInterrupt:
            print("\nstopped")
            return 0
    except (BusError, OSError) as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    finally:
        port.close()

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
