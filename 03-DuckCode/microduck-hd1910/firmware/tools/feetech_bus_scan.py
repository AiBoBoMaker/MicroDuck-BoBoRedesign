#!/usr/bin/env python3
"""Windows window: ask every Feetech ID through the USB debug board.

Ping IDs 0..253, then read the status block of each ID that answers.
Nothing here writes a register, so a servo cannot move or change ID.

Double-click 飞特舵机检测.exe next to this file. Rebuild that program with:

    pyinstaller --noconsole --onefile --noupx --clean --name 飞特舵机检测 feetech_bus_scan.py
"""

import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

import serial
from serial.tools import list_ports

BAUD = 1_000_000
PING = 1
READ = 2
BROADCAST = 254
STATUS_ADDRESS = 56
STATUS_LENGTH = 15
PING_TIMEOUT = 0.02
READ_TIMEOUT = 0.04

# Same order and names as the console joint list, plus the trunk IMU.
JOINTS = (
    (20, "左髋旋转"),
    (21, "左髋侧摆"),
    (22, "左髋俯仰"),
    (23, "左膝"),
    (24, "左踝"),
    (30, "颈部俯仰"),
    (31, "头部俯仰"),
    (32, "头部转向"),
    (33, "头部侧倾"),
    (34, "嘴巴"),
    (10, "右髋旋转"),
    (11, "右髋侧摆"),
    (12, "右髋俯仰"),
    (13, "右膝"),
    (14, "右踝"),
    (200, "姿态板"),
)
JOINT_NAME = dict(JOINTS)


def packet(dev_id, instruction, params=b""):
    body = bytes((dev_id, len(params) + 2, instruction)) + params
    return b"\xff\xff" + body + bytes((~sum(body) & 0xFF,))


def take_status(buf):
    """Pull one checksum-valid frame out of buf. Echoes use the same layout."""
    start = 0
    while True:
        if len(buf) - start < 6:
            return None, start
        if buf[start : start + 2] != b"\xff\xff":
            start += 1
            continue
        dev_id, length = buf[start + 2], buf[start + 3]
        if dev_id >= BROADCAST or length < 2:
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


def transact(ser, dev_id, instruction, params, timeout):
    ser.reset_input_buffer()
    ser.write(packet(dev_id, instruction, params))
    ser.flush()
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        buf += ser.read(128)
        while True:
            status, drop = take_status(buf)
            del buf[:drop]
            if status is None:
                break
            sid, error, data = status
            if sid != dev_id:
                continue
            if error == instruction and data == params:
                continue
            return error, data
    return None


def u16(block, offset):
    return block[offset] | (block[offset + 1] << 8)


def signed_magnitude(raw, sign_bit):
    sign = 1 << sign_bit
    magnitude = raw & (sign - 1)
    return -magnitude if raw & sign else magnitude


def decode_servo(block):
    return {
        "position": signed_magnitude(u16(block, 0), 15),
        "volts": block[6] * 0.1,
        "temp": block[7],
    }


def device_name(dev_id):
    if dev_id in JOINT_NAME:
        return JOINT_NAME[dev_id]
    if dev_id in (0, 1):
        return "出厂编号"
    return "未知设备"


def make_row(dev_id, reply):
    if dev_id == 200:
        return imu_row(reply)
    position, volts, temp, result = "—", "—", "—", "有回应"
    if reply is not None:
        error, data = reply
        if not error and len(data) >= 8:
            servo = decode_servo(data)
            position = str(servo["position"])
            volts = f"{servo['volts']:.1f} V"
            temp = f"{servo['temp']} °C"
            result = "正常"
        elif error:
            result = f"有回应，错误 0x{error:02x}"
    return (str(dev_id), device_name(dev_id), position, volts, temp, result)


def imu_row(reply):
    """ID 200 is the trunk board, not a joint. Don't show its bytes as volts."""
    blank = ("200", "姿态板", "—", "—", "—", "有回应")
    if reply is None:
        return blank
    error, data = reply
    if error:
        return ("200", "姿态板", "—", "—", "—", f"有回应，错误 0x{error:02x}")
    if len(data) < 14:
        return blank
    ready = (data[13] & 0x07) == 0
    result = "正常" if ready else "有回应，姿态未就绪"
    return ("200", "姿态板", f"序号 {data[12]}", "—", "—", result)


def explain_open_error(exc):
    text = str(exc)
    if any(token in text for token in ("Access is denied", "PermissionError", "拒绝访问")):
        return "这个端口被占用了。先关掉飞特 FD 调试软件，再点重新检测。"
    if any(token in text for token in ("FileNotFound", "找不到", "could not open")):
        return "这个端口已经不在了。舵机板重新插上后点刷新。"
    return f"打不开端口：{exc}"


