"""One SSH session, official IPC intents, kernel hotplug arbitration. No idle polling."""
import json
import math
import os
from pathlib import Path
import selectors
import socket
import sys
import time

LEGACY_NAME = 'Microduck R17 Web Xbox'
# rs / guide match padd: RightThumb and Mode toggle the bobo voice call.
BUTTONS = {'start', 'select', 'a', 'b', 'x', 'y', 'lb', 'rb', 'rs', 'guide'}
DIRECTIONS = {('dy', -1):'dpad_up', ('dy', 1):'dpad_down', ('dx', -1):'dpad_left', ('dx', 1):'dpad_right'}
BINDABLE = ('a', 'x', 'lb', 'rb', *DIRECTIONS.values())
AXES = {'lx', 'ly', 'rx', 'ry', 'lt', 'rt', 'dx', 'dy'}
# Phone "装死" holds a zero twist for the skill, then hands the legs back to Walk.
PLAY_DEAD_HOLD_MS = 5200
PLAY_DEAD_PULSE = .08
ZERO_TWIST = {'vx': 0, 'vy': 0, 'vyaw': 0}


def devices(root=Path('/sys/class/input')):
    """Called once after subscribing, then only on input hotplug events."""
    if not root.is_dir():
        raise OSError('Linux input 热插拔目录不存在')
    def bits(path):
        return sum(int(word,16) << (64*index) for index,word in enumerate(reversed(path.read_text().split())))
    result = []
    for node in sorted(root.glob('event*')):
        try:
            p = node / 'device'
            name = (p / 'name').read_text().strip()
            key, axes = bits(p / 'capabilities/key'), bits(p / 'capabilities/abs')
            if (key & ((1 << 0x130) | (1 << 0x120))) and axes & 3 == 3:
                result.append({'name': name, 'event': node.name, 'legacy_webpad': name == LEGACY_NAME})
        except FileNotFoundError:
            pass  # A node can disappear while processing its removal event.
    return result


def monitor():
    peer = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 15)
    try:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
        peer.bind((0, 1))
        peer.setblocking(False)
        return peer
    except BaseException:
        peer.close()
        raise


class ActionRefused(ValueError):
    pass


class Robot:
    def __init__(self, path):
        self.path, self.peer, self.reader, self.ident = path, None, None, 0
    def connect(self):
        if self.peer is None:
            peer = socket.socket(socket.AF_UNIX)
            try:
                peer.settimeout(.5)
                peer.connect(self.path)
                self.reader = peer.makefile('rb')
                self.peer = peer
            except BaseException:
                peer.close()
                raise
    def request(self, method, params=None):
        self.connect()
        self.ident += 1
        self.peer.sendall((json.dumps({'jsonrpc':'2.0','id':self.ident,'method':method,'params':params or {}})+'\n').encode())
        line = self.reader.readline(262145)
        if not line.endswith(b'\n') or len(line) > 262144:
            raise OSError('robotd IPC 已断开或响应无效')
        row = json.loads(line)
        if row.get('id') != self.ident:
            raise ValueError('robotd 回执编号不一致')
        if row.get('error'):
            error=row['error']
            raise ActionRefused(error.get('message',str(error)) if isinstance(error,dict) else str(error))
        result = row.get('result')
        if isinstance(result, dict) and result.get('accepted') is False:
            raise ActionRefused(result.get('reason') or 'robotd 拒绝动作')
        return result
    def notify(self, calls):
        if not calls:
            return
        self.connect()
        self.peer.sendall(b''.join((json.dumps({'jsonrpc':'2.0','method':method,'params':params})+'\n').encode() for method, params in calls))
    def close(self):
        if self.peer:
            self.peer.close()
        if self.reader:
            self.reader.close()
        self.peer = self.reader = None


