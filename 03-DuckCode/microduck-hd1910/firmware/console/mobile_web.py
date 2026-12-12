"""Phone console served by the duck itself.

Run this on the duck, from this directory::

    python3 mobile_web.py

It listens on ``0.0.0.0:8091``. A phone on the same network opens
``http://<duck-ip>:8091/``. The page files under ``static/mobile`` are the
V340 phone UI, unchanged. Sticks, buttons, skills, volume, shutdown and the
status page talk to the local ``robotd`` socket.

The AI tab is still the V340 page. This build does not run that AI service yet;
opening the tab reports that, and the control page keeps working.
"""
import argparse
import contextlib
import hashlib
import hmac
import json
import mimetypes
import re
import secrets
import signal
import socket
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from release_identity import CONSOLE_VERSION

ROOT = Path(__file__).resolve().parent
COOKIE = 'microduck_session'
COOKIE_AGE = 90 * 86400
SHARED_ASSETS = {'camera.js', 'control-session.js', 'audio-level.js', 'messages.js', 'ai-panel.js'}


def _mac(key, value):
    return hmac.new(key.encode('ascii'), value.encode('ascii'), hashlib.sha256).hexdigest()


def _session(key):
    value = f'{int(time.time()) + COOKIE_AGE}.{secrets.token_hex(16)}'
    return value + '.' + _mac(key, 'session.' + value)


def _valid_cookie(key, header):
    jar = SimpleCookie()
    try:
        jar.load(header)
        token = jar[COOKIE].value
        expiry, ident, sig = token.split('.')
        if not re.fullmatch('[a-f0-9]{32}', ident) or not expiry.isdigit():
            return None
        if int(expiry) > time.time() and hmac.compare_digest(sig, _mac(key, 'session.' + expiry + '.' + ident)):
            return ident
    except (CookieError, KeyError, ValueError, TypeError):
        pass
    return None


class RequestError(ValueError):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def make_server(address, robot, key):
    if not key or not key.isascii():
        raise ValueError('设备会话密钥为空或格式无效')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, value, status=200, mime='application/json', headers=()):
            data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', mime + ('; charset=utf-8' if mime.startswith('text/') or mime == 'application/json' else ''))
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for name, val in headers:
                self.send_header(name, val)
            self.end_headers()
            self.wfile.write(data)

        def identity(self):
            return _valid_cookie(key, self.headers.get('Cookie', ''))

        def owner(self, identity, payload):
            client = payload.get('client', '')
            if not isinstance(client, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', client):
                raise RequestError('手柄会话编号无效，请重新打开此页', 400)
            return _mac(key, identity + '.' + client)[:40]

        def read_json(self):
            if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
                raise RequestError('请求需要 JSON', 415)
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 64 * 1024:
                raise RequestError('请求大小无效', 400)
            self.connection.settimeout(15)
            obj = json.loads(self.rfile.read(size))
            if not isinstance(obj, dict):
                raise RequestError('请求需要 JSON 对象', 400)
            return obj

        def do_POST(self):
            self.dispatch(True)

        def do_GET(self):
            self.dispatch(False)

        def dispatch(self, post):
            try:
                self.route(post)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                status = getattr(exc, 'status', 400 if isinstance(exc, ValueError) else 503)
                with contextlib.suppress(OSError):
                    self.reply({'error': str(exc) or type(exc).__name__}, status)

        def stream(self, events):
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.connection.settimeout(20)
            try:
                for row in events:
                    if row is None:
                        frame = ': keepalive\n\n'
                    else:
                        frame = 'data: ' + json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n\n'
                    self.wfile.write(frame.encode())
                    self.wfile.flush()
            except (OSError, ValueError):
                self.close_connection = True

        def route(self, post):
            url = urlsplit(self.path)
            path = url.path
            if not post and path == '/api/mobile/health':
                return self.reply({'ready': True, 'version': CONSOLE_VERSION})
            if not path.startswith('/api/'):
                if post:
                    raise RequestError('该地址不接受写入', 405)
                return self.reply_file(path)
            origin = self.headers.get('Origin')
            host = self.headers.get('Host', '')
            if origin and origin not in ('http://' + host, 'https://' + host):
                raise RequestError('该请求来自其他网页，请在鸭鸭中控内操作', 403)
            identity = self.identity()
            local_ip = self.connection.getsockname()[0]
            if not post and path == '/api/mobile/hello':
                asked = urlsplit('//' + host).hostname
                if asked != local_ip and not (asked == 'localhost' and local_ip == '127.0.0.1'):
                    raise RequestError('请用鸭子的数字 IP 打开手机中控。', 403)
                headers = []
                if not identity:
                    token = _session(key)
                    headers.append(('Set-Cookie', f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={COOKIE_AGE}'))
                return self.reply({
                    'setup_hotspot': local_ip == '10.42.0.1',
                    'hostname': socket.gethostname(),
                    'addresses': [local_ip],
                    'port': self.server.server_port,
                }, headers=headers)
            if not identity:
                raise RequestError('网页会话已过期，请刷新页面。', 401)
            if path.startswith('/api/ai/'):
                raise RequestError('这版鸭子中控还没有接入 AI，操控页可以正常使用', 503)
            if post:
                data = self.read_json()
                if path == '/api/mobile/release':
                    owner = self.owner(identity, data)
                    robot.release(owner)
                    return self.reply({'accepted': True})
                if path == '/api/mobile/control':
                    owner = self.owner(identity, data)
                    data.pop('client', None)
                    return self.reply(robot.control(owner, data))
                if path == '/api/mobile/shutdown':
                    return self.reply(robot.shutdown())
            else:
                if path == '/api/mobile/status':
                    return self.reply(robot.status())
                if path == '/api/mobile/status/stream':
                    return self.stream(robot.status_stream())
                if path == '/api/mobile/skills':
                    return self.reply(robot.skills())
            raise RequestError('没有此接口', 404)

        def reply_file(self, path):
            if path in ('/', '/mobile', '/mobile/'):
                asset = ROOT / 'static/mobile/index.html'
            elif path.lstrip('/') in SHARED_ASSETS:
                asset = ROOT / 'static' / path.lstrip('/')
            elif path.startswith('/mobile/'):
                folder = (ROOT / 'static/mobile').resolve()
                asset = (folder / path.removeprefix('/mobile/')).resolve()
                if not asset.is_relative_to(folder):
                    raise RequestError('文件不存在', 404)
            else:
                raise RequestError('文件不存在', 404)
            if not asset.is_file():
                raise RequestError('文件不存在', 404)
            mime = 'text/javascript' if asset.suffix == '.js' else (mimetypes.guess_type(str(asset))[0] or 'application/octet-stream')
            if asset.suffix == '.css':
                mime = 'text/css'
            elif asset.suffix == '.ttf':
                mime = 'font/ttf'
            return self.reply(asset.read_bytes(), mime=mime)

    server = ThreadingHTTPServer(address, Handler)
    server.daemon_threads = True
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8091)
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument('--robotd-socket', default='/run/robotd.sock')
    parser.add_argument('--tofd-socket', default='/run/tofd/tof.sock')
    args = parser.parse_args(argv)
    from mobile_robot import MobileRobot
    key = secrets.token_urlsafe(32)
    robot = MobileRobot(args.robotd_socket, args.tofd_socket)
    server = make_server((args.bind, args.port), robot, key)

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    robot.start()
    try:
        print(f'鸭子手机中控 {CONSOLE_VERSION} · http://{args.bind}:{args.port}/', flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        robot.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
