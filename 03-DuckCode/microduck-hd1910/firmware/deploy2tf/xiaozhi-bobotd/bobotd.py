#!/usr/bin/env python3
"""Duck-side py-xiaozhi daemon.

R3 / Guide still go to robotd (`robot.voice`). robotd writes `toggle\\n` to
`/run/xiaozhi-bobotd/control.sock`. This process owns the Xiaozhi websocket and
HAT PCM (sounddevice → ALSA aic3104). Status is mirrored for robotd telemetry.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY_XIAOZHI = Path(os.environ.get("XIAOZHI_ROOT", ROOT / "py-xiaozhi"))
if str(PY_XIAOZHI) not in sys.path:
    sys.path.insert(0, str(PY_XIAOZHI))

RUN_DIR = Path(os.environ.get("XIAOZHI_RUN_DIR", "/run/xiaozhi-bobotd"))
SOCK = RUN_DIR / "control.sock"
STATUS = RUN_DIR / "status.json"

os.chdir(str(PY_XIAOZHI))

from src.application import Application  # noqa: E402
from src.constants.constants import AbortReason, DeviceState  # noqa: E402
from src.plugins.audio import AudioPlugin  # noqa: E402
from src.plugins.base import Plugin  # noqa: E402
from src.utils.config_manager import ConfigManager  # noqa: E402
from src.utils.logging_config import get_logger, setup_logging  # noqa: E402

logger = get_logger("bobotd")

# Tried after the configured server. The saved address can go stale while OTA
# still answers on this host.
FALLBACK_WS_URL = "wss://duck.bobomaker.com/xiaozhi/v1/"


async def ensure_websocket_url() -> None:
    """Connect reads WEBSOCKET_URL. An OTA http(s) address never fills that field by itself."""
    from src.core.ota import Ota
    from src.utils.device_fingerprint import DeviceFingerprint

    cfg = ConfigManager.get_instance()
    fingerprint = DeviceFingerprint.get_instance()
    cfg.initialize_client_id()
    cfg.initialize_device_id_from_fingerprint(fingerprint)
    current = cfg.get_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_URL")
    if isinstance(current, str) and current.strip():
        return
    device_id = cfg.get_config("SYSTEM_OPTIONS.DEVICE_ID")
    if not isinstance(device_id, str) or not device_id.strip():
        logger.error("没有设备 MAC，OTA 要不到语音地址")
        return

    try:
        ota = await Ota.get_instance()
        await ota.fetch_and_update_config()
    except Exception as exc:
        logger.error("OTA 没有返回语音地址: %s", exc)
        return
    url = cfg.get_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_URL")
    if isinstance(url, str) and url.strip():
        logger.info("语音服务器: %s", url)
    else:
        logger.error("OTA 应答里没有 websocket.url，通话连不上去")


def apply_env_config() -> None:
    cfg = ConfigManager.get_instance()
    cfg.update_config("AEC_OPTIONS.ENABLED", False)
    cfg.update_config("WAKE_WORD_OPTIONS.USE_WAKE_WORD", False)
    ota = os.environ.get("XIAOZHI_OTA_URL", "").strip()
    ws = os.environ.get("XIAOZHI_WS_URL", "").strip()
    token = os.environ.get("XIAOZHI_TOKEN", "").strip()
    if not ws and (not ota or ota.rstrip("/") == "http://music.ota.bobomaker.com/xiaozhi/ota"):
        ota = "https://duck.bobomaker.com/xiaozhi/ota/"
    if ota and not ws:
        # Refresh the endpoint on startup even when a previous OTA URL was cached.
        cfg.update_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_URL", "")
    if ota:
        cfg.update_config("SYSTEM_OPTIONS.NETWORK.OTA_VERSION_URL", ota)
    if ws:
        if ws.startswith("http://") or ws.startswith("https://"):
            cfg.update_config("SYSTEM_OPTIONS.NETWORK.OTA_VERSION_URL", ws)
        else:
            cfg.update_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_URL", ws)
    if token:
        cfg.update_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_ACCESS_TOKEN", token)
    pin_page_mac(cfg)
    pin_websocket_fallback(cfg)
    pin_aic3104(cfg)


def pin_page_mac(cfg: ConfigManager) -> None:
    """Device-Id is the WLAN MAC on the console page, not the value frozen in efuse."""
    from src.utils.device_fingerprint import DeviceFingerprint

    mac = DeviceFingerprint.get_instance().page_mac()
    if not mac:
        logger.error("读不到页面上的 WLAN MAC，Device-Id 保持配置原值")
        return
    previous = cfg.get_config("SYSTEM_OPTIONS.DEVICE_ID")
    cfg.update_config("SYSTEM_OPTIONS.DEVICE_ID", mac)
    logger.info("Device-Id 使用页面 WLAN MAC: %s", mac)
    if isinstance(previous, str) and previous.strip() and previous.strip().lower() != mac:
        logger.info("不再发送写死的 Device-Id: %s", previous)


def pin_websocket_fallback(cfg: ConfigManager) -> None:
    urls = [FALLBACK_WS_URL]
    extra = os.environ.get("XIAOZHI_WS_FALLBACK", "").strip()
    if extra and extra not in urls:
        urls.append(extra)
    cfg.update_config("SYSTEM_OPTIONS.NETWORK.WEBSOCKET_FALLBACKS", urls)


def pin_aic3104(cfg: ConfigManager) -> None:
    hint = os.environ.get("XIAOZHI_ALSA_HINT", "aic3104").casefold()
    import sounddevice as sd
    devices = list(sd.query_devices())
    inp = out = None
    for i, d in enumerate(devices):
        name = str(d.get("name", "")).casefold()
        if hint not in name:
            continue
        if inp is None and int(d.get("max_input_channels") or 0) > 0:
            inp = (i, d)
        if out is None and int(d.get("max_output_channels") or 0) > 0:
            out = (i, d)
    # PortAudio caches the boot-time device list. A fresh process is needed
    # if another boot sound temporarily hid one direction of the codec.
    if not inp or not out:
        raise RuntimeError(f"{hint} 输入或输出未就绪，等待 systemd 重新探测")
    # AIC3104 shares one I2S clock for capture and playback. PortAudio's
    # default_samplerate is often 44100 for both, but opening mic at 48000 then
    # speaker at 44100 fails (PaError -9998). Force one rate for both ends.
    rate = 48000
    if inp:
        i, d = inp
        cfg.update_config("AUDIO_DEVICES.input_device_id", i)
        cfg.update_config("AUDIO_DEVICES.input_device_name", d.get("name"))
        cfg.update_config("AUDIO_DEVICES.input_sample_rate", rate)
        cfg.update_config(
            "AUDIO_DEVICES.input_channels", int(d.get("max_input_channels") or 1)
        )
        logger.info("麦克风锁定 %s (#%s) @ %sHz", d.get("name"), i, rate)
    if out:
        i, d = out
        cfg.update_config("AUDIO_DEVICES.output_device_id", i)
        cfg.update_config("AUDIO_DEVICES.output_device_name", d.get("name"))
        cfg.update_config("AUDIO_DEVICES.output_sample_rate", rate)
        cfg.update_config(
            "AUDIO_DEVICES.output_channels", int(d.get("max_output_channels") or 1)
        )
        logger.info("喇叭锁定 %s (#%s) @ %sHz", d.get("name"), i, rate)


def duckmix(action: str) -> None:
    try:
        subprocess.run(
            ["timeout", "3s", "systemctl", action, "duckmix-capture"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def _tone(freq_hz: float, ms: float, rate: int = 16000, amp: float = 0.18) -> bytes:
    n = max(1, int(rate * ms / 1000.0))
    fade = min(40, n // 4)
    out = bytearray()
    for i in range(n):
        env = 0.35 if i < fade or i + fade >= n else 1.0
        sample = amp * env * math.sin(2.0 * math.pi * freq_hz * i / rate)
        out.extend(struct.pack("<h", int(max(-1.0, min(1.0, sample)) * 32767.0)))
    return bytes(out)


def _silence(ms: float, rate: int = 16000) -> bytes:
    return b"\x00\x00" * max(1, int(rate * ms / 1000.0))


def cue_pcm(kind: str) -> bytes:
    # 接通：两声升调嘀嘀；待机：一声较低的咚。
    if kind == "listen":
        return _tone(880, 70) + _silence(50) + _tone(1320, 70)
    return _tone(420, 160) + _silence(40) + _tone(280, 120)


def play_cue(kind: str) -> None:
    device = os.environ.get("XIAOZHI_PLAY_DEVICE", "plughw:aic3104")
    pcm = cue_pcm(kind)
    try:
        subprocess.run(
            [
                "aplay",
                "-q",
                "-D",
                device,
                "-t",
                "raw",
                "-f",
                "S16_LE",
                "-c",
                "1",
                "-r",
                "16000",
            ],
            input=pcm,
            check=False,
            timeout=3,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        logger.warning("提示音失败（%s）: %s", kind, exc)
        return
    # AIC3104 独占：aplay 退出后还要让出 PCM，再开 sounddevice / duckmix。
    time.sleep(0.2)


class StatusPlugin(Plugin):
    name = "robotd_status"
    priority = 90

    def __init__(self) -> None:
        super().__init__()
        self.app = None
        self.stt = ""
        self.stt_seq = 0
        self.emotion = "neutral"

    async def setup(self, app) -> None:
        self.app = app
        app.spawn(self._pulse_mouth(), "status:mouth")

        app.spawn(self._watch_input(), "status:mic")

    async def _watch_input(self) -> None:
        attempts = 0
        while True:
            await asyncio.sleep(0.5)
            phase = map_phase(self.app.device_state)
            codec = getattr(self.app, "audio_codec", None)
            if phase == "idle":
                attempts = 0
            if phase != "listening" or not codec or codec._is_closing:
                continue
            if codec.output_stream is not None or codec.input_stream is None:
                continue
            if codec.zero_input_frames < 2 * codec.device_input_sample_rate:
                continue
            if attempts >= 3:
                logger.error("麦克风持续全零，结束异常通话")
                await hangup(self.app)
                attempts = 0
                continue
            attempts += 1
            logger.warning("麦克风连续全零，重新打开声卡 %d/3", attempts)
            try:
                await codec.set_routes(False, False)
                await asyncio.sleep(0.45)
                if (map_phase(self.app.device_state) == "listening"
                        and getattr(self.app, "audio_codec", None) is codec):
                    await codec.set_routes(True, False)
            except Exception:
                logger.exception("重新打开声卡失败")
                await hangup(self.app)

    async def _pulse_mouth(self) -> None:
        while True:
            await asyncio.sleep(0.08)
            if self.app is None:
                continue
            if map_phase(getattr(self.app, "device_state", None)) == "speaking":
                write_status(self)

    async def on_incoming_json(self, message) -> None:
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "stt" and message.get("text"):
            self.stt = str(message.get("text") or "")
            self.stt_seq += 1
        if kind == "llm" and message.get("emotion"):
            self.emotion = str(message.get("emotion") or "neutral")
        write_status(self)

    async def on_device_state_changed(self, state) -> None:
        write_status(self)


def map_phase(state) -> str:
    name = getattr(state, "name", str(state)).upper()
    if "LISTEN" in name:
        return "listening"
    if "SPEAK" in name:
        return "speaking"
    if "CONNECT" in name:
        return "connecting"
    return "idle"


def mouth_open_level(phase: str) -> int:
    if phase != "speaking":
        return 0
    try:
        from src.audio_codecs.audio_codec import playback_mouth_level

        return int(playback_mouth_level())
    except Exception:
        return 0


def write_status(plugin: StatusPlugin | None = None) -> None:
    app = Application._instance
    state = getattr(app, "device_state", None)
    phase = map_phase(state)
    payload = {
        "phase": phase,
        "call_active": phase in ("connecting", "listening", "speaking"),
        "talking": phase == "speaking",
        "emotion": plugin.emotion if plugin else "neutral",
        "stt": plugin.stt if plugin else "",
        "stt_seq": plugin.stt_seq if plugin else 0,
        "mouth": mouth_open_level(phase),
    }
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATUS)


async def ensure_codec(app: Application) -> None:
    audio = app.plugins.get_plugin("audio")
    if not isinstance(audio, AudioPlugin):
        audio = AudioPlugin()
        app.plugins.register(audio)
        await audio.setup(app)
        await audio.start()
    elif audio.codec is None:
        await audio.setup(app)
        await audio.start()
    else:
        # Hangup only closes the streams. Keep this codec so the next call
        # does not rebuild PortAudio and then capture silence.
        audio.codec.set_encoded_callback(audio._on_encoded_audio)
        app.audio_codec = audio.codec


async def release_codec(app: Application) -> None:
    audio = app.plugins.get_plugin("audio")
    if isinstance(audio, AudioPlugin) and audio.codec is not None:
        try:
            await audio.codec.set_routes(False, False)
        except Exception:
            pass


async def hangup(app: Application) -> None:
    app.keep_listening = False
    try:
        if app.is_speaking():
            await app.abort_speaking(AbortReason.USER_INTERRUPTION)
    except Exception:
        pass
    app.aborted = False
    try:
        if app.protocol:
            await app.protocol.close_audio_channel()
    except Exception:
        pass
    try:
        await app.set_device_state(DeviceState.IDLE)
    except Exception:
        pass
    await release_codec(app)
    await asyncio.to_thread(play_cue, "idle")
    duckmix("start")
    plugin = app.plugins.get_plugin("robotd_status")
    write_status(plugin if isinstance(plugin, StatusPlugin) else None)


async def connect_call(app: Application) -> None:
    app.aborted = False
    app.keep_listening = True
    audio = app.plugins.get_plugin("audio")
    if isinstance(audio, AudioPlugin):
        audio._in_silence_period = False
    duckmix("stop")
    await asyncio.to_thread(play_cue, "listen")
    try:
        await ensure_codec(app)
        if getattr(app.plugins.get_plugin("audio"), "codec", None) is None:
            raise RuntimeError("声卡初始化失败")
    except Exception:
        logger.exception("无法启动录音或播放，取消接通")
        await hangup(app)
        return
    await app.start_auto_conversation()
    plugin = app.plugins.get_plugin("robotd_status")
    write_status(plugin if isinstance(plugin, StatusPlugin) else None)


async def on_toggle(app: Application) -> None:
    if app.is_idle():
        logger.info("R3：接通 py-xiaozhi")
        await connect_call(app)
    else:
        logger.info("R3：挂断 py-xiaozhi")
        await hangup(app)


async def handle_client(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, app: Application
) -> None:
    try:
        line = await asyncio.wait_for(reader.readline(), timeout=2)
    except Exception:
        writer.close()
        return
    cmd = line.decode("utf-8", "replace").strip().lower()
    if cmd == "toggle":
        await on_toggle(app)
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:
        pass


async def main() -> int:
    setup_logging()
    apply_env_config()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if SOCK.exists():
        SOCK.unlink()

    await ensure_websocket_url()
    app = Application.get_instance()
    app.running = True
    app._main_loop = asyncio.get_running_loop()
    app._initialize_async_objects()
    app._set_protocol("websocket")
    app._setup_protocol_callbacks()
    status = StatusPlugin()
    app.plugins.register(status)
    await app.plugins.setup_all(app)
    await app.plugins.start_all()
    write_status(status)

    server = await asyncio.start_unix_server(
        lambda r, w: handle_client(r, w, app), path=str(SOCK)
    )
    try:
        os.chmod(SOCK, 0o666)
    except OSError:
        pass
    logger.info("xiaozhi-bobotd 待命，socket=%s", SOCK)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()
    await hangup(app)
    server.close()
    await server.wait_closed()
    try:
        await app.shutdown()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