class Input:
    def __init__(self, robot, clock=time.monotonic):
        self.robot, self.clock = robot, clock
        self.real, self.owner, self.deadline, self.failure = [], None, None, None
        self.events = lambda: None
        self.event_epoch = 0
        self.reset()
    def reset(self):
        self.roam_session = None
        self.previous, self.mode = set(), 'drive'
        self.prev_lt = self.prev_rt = 0
        self.select_at, self.shutdown_sent = None, False
        self.bindings = None
        self.still_until = 0.
        self.local_pulse_at = None
    def status(self, accepted=True, reason=None):
        return {'accepted':accepted,'available':self.failure is None,'real_connected':bool(self.real),
                'real_devices':self.real,'owner':self.owner,'input_mode':self.mode,
                'input_active':self.owner is not None and (self.deadline is not None or self.local_pulse_at is not None),
                'interface':'official robotd IPC','event_authoritative':True,
                **({'reason':reason or self.failure} if reason or self.failure else {})}
    def release(self, takeover=False):
        # Clear only this session's continuous intent. Never fabricate Select's
        # release, relax, shutdown, HOME or policy-disable on disappearance.
        if self.owner:
            calls = []
            if self.mode == 'body':
                calls.append(('robot.pose', {'active':False}))
            if self.mode == 'roam':
                calls.append(('robot.roam', {'op':'stop', 'session':self.roam_session}))
            elif self.mode == 'singer':
                if not takeover:
                    calls = self.singer_calls(0, 0, 0, 0)
            elif not takeover:
                calls += [('robot.move', {'vx':0,'vy':0,'vyaw':0}), ('robot.mouth', {'open':0})]
                if self.prev_lt >= .3:
                    calls.append(('robot.sound', {'tag':'wheee','hold':False}))
            try:
                self.robot.notify(calls)
            except (OSError, ValueError):
                self.robot.close()
        self.owner, self.deadline = None, None
        self.reset()
    def hotplug(self, current):
        changed = current != self.real
        if changed:self.event_epoch += 1
        self.real = current
        if current:
            self.release(takeover=True)
        return changed
    def expired(self):
        if self.deadline is not None and self.clock() >= self.deadline:
            if self.local_pulse_at is not None:
                self.deadline = None
                calls = [('robot.mouth', {'open':0})]
                if self.prev_lt >= .3:
                    calls.append(('robot.sound', {'tag':'wheee','hold':False}))
                self.prev_lt = self.prev_rt = 0
                try:
                    self.robot.notify(calls)
                except (OSError, ValueError):
                    self.robot.close()
                    self.owner = None
                    self.reset()
                return True
            self.release()
            return True
        return False
    def play_dead(self, owner):
        epoch = self.event_epoch
        # robotd samples the twist on its control tick. Prime a zero before the skill.
        self.robot.request('robot.move', ZERO_TWIST)
        primed_at = self.clock()
        time.sleep(.04)
        self.events()
        if self.failure or self.real or self.event_epoch != epoch:
            raise ActionRefused(self.failure or '实体手柄已接管')
        self.robot.request('robot.do', {'skill':'play_dead'})
        now = self.clock()
        self.owner, self.deadline = owner, None
        self.still_until = now + PLAY_DEAD_HOLD_MS / 1000
        self.local_pulse_at = primed_at + PLAY_DEAD_PULSE
        return {**self.status(), 'play_dead_hold_ms':PLAY_DEAD_HOLD_MS, 'play_dead_local':True}
    def advance_play_dead(self):
        due = self.local_pulse_at
        now = self.clock()
        if due is None or now < min(due, self.still_until):
            return None
        reason = None
        if now - (due - PLAY_DEAD_PULSE) >= .3:
            reason = '装死零速输入超时，动作未重发'
        elif now < self.still_until:
            try:
                self.robot.notify([('robot.move', ZERO_TWIST)])
                self.local_pulse_at = now + PLAY_DEAD_PULSE
                return None
            except (OSError, ValueError) as exc:
                self.robot.close()
                self.owner, self.deadline = None, None
                self.reset()
                return self.status(False, '装死输入中断：'+str(exc))
        self.still_until, self.local_pulse_at = 0., None
        if self.deadline is None:
            self.owner = None
        return self.status(reason is None, reason)
    @staticmethod
    def singer_calls(pitch, yaw, roll, opening):
        return [('robot.head', {'neck_pitch':0, 'head_pitch':pitch,
                                'head_yaw':yaw, 'head_roll':roll}),
                ('robot.mouth', {'open':opening})]

    def sing(self, owner, pose, settings):
        limits = {'pitch':(-.22,.22), 'yaw':(-.14,.14), 'roll':(-.10,.10), 'open':(0,.85)}
        if not isinstance(pose,dict) or set(pose) != set(limits):
            return self.status(False, '弹唱参数无效')
        for key, (low, high) in limits.items():
            value = pose[key]
            if type(value) not in (float,int) or not math.isfinite(value) or not low <= value <= high:
                return self.status(False, '弹唱幅度超限')
        mouth = settings.get('mouth_percent',100)
        if type(mouth) not in (float,int) or not 0 <= mouth <= 100:
            return self.status(False, '嘴巴幅度无效')
        self.events()
        if self.real or self.failure:
            return self.status(False, self.failure or '实体手柄已接管')
        if self.owner and (self.owner != owner or self.mode != 'singer'):
            if self.deadline is not None or self.local_pulse_at is not None:
                return self.status(False, '其他输入正在控制鸭子')
            self.reset()
        self.mode, self.owner = 'singer', owner
        self.deadline = self.clock() + .6
        self.robot.notify(self.singer_calls(pose['pitch'], pose['yaw'], pose['roll'],
                                            pose['open'] * mouth / 100))
        return self.status()

    def frame(self, data):
        if not isinstance(data,dict) or set(data) != {'axes','buttons'}:
            raise ValueError('手柄帧字段无效')
        axes, buttons = data['axes'], data['buttons']
        if not isinstance(axes,dict) or set(axes) != AXES:
            raise ValueError('摇杆字段无效')
        for key, value in axes.items():
            lower = 0 if key in ('lt','rt') else -1
            if type(value) not in (int,float) or not math.isfinite(value) or not lower <= value <= 1:
                raise ValueError('摇杆值无效')
            if key in ('dx','dy') and value not in (-1,0,1):
                raise ValueError('方向键值无效')
        if not isinstance(buttons,list) or len(buttons) != len(set(buttons)) or not set(buttons) <= BUTTONS:
            raise ValueError('按键字段无效')
        return axes, set(buttons)
    def roam(self, owner, op):
        self.events()
        if self.failure:
            return self.status(False, self.failure)
        if op == 'start':
            if self.robot.request('robot.policies').get('sitting') is True:
                return self.status(False, '鸭子正在坐下，请先起立并站稳')
            if (self.owner not in (None, owner) or self.mode != 'drive'
                    or self.deadline is not None or self.local_pulse_at is not None):
                return self.status(False, '请先退出其他控制模式并松开手柄')
            self.roam_session = int.from_bytes(os.urandom(8), 'big') or 1
            self.mode, self.owner = 'roam', owner
        elif (op != 'pulse' or self.mode != 'roam' or self.owner != owner
                or self.deadline is None or self.clock() >= self.deadline):
            return self.status(False, '自由溜达已结束，请重新开启')
        self.deadline = self.clock() + .4
        result = self.robot.request('robot.roam', {'op':op, 'session':self.roam_session})
        self.events()
        if self.failure or self.owner != owner or self.expired():
            return self.status(False, '自由溜达已中断')
        if not isinstance(result, dict) or not result.get('phase'):
            self.release()
            return self.status(False, '请更新支持自由溜达的 robotd')
        return dict(self.status(), roam_phase=result['phase'])

    def mapping(self, change):
        if not isinstance(change, dict) or set(change) not in (set(), {'button','skill'}):
            raise ValueError('按键设置无效')
        rows = self.robot.request('pad.bindings')['bindings']
        policies = self.robot.request('robot.policies')
        builtins = self.robot.request('robot.skills').get('built_in', [])
        skills = list(dict.fromkeys([*builtins, *policies.get('skills', [])]))
        if change:
            key, skill = change['button'], change['skill']
            if key not in BINDABLE or not any(row['button'] == key for row in rows):
                return self.status(False, '当前固件不支持这个按键')
            if skill is not None and skill not in skills:
                return self.status(False, '请从当前鸭子的可用动作中选择')
            if self.mode != 'drive' or self.deadline is not None or self.local_pulse_at is not None:
                return self.status(False, '请先退出其他模式并松开按键')
            bus = self.robot.request('robot.busStatus')
            if bus.get('mode') != 'motion':
                return self.status(False, '请先切到运行模式')
            args = {'button':key}
            if skill is not None:
                args['skill'] = skill
            self.robot.request('pad.bind', args)
            self.bindings = None
            rows = self.robot.request('pad.bindings')['bindings']
            saved = next((row for row in rows if row['button'] == key), None)
            if not saved or (saved['overridden'] if skill is None else saved['skill'] != skill):
                return self.status(False, '保存后回读不一致，请刷新')
        return dict(self.status(), mapping={'bindings':rows,'skills':skills})

    def command(self, request):
        if not isinstance(request,dict):
            raise ValueError('输入命令无效')
        allowed = {'action','owner','skill'} if request.get('action') == 'skill' else {'action','owner','frame','context'}
        if set(request) - allowed:
            raise ValueError('输入命令无效')
        owner, action = request.get('owner'), request.get('action')
        if action == 'reset' and set(request)=={'action'}:
            self.release(takeover=bool(self.real))
            self.robot.close()
            return self.status()
        if not isinstance(owner,str) or not 8 <= len(owner) <= 80:
            raise ValueError('输入来源无效')
        if action == 'close':
            if owner == self.owner:
                self.release(takeover=bool(self.real))
            return self.status()
        if action == 'skill':
            if set(request) != {'action','owner','skill'} or not isinstance(request['skill'], str):
                raise ValueError('动作请求无效')
            self.events()
            if (self.failure or self.real or self.owner not in (None, owner)
                    or self.deadline is not None or self.local_pulse_at is not None):
                return self.status(False, self.failure or '手柄正在控制，请先松开输入')
            if request['skill'] == 'play_dead':
                return self.play_dead(owner)
            epoch = self.event_epoch
            report = self.robot.request('robot.skills')
            available = {row.get('name') for row in report.get('skills', []) if isinstance(row, dict)}
            available.update(name for name in report.get('built_in', []) if isinstance(name, str))
            for row in report.get('expressions', []):
                if isinstance(row, dict):
                    available.update(name for name in (row.get('skill'), row.get('silent_skill')) if isinstance(name, str))
            if request['skill'] not in available:
                return self.status(False, '当前固件未提供此动作')
            self.events()
            if self.failure or self.real or self.event_epoch != epoch:
                return self.status(False, self.failure or '实体手柄已接管')
            self.robot.request('robot.do', {'skill':request['skill']})
            return self.status()
        if action != 'state':
            raise ValueError('输入命令无效')
        frame = request.get('frame')
        if isinstance(frame, dict) and set(frame) == {'mapping'}:
            return self.mapping(frame['mapping'])
        if isinstance(frame, dict) and set(frame) == {'roam'}:
            return self.roam(owner, frame['roam'])
        if isinstance(frame, dict) and set(frame) == {'singer'}:
            return self.sing(owner, frame['singer'], (request.get('context') or {}).get('settings') or {})
        if self.mode == 'singer' and self.owner == owner:
            return self.status(False, '请先结束弹唱')
        axes, buttons = self.frame(frame)
        if self.mode == 'roam':
            self.release()
        self.events()
        if self.failure or self.real:
            return self.status(False, self.failure or '实体手柄已接管；网页输入已丢弃')
        if self.owner is not None and self.owner != owner:
            idle = self.deadline is None and self.local_pulse_at is None
            if idle:
                # A refreshed page gets a new id. The old one is not driving.
                self.release()
            elif not any(axes.values()) and buttons <= {'rs', 'guide'}:
                # Voice is one edge, not the sticks. Do not take the other page's pad.
                if buttons & {'rs', 'guide'}:
                    self.robot.request('robot.voice')
                return self.status()
            else:
                return self.status(False, '另一网页正在控制；等待其释放输入')
        self.owner = owner
        event_epoch = self.event_epoch
        active = bool(buttons) or any(axes.values())
        if buttons or any(value for key, value in axes.items() if key not in ('lt', 'rt')):
            self.still_until = 0.
            self.local_pulse_at = None
        self.deadline = self.clock() + .6 if active else None
        context = request.get('context') or {}
        settings = context.get('settings') or {}
        head = settings.get('head_rad', 2.5)
        mouth = settings.get('mouth_percent', 100)
        if head not in (.5,1,2.5) or type(mouth) not in (int,float) or not math.isfinite(mouth) or not 0 <= mouth <= 100:
            raise ValueError('头部或嘴巴幅度无效')
        down = buttons - self.previous
        calls = []
        def intent(method, params=None):
            self.events()
            if self.real or self.failure or event_epoch != self.event_epoch:
                raise ValueError(self.failure or '实体手柄已接管；网页输入已丢弃')
            result=self.robot.request(method,params)
            self.events()
            if self.real or self.failure or event_epoch != self.event_epoch:
                raise ValueError(self.failure or '实体手柄已接管；网页后续输入已丢弃')
            return result
        if 'start' in down:
            # An explicit button action may read status once; no background probe.
            try:
                bus = intent('robot.busStatus')
                homed = bus.get('homed') is True
                action = 'robot.enable toggle' if homed else 'robot.init'
                print(f'webpad Start: homed={homed} mode={bus.get("mode")} phase={bus.get("phase")} policy_enabled={bus.get("policy_enabled")} -> {action}', file=sys.stderr, flush=True)
                result = intent('robot.enable', {'on':False,'toggle':True}) if homed else intent('robot.init')
                print('webpad Start reply: '+json.dumps(result, ensure_ascii=False, default=str), file=sys.stderr, flush=True)
            except Exception as exc:
                print(f'webpad Start failed: {exc}', file=sys.stderr, flush=True)
                raise
        # Same edge as padd's RightThumb / Mode → robot.voice (BoBo chat).
        if down & {'rs', 'guide'}:
            try:
                result = intent('robot.voice')
                print('webpad R3/Guide voice: '+json.dumps(result, ensure_ascii=False, default=str), file=sys.stderr, flush=True)
            except Exception as exc:
                print(f'webpad R3/Guide voice failed: {exc}', file=sys.stderr, flush=True)
                raise
        old_mode = self.mode
        if 'y' in down:
            self.mode = 'drive' if self.mode == 'head' else 'head'
        if 'b' in down:
            self.mode = 'drive' if self.mode == 'body' else 'body'
        if old_mode == 'body' and self.mode != 'body':
            calls.append(('robot.pose', {'active':False}))
        if 'select' in down:
            self.select_at, self.shutdown_sent = self.clock(), False
        if 'select' in buttons and self.select_at is not None and not self.shutdown_sent and self.clock()-self.select_at >= 2:
            intent('robot.shutdown')
            self.shutdown_sent = True
        if 'select' in self.previous and 'select' not in buttons:
            if self.select_at is not None and not self.shutdown_sent:
                intent('robot.relax')
            self.select_at = None
        directions = {name for (axis, value), name in DIRECTIONS.items() if axes[axis] == value}
        pressed = (buttons | directions) - self.previous
        if pressed.intersection(BINDABLE):
            # Resolve every new press against the duck, not a previous browser session.
            report = intent('pad.bindings')
            self.bindings = {row['button']:row['skill'] for row in report['bindings']}
        bindings = self.bindings or {}
        for key in BINDABLE:
            if key in pressed and bindings.get(key):
                intent('robot.do', {'skill':bindings[key]})
        if 'x' in buttons and 'x' not in down and bindings.get('x') == 'roulade':
            calls.append(('robot.do', {'skill':bindings['x']}))
        def stick(key):
            value = axes[key]
            return 0 if abs(value) < .1 else value
        lx, ly, rx, ry = stick('lx'), -stick('ly'), stick('rx'), -stick('ry')
        if self.mode == 'drive':
            calls.append(('robot.move', {'vx':ly*.3,'vy':-lx*.3,'vyaw':-rx*1.5}))
        else:
            calls.append(('robot.move', {'vx':0,'vy':0,'vyaw':0}))
            if self.mode == 'head':
                calls.append(('robot.head', {'neck_pitch':ry*head,'head_pitch':-ly*head,'head_yaw':-lx*head,'head_roll':rx*head}))
            else:
                calls.append(('robot.pose', {'z':ly*(.010 if ly >= 0 else .025),'pitch':ry*.2618,'roll':rx*.2618,'active':True}))
        lt, rt = axes['lt'], axes['rt']
        calls.append(('robot.mouth', {'open':max(lt,rt)*mouth/100}))
        if rt >= .3 and self.prev_rt < .3:
            calls.append(('robot.sound', {'tag':'chirp'}))
        if lt >= .3 or self.prev_lt >= .3:
            calls.append(('robot.sound', {'tag':'wheee','hold':lt >= .3}))
        self.events()
        if self.real or self.failure or event_epoch != self.event_epoch:
            return self.status(False,self.failure or '实体手柄已接管；网页输入已丢弃')
        if self.deadline is not None and self.clock() >= self.deadline:
            self.release()
            return self.status(False,'输入已过期，未补发；请重新操作')
        self.robot.notify(calls)
        self.previous = buttons | directions
        self.prev_lt, self.prev_rt = lt, rt
        return self.status()