def port_rank(info):
    blob = f"{info.description} {info.hwid}".lower()
    if "bthenum" in blob or "蓝牙" in info.description:
        return 9
    if "acpi" in blob or "pnp0501" in blob:
        return 8
    if "2f5d" in blob:
        return 0
    if any(token in blob for token in ("ch340", "ch343", "ch910", "cp210", "ftdi", "usb")):
        return 1
    return 5


def looks_like_debug_board(info):
    return port_rank(info) <= 1


def port_label(info):
    description = info.description.replace(f"({info.device})", "").strip()
    return f"{info.device}  {description}" if description else info.device


def scan_bus(port_name, baud, stop, on_progress):
    rows = []
    found = []
    started = time.monotonic()
    ser = serial.Serial(port_name, baud, timeout=0.004, write_timeout=0.2)
    try:
        for dev_id in range(BROADCAST):
            if stop.is_set():
                break
            if transact(ser, dev_id, PING, b"", PING_TIMEOUT) is not None:
                reply = transact(
                    ser,
                    dev_id,
                    READ,
                    bytes((STATUS_ADDRESS, STATUS_LENGTH)),
                    READ_TIMEOUT,
                )
                rows.append(make_row(dev_id, reply))
                found.append(dev_id)
            on_progress(dev_id + 1, len(found))
    finally:
        ser.close()
    return rows, found, time.monotonic() - started


def summary_text(port_name, baud, found, elapsed, cancelled):
    head = f"{port_name}  ·  {baud}  ·  发现 {len(found)} 个  ·  {elapsed:.1f} 秒"
    if cancelled:
        head = "已停止。 " + head
    answered = set(found)
    if not any(dev_id in answered for dev_id, _name in JOINTS):
        if not found and not cancelled:
            return head + "\n没有设备回应。确认舵机已另接电源、和舵机板共地，并且开关拨在 TTL。"
        return head
    missing = [f"{name} {dev_id}" for dev_id, name in JOINTS if dev_id not in answered]
    if not missing:
        return head + "\n15 个关节和姿态板都有回应。"
    return head + "\n没有回应： " + "、".join(missing)


def self_check():
    ping = packet(1, PING)
    assert ping.hex() == "ffff010201fb", ping.hex()
    status = bytes.fromhex("ffff010200fc")
    assert sum(status[2:]) & 0xFF == 0xFF
    buf = bytearray(ping + status)
    echo, drop = take_status(buf)
    assert echo == (1, PING, b"") and drop == len(ping)
    del buf[:drop]
    reply, drop = take_status(buf)
    assert reply == (1, 0, b"") and drop == len(status)
    block = bytes([0x00, 0x08, 0, 0, 0, 0, 74, 31]) + bytes(7)
    servo = decode_servo(block)
    assert servo["position"] == 2048 and servo["volts"] == 7.4 and servo["temp"] == 31
    assert make_row(20, (0, block))[5] == "正常"
    assert make_row(200, None)[5] == "有回应"
    assert device_name(20) == "左髋旋转" and device_name(1) == "出厂编号"
    print("self-check ok")


