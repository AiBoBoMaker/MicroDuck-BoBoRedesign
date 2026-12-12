"""The on-duck phone page: session, control route, and an offline status."""
import json
import sys
import threading
from http.client import HTTPConnection
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mobile_robot import MobileRobot
from mobile_web import make_server


class FakeRobot:
    def __init__(self):
        self.controls = []
        self.released = []

    def status(self):
        return {'online': True, 'message': '已连接', 'timestamp': 1, 'input_mode': 'drive'}

    def status_stream(self):
        if False:
            yield None

    def skills(self):
        return {'skills': [{'name': 'roulade'}], 'built_in': [], 'play_dead_local': True}

    def control(self, client, payload):
        self.controls.append((client, payload))
        return {'accepted': True, 'input_mode': payload.get('action')}

    def release(self, client):
        self.released.append(client)
        return {'accepted': True}

    def shutdown(self):
        return {'accepted': True, 'shutdown_requested': True, 'message': '官方关机请求已接收'}


class MobileWebTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.server = make_server(('127.0.0.1', 0), self.robot, 'test-device-key')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, method, path, body=None, cookie=None):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=3)
        headers = {'Host': f'127.0.0.1:{self.port}'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        if cookie:
            headers['Cookie'] = cookie
        conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
        response = conn.getresponse()
        payload = response.read()
        cookie_out = response.getheader('Set-Cookie')
        conn.close()
        return response.status, payload, cookie_out

    def session(self):
        status, _body, cookie = self.request('GET', '/api/mobile/hello')
        self.assertEqual(status, 200)
        self.assertIn('microduck_session=', cookie)
        return cookie.split(';', 1)[0]

    def test_page_and_health_need_no_session(self):
        status, body, _cookie = self.request('GET', '/api/mobile/health')
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['ready'])
        status, body, _cookie = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'kissqyduck', body)

    def test_control_uses_the_session_and_not_the_browser_id(self):
        status, _body, _cookie = self.request('GET', '/api/mobile/status')
        self.assertEqual(status, 401)
        cookie = self.session()
        status, body, _cookie = self.request('POST', '/api/mobile/control', {
            'action': 'webpad_state', 'client': '0123456789abcdef', 'seq': 1,
            'frame': {'axes': {}, 'buttons': []},
        }, cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['input_mode'], 'webpad_state')
        owner, payload = self.robot.controls[0]
        self.assertNotEqual(owner, '0123456789abcdef')
        self.assertNotIn('client', payload)
        status, body, _cookie = self.request('GET', '/api/mobile/skills', cookie=cookie)
        self.assertTrue(json.loads(body)['play_dead_local'])
        status, body, _cookie = self.request('GET', '/api/ai/status', cookie=cookie)
        self.assertEqual(status, 503)
        self.assertIn('AI', json.loads(body)['error'])

    def test_status_before_robotd_answers_is_offline(self):
        robot = MobileRobot(path='not-a-socket')
        try:
            row = robot.status()
        finally:
            robot.close()
        self.assertFalse(row['online'])
        self.assertIsNone(row['imu_ready'])


if __name__ == '__main__':
    unittest.main()
