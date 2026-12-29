import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_input import AXES, Input


class RoamTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.robot = Mock()
        self.robot.request.return_value = {'accepted': True, 'phase': '停步观察'}
        self.control = Input(self.robot, lambda: self.now)

    def send(self, op, owner='desktop-1'):
        return self.control.command({'action':'state', 'owner':owner, 'frame':{'roam':op}})

    def test_expired_session_needs_explicit_restart(self):
        self.assertFalse(self.send('pulse')['accepted'])
        self.assertTrue(self.send('start')['accepted'])
        token = self.control.roam_session
        self.now = .2
        self.assertEqual(self.send('pulse')['roam_phase'], '停步观察')
        self.now = .61
        self.assertTrue(self.control.expired())
        self.robot.notify.assert_called_once_with([('robot.roam', {'op':'stop','session':token})])
        self.assertFalse(self.send('pulse')['accepted'])

    def test_hotplug_stops_but_idle_pad_allows_explicit_restart(self):
        self.send('start')
        self.control.hotplug(['Xbox'])
        self.assertEqual(self.robot.notify.call_args.args[0][0][0], 'robot.roam')
        self.assertTrue(self.send('start')['accepted'])
        self.assertTrue(self.send('pulse')['accepted'])
        self.control.release()
        self.control.hotplug([])
        self.assertFalse(self.send('pulse')['accepted'])

    def test_seated_refused_before_start(self):
        self.robot.request.return_value = {'sitting':True}
        self.assertIn('起立',self.send('start')['reason'])
        self.robot.request.assert_called_once_with('robot.policies')
        self.assertIsNone(self.control.owner)

    def test_owner_isolation_and_close(self):
        self.send('start')
        self.assertFalse(self.send('pulse', 'desktop-2')['accepted'])
        self.control.command({'action':'close','owner':'desktop-2'})
        self.assertTrue(self.send('pulse')['accepted'])
        self.control.command({'action':'close','owner':'desktop-1'})
        self.assertFalse(self.send('pulse')['accepted'])

    def test_manual_stick_cancels_before_moving(self):
        self.send('start')
        self.robot.request.return_value = {'bindings':[]}
        frame = {'axes':dict(dict.fromkeys(AXES, 0), ly=-1), 'buttons':[]}
        self.control.command({'action':'state', 'owner':'desktop-1', 'frame':frame})
        calls = [m for group in self.robot.notify.call_args_list for m, _ in group.args[0]]
        self.assertLess(calls.index('robot.roam'), calls.index('robot.move'))
        self.assertFalse(self.send('pulse')['accepted'])

    def test_unsupported_daemon_fails_closed(self):
        self.robot.request.return_value = {}
        self.assertFalse(self.send('start')['accepted'])
        self.assertIsNone(self.control.owner)