def run(path):
    def output(row):
        print(json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
    control, peer = Input(Robot(path)), None
    selector, pending = selectors.DefaultSelector(), bytearray()
    try:
        peer = monitor()  # Subscribe before the initial snapshot; close the discovery gap.
        selector.register(peer, selectors.EVENT_READ, 'hotplug')
        selector.register(sys.stdin.buffer, selectors.EVENT_READ, 'input')
        control.hotplug(devices())
        output({'event':'status','payload':control.status()})
        def drain_events():
            # Drain delivered events only. Sysfs is read solely after an actual
            # kernel input notification; there is no periodic device discovery.
            changed = False
            try:
                while True:
                    event = peer.recv(65536)
                    if len(event) == 65536:
                        raise OSError('热插拔事件被截断')
                    fields = dict(part.split(b'=',1) for part in event.split(b'\0') if b'=' in part)
                    if fields.get(b'SUBSYSTEM') == b'input' and fields.get(b'ACTION') in (b'add',b'remove',b'change'):
                        changed = True
            except BlockingIOError:
                pass
            except OSError as exc:
                control.failure='输入事件监听失败：'+str(exc)
                control.release(takeover=bool(control.real))
                output({'event':'status','payload':control.status(False)})
                raise
            if changed:
                control.event_epoch += 1
                current=devices()
                if not control.hotplug(current):control.release(takeover=bool(current))
                output({'event':'status','payload':control.status()})
        control.events=drain_events
        while True:
            now = control.clock()
            waits = []
            if control.deadline is not None:
                waits.append(control.deadline - now)
            if control.local_pulse_at is not None:
                waits.append(min(control.local_pulse_at, control.still_until) - now)
            timeout = None if not waits else max(0, min(waits))
            events = selector.select(timeout)
            # Process every pending kernel notification before any web command.
            drain_events()
            update = control.advance_play_dead()
            if update is not None:
                output({'event':'status','payload':update})
            if control.expired():
                output({'event':'status','payload':control.status(reason='输入租期已结束；旧动作已清除')})
            if not any(key.data == 'input' for key, _ in events):
                continue
            chunk = os.read(sys.stdin.fileno(),65536)
            if not chunk:
                break
            pending.extend(chunk)
            if len(pending) > 65536:
                raise ValueError('网页输入积压过多，已丢弃')
            while b'\n' in pending:
                line, _, pending = pending.partition(b'\n')
                row = json.loads(line)
                ident = row.get('id')
                try:
                    result = control.command(row.get('command'))
                except ActionRefused as exc:
                    control.release(takeover=bool(control.real))
                    result = control.status(False,str(exc))
                except (OSError,ValueError,TypeError,KeyError) as exc:
                    control.release(takeover=bool(control.real))
                    control.robot.close()
                    result = control.status(False,str(exc))
                output({'id':ident,'result':result})
    except (OSError,ValueError) as exc:
        control.failure = '输入事件监听失败，网页输入暂停：'+str(exc)
        control.release(takeover=bool(control.real))
        output({'event':'status','payload':control.status(False)})
    finally:
        control.release(takeover=bool(control.real))
        control.robot.close()
        selector.close()
        if peer:
            peer.close()


if __name__ == '__main__':
    run(sys.argv[1])
