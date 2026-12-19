"""On-duck phone console: one local view of robotd, and the same web pad the desktop uses.

The page runs in the browser. This process runs on the duck, reads ``robotd`` over its
Unix socket, and never opens an SSH session. A physical gamepad still wins; that
arbitration stays inside ``remote_input``.
"""
import json
import re
import socket
import threading
import time
from pathlib import Path

from controls import ControlError, Controller, Transport
from remote_input import ActionRefused, Robot
from telemetry import Store, number


VOICE_STATUS = Path('/run/xiaozhi-bobotd/status.json')
VOICE_PHASES = ('connecting', 'listening', 'speaking')


def voice_link():
    """Whether bobo is actually on a call. The phone button uses this for its dot."""
    try:
        data = json.loads(VOICE_STATUS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    phase = data.get('phase') if isinstance(data, dict) else None
    if phase not in VOICE_PHASES:
        phase = 'idle'
    return {'phase': phase, 'connected': phase != 'idle'}


def interface_ip():
    """The address this duck would use to leave the subnet, when it has one."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(('10.255.255.255', 1))
        ip = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    if ip.startswith('127.'):
        return None
    return ip


class MobileRobot:
    def __init__(self, path='/run/robotd.sock', tof_path='/run/tofd/tof.sock'):
        self.path = path
        self.tof_path = tof_path
        self.store = Store('service', control_enabled=True)
        self.controller = Controller(self.store, socket_path=path, transport=Transport(None, path))
        self.stop = threading.Event()
        self.observer = None

    def start(self):
        import agent
        self.observer = threading.Thread(
            target=agent.run,
            args=({
                'robotd_socket': self.path,
                'tofd_socket': self.tof_path,
                'hz': 10,
                'service': True,
            }, self.store.ingest, self.stop),
            name='mobile-observer',
            daemon=True,
        )
        self.observer.start()

    def close(self):
        self.stop.set()
        self.controller.close()
        if self.observer is not None:
            self.observer.join(2)

    def _rpc(self, method, params=None):
        robot = Robot(self.path)
        try:
            return robot.request(method, params or {})
        finally:
            robot.close()

    def skills(self):
        report = self._rpc('robot.skills')
        if not isinstance(report, dict):
            raise ControlError('动作清单无效', 503)
        return {**report, 'play_dead_local': True}

    def volume(self, value=None):
        from remote_audio import NativeAudio
        audio = NativeAudio(None, initialize=False)
        if value is None:
            audio.initialize()
            status = audio.status()
            if status.get('volume') is None:
                raise ControlError(status.get('message') or '扬声器音量未读到', 503)
            return {'accepted': True, 'audio': status}
        result = audio.set_volume(value)
        return {**result, 'audio': audio.status()}

    def shutdown(self):
        try:
            self._rpc('robot.shutdown')
        except ActionRefused as exc:
            raise ControlError(str(exc), 409) from exc
        except OSError as exc:
            raise ControlError('机器人服务没有接上关机请求：' + str(exc), 503) from exc
        return {
            'accepted': True,
            'shutdown_requested': True,
            'shutdown_path': 'robot.shutdown',
            'message': '官方关机请求已接收',
        }

    def status(self):
        snap = self.store.snapshot(record=False)
        channels = snap.get('channels') or {}
        bus = snap.get('bus') or {}
        system = snap.get('system') or {}
        online = channels.get('bus', {}).get('status') == 'live' or channels.get('state', {}).get('status') == 'live'
        pad = self.controller.status(snap).get('webpad') or {}
        servos = snap.get('servos') or []
        live = [row for row in servos if row.get('status') == 'live'] if snap.get('service_sample_fresh') else []
        volts = sorted(value for row in live if (value := number(row.get('voltage_v'))) is not None)
        temps = [value for row in live if (value := number(row.get('temperature_c'))) is not None]
        imu = snap.get('imu') or {}
        ip = interface_ip()
        return {
            'online': online,
            'firmware': bus.get('build'),
            'mode': bus.get('mode'),
            'phase': bus.get('phase'),
            'timestamp': time.time(),
            'hostname': system.get('hostname') or socket.gethostname(),
            'ips': [ip] if ip else [],
            'discovery': {'ip': ip} if ip else {},
            'cpu_temp_c': system.get('cpu_temp_c'),
            'cpu_percent': system.get('cpu_percent'),
            'uptime_s': system.get('uptime_s'),
            'battery_v': volts[len(volts) // 2] if volts else None,
            'hottest_servo_c': max(temps, default=None),
            'servo_online': len(live) if snap.get('service_sample_fresh') else None,
            'servo_sample_fresh': snap.get('service_sample_fresh') is True,
            'servo_sample_age_ms': snap.get('service_sample_age_ms'),
            'servo_total': len(servos),
            'imu_ready': imu.get('ready') if online and isinstance(imu.get('ready'), bool) else None,
            'physical_gamepad': pad.get('real_connected'),
            'input_mode': pad.get('input_mode'),
            'controlled': bool(pad.get('owner') and pad.get('input_active')),
            'voice': voice_link(),
            'message': '已连接' if online else '等待机器人状态',
        }

    def status_stream(self):
        previous = None
        since = time.monotonic()
        while not self.stop.is_set():
            row = self.status()
            values = {key: value for key, value in row.items() if key != 'timestamp'}
            if values != previous:
                previous, since = values, time.monotonic()
                yield row
            elif time.monotonic() - since >= 12:
                since = time.monotonic()
                yield None
            if self.stop.wait(0.4):
                return

    def control(self, client, payload):
        if not isinstance(client, str) or not isinstance(payload, dict):
            raise ControlError('无效手柄请求', 400)
        action = payload.get('action')
        if action == 'get_volume':
            return self.volume()
        if action == 'set_volume':
            return self.volume(payload.get('volume'))
        if action == 'skills':
            return self.skills()
        if action == 'skill':
            return self._skill(client, payload)
        return self.controller.handle({**payload, 'client': client})

    def _skill(self, client, payload):
        name, seq = payload.get('skill'), payload.get('seq')
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{1,63}', name):
            raise ControlError('动作名称无效', 400)
        if type(seq) is not int or not 0 <= seq <= 2**53:
            raise ControlError('动作或序号无效', 400)
        ctrl = self.controller
        key = (client, 'input')
        with ctrl.sequences.protect(key):
            try:
                ctrl.sequences.accept(key, seq)
            except ValueError as exc:
                raise ControlError(str(exc)) from None
            with ctrl.input_lock:
                ctrl.transport.call({'action': 'connect', 'owner': client})
                result = ctrl.transport.input_channel.request({'action': 'skill', 'owner': client, 'skill': name})
        if not isinstance(result, dict) or result.get('accepted') is not True:
            raise ControlError((result or {}).get('reason') or '动作未被接受')
        return result

    def release(self, client):
        self.controller.release_owner(client)
        return {'accepted': True}