def enable_dpi():
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class App:
    def __init__(self, root):
        self.root = root
        self.queue = queue.Queue()
        self.stop = threading.Event()
        self.worker = None
        self.running = False
        self.ports = []
        root.title("飞特总线舵机检测")
        root.geometry("860x560")
        root.minsize(720, 460)
        self._build()
        self.refresh_ports()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Body.TLabel", font=("Microsoft YaHei UI", 10))
        style.configure("Summary.TLabel", font=("Microsoft YaHei UI", 11))
        style.configure("Treeview", font=("Microsoft YaHei UI", 10), rowheight=26)
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 10))

        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="飞特总线舵机检测", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="用 USB 舵机板询问编号 0 到 253。只看谁有回应，不会让舵机转动。",
            style="Body.TLabel",
        ).pack(anchor="w", pady=(4, 12))

        bar = ttk.Frame(outer)
        bar.pack(fill="x")
        ttk.Label(bar, text="端口", style="Body.TLabel").pack(side="left")
        self.port = tk.StringVar()
        self.combo = ttk.Combobox(bar, textvariable=self.port, state="readonly", width=42)
        self.combo.pack(side="left", padx=(8, 8))
        self.refresh_btn = ttk.Button(bar, text="刷新", command=self.refresh_ports)
        self.refresh_btn.pack(side="left")
        ttk.Label(bar, text="波特率", style="Body.TLabel").pack(side="left", padx=(16, 0))
        self.baud = tk.StringVar(value=str(BAUD))
        self.baud_box = ttk.Combobox(
            bar,
            textvariable=self.baud,
            values=("1000000", "500000", "115200"),
            state="readonly",
            width=10,
        )
        self.baud_box.pack(side="left", padx=(8, 8))
        self.action_btn = ttk.Button(bar, text="开始检测", command=self.toggle)
        self.action_btn.pack(side="right")

        self.progress = ttk.Progressbar(outer, maximum=BROADCAST, mode="determinate")
        self.progress.pack(fill="x", pady=(12, 8))
        self.summary = tk.StringVar(value="选择舵机板的端口后开始检测。")
        ttk.Label(outer, textvariable=self.summary, style="Summary.TLabel", justify="left").pack(
            anchor="w", pady=(0, 8)
        )

        table = ttk.Frame(outer)
        table.pack(fill="both", expand=True)
        columns = ("id", "name", "position", "volts", "temp", "result")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", selectmode="browse")
        headings = ("编号", "对应", "位置", "电压", "温度", "结果")
        widths = (70, 120, 90, 90, 80, 180)
        for column, heading, width in zip(columns, headings, widths):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, anchor="w", stretch=column == "result")
        self.tree.tag_configure("ok", background="#f4faf4")
        self.tree.tag_configure("bad", background="#fdf3f3")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def refresh_ports(self):
        previous = self.port.get()
        self.ports = sorted(list_ports.comports(), key=port_rank)
        labels = [port_label(info) for info in self.ports]
        self.combo["values"] = labels
        if previous in labels:
            self.port.set(previous)
        elif labels:
            self.port.set(labels[0])
        else:
            self.port.set("")
            self.summary.set("没有找到串口。把舵机板的 USB 插上，然后点刷新。")

    def selected_port(self):
        label = self.port.get()
        for info in self.ports:
            if port_label(info) == label:
                return info
        return None

    def toggle(self):
        if self.running:
            self.stop.set()
            self.action_btn.configure(text="正在停止…", state="disabled")
            return
        self.start_scan()

    def start_scan(self):
        info = self.selected_port()
        if info is None:
            self.summary.set("没有找到串口。把舵机板的 USB 插上，然后点刷新。")
            return
        try:
            baud = int(self.baud.get())
        except ValueError:
            self.summary.set("波特率不是数字。")
            return
        self.stop = threading.Event()
        self.running = True
        self.progress.configure(value=0, maximum=BROADCAST)
        self.summary.set(f"正在检测 {info.device} …")
        self.root.title("飞特总线舵机检测")
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._set_busy(True)
        self.worker = threading.Thread(
            target=self._scan, args=(info.device, baud), daemon=True
        )
        self.worker.start()
        self.root.after(50, self.poll)

    def _scan(self, port_name, baud):
        try:
            rows, found, elapsed = scan_bus(port_name, baud, self.stop, self._progress)
        except Exception as exc:
            self.queue.put(("error", explain_open_error(exc)))
            return
        text = summary_text(port_name, baud, found, elapsed, self.stop.is_set())
        self.queue.put(("done", rows, text, len(found)))

    def _progress(self, done, found):
        self.queue.put(("progress", done, found))

    def poll(self):
        while True:
            try:
                message = self.queue.get_nowait()
            except queue.Empty:
                break
            kind = message[0]
            if kind == "progress":
                _kind, done, found = message
                self.progress.configure(value=done)
                self.summary.set(f"正在检测…  已询问 {done} / {BROADCAST}，已发现 {found} 个")
            elif kind == "done":
                _kind, rows, text, count = message
                self._show_rows(rows)
                self.summary.set(text)
                self.progress.configure(value=BROADCAST)
                self.root.title(f"飞特总线舵机检测 — 发现 {count} 个")
                self._finish()
            elif kind == "error":
                self.summary.set(message[1])
                self._finish()
        if self.running:
            self.root.after(50, self.poll)

    def _show_rows(self, rows):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for row in rows:
            result = row[5]
            tag = "ok" if result == "正常" else "bad" if "错误" in result else ""
            self.tree.insert("", "end", values=row, tags=(tag,) if tag else ())

    def _finish(self):
        self.running = False
        self._set_busy(False)
        self.action_btn.configure(text="重新检测", state="normal")

    def _set_busy(self, busy):
        state = "disabled" if busy else "readonly"
        self.combo.configure(state=state)
        self.baud_box.configure(state=state)
        self.refresh_btn.configure(state="disabled" if busy else "normal")
        self.action_btn.configure(
            text="停止检测" if busy else "重新检测",
            state="normal",
        )

    def close(self):
        self.stop.set()
        self.root.destroy()

    def auto_start(self):
        info = self.selected_port()
        if info is not None and looks_like_debug_board(info):
            self.start_scan()
        elif info is None:
            self.summary.set("没有找到串口。把舵机板的 USB 插上，然后点刷新。")
        else:
            self.summary.set("没有认出 USB 舵机板。插上调试板后点刷新，或选中端口后再点开始检测。")


def main():
    enable_dpi()
    root = tk.Tk()
    app = App(root)
    if "--smoke" in sys.argv:
        root.after(300, root.destroy)
    else:
        root.after(200, app.auto_start)
    root.mainloop()


if __name__ == "__main__":
    if "--self-check" in sys.argv:
        self_check()
    else:
        main()
