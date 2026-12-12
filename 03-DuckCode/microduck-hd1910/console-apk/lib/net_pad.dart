import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart';

import 'protocol.dart';

const netPadPort = 4210;
const _magic = [0x44, 0x4B, 0x50, 0x44]; // DKPD
const _statusMagic = [0x44, 0x4B, 0x53, 0x54]; // DKST
const _full = 32767.0;

int _buttonBit(String name) {
  return switch (name) {
    'a' => 1 << 0,
    'b' => 1 << 1,
    'x' => 1 << 2,
    'y' => 1 << 3,
    'lb' => 1 << 4,
    'rb' => 1 << 5,
    'start' => 1 << 6,
    'select' => 1 << 7,
    'r3' => 1 << 13,
    _ => 0,
  };
}

/// LAN UDP pad (official DKPD v1). Stick Y is up-positive on the wire.
class NetPadLink extends ChangeNotifier {
  NetPadLink();

  final PadFrame frame = PadFrame();
  String host = '';
  int port = netPadPort;
  bool running = false;
  String message = '未发送';
  String? detail;
  String verdict = '';
  int seq = 0;
  int accepted = 0;

  RawDatagramSocket? _socket;
  Timer? _timer;
  DateTime? _started;

  Future<void> start() async {
    final ip = host.trim();
    if (ip.isEmpty) {
      message = '请先填写鸭子 IP';
      detail = '与手机同一 Wi-Fi。鸭子需 netpad.enabled = true。';
      notifyListeners();
      return;
    }
    await stop();
    try {
      _socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    } catch (error) {
      message = '无法开 UDP 口';
      detail = '$error';
      notifyListeners();
      return;
    }
    _socket!.listen(_onDatagram);
    running = true;
    _started = DateTime.now();
    seq = 0;
    message = '正在发往 $ip:$port';
    detail = 'Start 站起来；无人应答时检查鸭子 netpadd 是否在跑';
    notifyListeners();
    _timer = Timer.periodic(const Duration(milliseconds: 33), (_) => _send());
    _send();
  }

  Future<void> stop() async {
    _timer?.cancel();
    _timer = null;
    _socket?.close();
    _socket = null;
    running = false;
    frame.clear();
    message = '已停止';
    notifyListeners();
  }

  void setStick(String prefix, double x, double y) {
    frame.axes['${prefix}x'] = x.clamp(-1.0, 1.0);
    frame.axes['${prefix}y'] = y.clamp(-1.0, 1.0);
    if (running) _send();
    notifyListeners();
  }

  void setButton(String name, bool pressed) {
    if (pressed) {
      frame.buttons.add(name);
    } else {
      frame.buttons.remove(name);
    }
    if (running) _send();
    notifyListeners();
  }

  void setTrigger(String axis, bool pressed) {
    frame.axes[axis] = pressed ? 1 : 0;
    if (running) _send();
    notifyListeners();
  }

  void setHat(String axis, double value, bool pressed) {
    frame.axes[axis] = pressed ? value : 0;
    if (running) _send();
    notifyListeners();
  }

  void centerSticks() {
    frame.axes['lx'] = 0;
    frame.axes['ly'] = 0;
    frame.axes['rx'] = 0;
    frame.axes['ry'] = 0;
    if (running) _send();
    notifyListeners();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _socket?.close();
    super.dispose();
  }

  void _onDatagram(RawSocketEvent event) {
    if (event != RawSocketEvent.read) return;
    final dg = _socket?.receive();
    if (dg == null || dg.data.length < 24) return;
    if (dg.data[0] != _statusMagic[0] ||
        dg.data[1] != _statusMagic[1] ||
        dg.data[2] != _statusMagic[2] ||
        dg.data[3] != _statusMagic[3]) {
      return;
    }
    final code = dg.data[5];
    final bd = ByteData.sublistView(dg.data);
    accepted = bd.getUint32(10, Endian.little);
    verdict = switch (code) {
      1 => 'driving',
      2 => 'busy',
      _ => 'other',
    };
    message = switch (code) {
      1 => '鸭子在听 $host:$port',
      2 => '网上手柄被占用',
      _ => '收到未知回执',
    };
    detail = code == 2 ? '先停掉另一台手机或电脑上的 UDP 手柄' : 'accepted $accepted';
    notifyListeners();
  }

  void _send() {
    final socket = _socket;
    final ip = host.trim();
    if (socket == null || ip.isEmpty || !running) return;
    seq = (seq + 1) & 0xFFFFFFFF;
    final tMs = _started == null ? 0 : DateTime.now().difference(_started!).inMilliseconds;
    final packet = _encode(seq, tMs, frame);
    try {
      socket.send(packet, InternetAddress(ip), port);
    } catch (error) {
      message = '发送失败';
      detail = '$error';
      notifyListeners();
    }
  }
}

Uint8List _encode(int seq, int tMs, PadFrame frame) {
  var buttons = 0;
  for (final name in frame.buttons) {
    buttons |= _buttonBit(name);
  }
  final dx = frame.axes['dx']!.round().clamp(-1, 1);
  final dy = frame.axes['dy']!.round().clamp(-1, 1);
  if (dy < 0) buttons |= 1 << 8;
  if (dy > 0) buttons |= 1 << 9;
  if (dx < 0) buttons |= 1 << 10;
  if (dx > 0) buttons |= 1 << 11;

  int axis(double v) => (v.clamp(-1.0, 1.0) * _full).round().clamp(-32767, 32767);
  int trigger(double v) => (v.clamp(0.0, 1.0) * _full).round().clamp(0, 32767);

  final out = ByteData(28);
  out.setUint8(0, _magic[0]);
  out.setUint8(1, _magic[1]);
  out.setUint8(2, _magic[2]);
  out.setUint8(3, _magic[3]);
  out.setUint8(4, 1);
  out.setUint8(5, 0);
  out.setUint32(6, seq, Endian.little);
  out.setUint32(10, tMs, Endian.little);
  out.setInt16(14, axis(frame.axes['lx']!), Endian.little);
  out.setInt16(16, axis(-frame.axes['ly']!), Endian.little);
  out.setInt16(18, axis(frame.axes['rx']!), Endian.little);
  out.setInt16(20, axis(-frame.axes['ry']!), Endian.little);
  out.setInt16(22, trigger(frame.axes['lt']!), Endian.little);
  out.setInt16(24, trigger(frame.axes['rt']!), Endian.little);
  out.setUint16(26, buttons, Endian.little);
  return out.buffer.asUint8List();
}
