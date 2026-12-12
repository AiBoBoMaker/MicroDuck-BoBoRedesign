import 'package:flutter/material.dart';

import 'lan_scan_sheet.dart';
import 'net_pad.dart';
import 'pad_page.dart';
import 'theme.dart';

class NetPadPage extends StatefulWidget {
  const NetPadPage({super.key, required this.link});

  final NetPadLink link;

  @override
  State<NetPadPage> createState() => _NetPadPageState();
}

class _NetPadPageState extends State<NetPadPage> {
  late final TextEditingController _host;
  late final TextEditingController _port;
  int _stickReset = 0;
  bool _wasLive = false;

  NetPadLink get link => widget.link;

  @override
  void initState() {
    super.initState();
    _host = TextEditingController(text: link.host);
    _port = TextEditingController(text: '${link.port}');
    link.addListener(_onLink);
  }

  @override
  void dispose() {
    link.removeListener(_onLink);
    _host.dispose();
    _port.dispose();
    super.dispose();
  }

  void _onLink() {
    if (!mounted) return;
    if (_wasLive && !link.running) _stickReset++;
    _wasLive = link.running;
    setState(() {});
  }

  void _reject(String name) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('$name 未发送：${link.detail ?? link.message}')),
    );
  }

  Future<void> _scan() async {
    final ip = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      backgroundColor: panel,
      builder: (_) => const LanScanSheet(),
    );
    if (ip == null || !mounted) return;
    _host.text = ip;
    link.host = ip;
    setState(() {});
  }

  Future<void> _toggle() async {
    if (link.running) {
      await link.stop();
      return;
    }
    link.host = _host.text.trim();
    link.port = int.tryParse(_port.text.trim()) ?? netPadPort;
    await link.start();
  }

  @override
  Widget build(BuildContext context) {
    final live = link.running;
    return Padding(
      padding: const EdgeInsets.fromLTRB(10, 6, 10, 8),
      child: Column(
        children: [
          _bar(live),
          const SizedBox(height: 6),
          Expanded(child: _pad(live)),
        ],
      ),
    );
  }

  Widget _bar(bool live) {
    final color = link.verdict == 'driving'
        ? accent
        : live
            ? const Color(0xFFE7C56A)
            : muted;
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 4, 4, 0),
      child: Column(
        children: [
          Row(
            children: [
              Icon(Icons.circle, size: 10, color: color),
              const SizedBox(width: 8),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(link.message, maxLines: 1, overflow: TextOverflow.ellipsis),
                    Text(
                      link.detail ?? '鸭子 robotctl configure → netpad.enabled，然后 restart padd netpadd',
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
              TextButton(onPressed: _toggle, child: Text(live ? '停止' : '开始')),
            ],
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              Expanded(
                flex: 3,
                child: TextField(
                  controller: _host,
                  enabled: !live,
                  style: const TextStyle(fontSize: 14),
                  decoration: const InputDecoration(
                    isDense: true,
                    labelText: '鸭子 IP',
                    hintText: '192.168.x.x',
                    border: OutlineInputBorder(),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              SizedBox(
                width: 72,
                child: TextField(
                  controller: _port,
                  enabled: !live,
                  keyboardType: TextInputType.number,
                  style: const TextStyle(fontSize: 14),
                  decoration: const InputDecoration(
                    isDense: true,
                    labelText: '端口',
                    border: OutlineInputBorder(),
                  ),
                ),
              ),
              TextButton(onPressed: live ? null : _scan, child: const Text('扫描')),
            ],
          ),
        ],
      ),
    );
  }

  Widget _pad(bool enabled) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: panel,
        borderRadius: BorderRadius.circular(28),
        border: Border.all(color: line),
      ),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
        child: Column(
          children: [
            Expanded(
              flex: 2,
              child: Row(
                children: [
                  Expanded(child: _cell(HoldButton(label: 'LT', caption: '长叫', enabled: enabled, onChanged: (down) => link.setTrigger('lt', down), onRejected: () => _reject('LT')))),
                  Expanded(child: _cell(HoldButton(label: 'RT', caption: '短叫', enabled: enabled, onChanged: (down) => link.setTrigger('rt', down), onRejected: () => _reject('RT')))),
                ],
              ),
            ),
            Expanded(
              flex: 2,
              child: Row(
                children: [
                  Expanded(child: _cell(HoldButton(label: 'LB', caption: '左踢', enabled: enabled, onChanged: (down) => link.setButton('lb', down), onRejected: () => _reject('LB')))),
                  Expanded(child: _cell(HoldButton(label: 'RB', caption: '右踢', enabled: enabled, onChanged: (down) => link.setButton('rb', down), onRejected: () => _reject('RB')))),
                ],
              ),
            ),
            const SizedBox(height: 8),
            Expanded(
              flex: 5,
              child: Row(
                children: [
                  Expanded(child: Stick(label: '左摇杆', reset: _stickReset, enabled: enabled, onChanged: (x, y) => link.setStick('l', x, y))),
                  Expanded(child: Stick(label: '右摇杆', reset: _stickReset, enabled: enabled, onChanged: (x, y) => link.setStick('r', x, y))),
                ],
              ),
            ),
            const SizedBox(height: 8),
            Expanded(
              flex: 5,
              child: Row(
                children: [
                  Expanded(child: _dpad(enabled)),
                  Expanded(child: _face(enabled)),
                ],
              ),
            ),
            const SizedBox(height: 8),
            SizedBox(
              height: 52,
              child: Row(
                children: [
                  Expanded(
                    child: _cell(VoiceButton(
                      enabled: enabled,
                      onPulse: (down) => link.setButton('r3', down),
                      onRejected: () => _reject('对话'),
                    )),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 8),
            SizedBox(
              height: 64,
              child: Row(
                children: [
                  Expanded(child: _cell(HoldButton(label: 'Select', caption: '短按卸力 · 按住关机', enabled: enabled, onChanged: (down) => link.setButton('select', down), onRejected: () => _reject('Select')))),
                  Expanded(child: _cell(HoldButton(label: 'Start', caption: '策略开关', enabled: enabled, onChanged: (down) => link.setButton('start', down), onRejected: () => _reject('Start')))),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.all(4),
                      child: SizedBox.expand(
                        child: OutlinedButton(
                          onPressed: enabled ? () { link.centerSticks(); setState(() => _stickReset++); } : null,
                          child: const Text('摇杆回中', style: TextStyle(fontSize: 16)),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _cell(Widget child) => Padding(padding: const EdgeInsets.all(4), child: child);

  Widget _dpad(bool enabled) {
    HoldButton key(String label, String caption, String axis, double value) => HoldButton(
          label: label,
          caption: caption,
          enabled: enabled,
          onChanged: (down) => link.setHat(axis, value, down),
          onRejected: () => _reject(label),
        );
    return _diamond(
      north: key('↑', '轮式', 'dy', -1),
      west: key('←', '动作', 'dx', -1),
      east: key('→', '舵机', 'dx', 1),
      south: key('↓', '起坐', 'dy', 1),
    );
  }

  Widget _face(bool enabled) {
    HoldButton key(String name, String caption, Color color) => HoldButton(
          label: name,
          caption: caption,
          color: color,
          foreground: const Color(0xFF14200F),
          round: true,
          enabled: enabled,
          onChanged: (down) => link.setButton(name.toLowerCase(), down),
          onRejected: () => _reject(name),
        );
    return _diamond(
      north: key('Y', '头部', const Color(0xFFE7C56A)),
      west: key('X', '翻滚', const Color(0xFF7EB6FF)),
      east: key('B', '身体', const Color(0xFFFF8D7A)),
      south: key('A', '捡物', accent),
    );
  }

  Widget _diamond({required Widget north, required Widget west, required Widget east, required Widget south}) {
    Widget slot(Widget? child) => Expanded(child: child == null ? const SizedBox.shrink() : _cell(child));
    return Column(
      children: [
        Expanded(child: Row(children: [slot(null), slot(north), slot(null)])),
        Expanded(child: Row(children: [slot(west), slot(null), slot(east)])),
        Expanded(child: Row(children: [slot(null), slot(south), slot(null)])),
      ],
    );
  }
}
