import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_input import AXES, BINDABLE, DIRECTIONS, Input


class Duck:
    def __init__(self):
        self.calls = []
        self.defaults = dict.fromkeys(BINDABLE, '')
        self.defaults.update(a='ground_pick', x='roulade', lb='kick_left', rb='kick_right', dpad_down='sit_toggle')
        self.mapping = dict(self.defaults)
        self.enabled = False

    def request(self, method, args=None):
        self.calls.append((method, args))
        if method == 'robot.busStatus':
            return {'mode':'motion', 'policy_enabled':self.enabled}
        if method == 'robot.policies':
            return {'skills':['roulade', 'kick_left', 'kick_right', 'bow']}
        if method == 'robot.skills':
            return {'built_in':['sit_toggle', 'ground_pick']}
        if method == 'pad.bindings':
            return {'bindings':[{'button':k,'skill':v,'overridden':v != self.defaults[k]} for k,v in self.mapping.items()]}
        if method == 'pad.bind':
            k = args['button']
            self.mapping[k] = args.get('skill', self.defaults[k])
        return {'accepted':True}

    def notify(self, calls):
        self.calls.extend(calls)


class PadTests(unittest.TestCase):
    def setUp(self):
        self.duck = Duck()
        self.pad = Input(self.duck)

    def send(self, frame):
        return self.pad.command({'action':'state','owner':'test-user','frame':frame})

    def test_8_buttons_no_repeat_and_restore(self):
        self.assertEqual(len(BINDABLE), 8)
        for key in BINDABLE:
            reply = self.send({'mapping':{'button':key,'skill':'bow'}})
            self.assertTrue(reply['accepted'])
            self.assertIn('ground_pick', reply['mapping']['skills'])
            axes = dict.fromkeys(AXES, 0)
            for (axis, value), button in DIRECTIONS.items():
                if key == button:
                    axes[axis] = value
            frame = {'axes':axes,'buttons':[] if key.startswith('dpad') else [key]}
            self.duck.calls.clear()
            self.send(frame)
            self.send(frame)
            self.assertEqual([args['skill'] for m,args in self.duck.calls if m=='robot.do'], ['bow'])
            self.send({'axes':dict.fromkeys(AXES,0),'buttons':[]})
            self.assertTrue(self.send({'mapping':{'button':key,'skill':None}})['accepted'])
            self.assertEqual(self.duck.mapping, self.duck.defaults)

    def test_y_and_trigger_remain(self):
        self.send({'axes':dict(dict.fromkeys(AXES,0),rt=.8), 'buttons':['y']})
        self.assertEqual(self.pad.mode, 'head')
        self.assertIn(('robot.sound',{'tag':'chirp'}), self.duck.calls)
        self.assertFalse(any(m=='robot.do' for m,_ in self.duck.calls))

    def test_block_invalid_and_active(self):
        for key,skill in [('y','bow'), ('rt','bow'),('select','bow'),('a','not-on-duck')]:
            self.assertFalse(self.send({'mapping':{'button':key,'skill':skill}})['accepted'])
        self.pad.mode = 'head'
        self.assertFalse(self.send({'mapping':{'button':'a','skill':'bow'}})['accepted'])
        self.assertFalse(any(m=='pad.bind' for m,_ in self.duck.calls))

    def test_save_sit_with_policy(self):
        self.duck.enabled = True
        self.pad.hotplug(['Xbox'])
        reply = self.send({'mapping':{'button':'a','skill':'sit_toggle'}})
        self.assertTrue(reply['accepted'])
        self.assertEqual(self.duck.mapping['a'], 'sit_toggle')
        self.assertFalse(any(m=='robot.do' for m,_ in self.duck.calls))
        self.pad.hotplug([])
        self.send({'axes':dict.fromkeys(AXES,0),'buttons':['a']})
        self.assertIn(('robot.do',{'skill':'sit_toggle'}), self.duck.calls)

    def test_config_with_real_pad_and_legacy_firmware(self):
        self.pad.hotplug(['Xbox'])
        self.assertTrue(self.send({'mapping':{'button':'lb','skill':'bow'}})['accepted'])
        del self.duck.mapping['dpad_right']
        self.assertFalse(self.send({'mapping':{'button':'dpad_right','skill':'bow'}})['accepted'])
