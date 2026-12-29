import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import io,contextlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import skill_client as client,skill_device as device

class TestBridge(unittest.TestCase):
    def test_install(self):
        self.target='test'
        self.path='/fake'
        self.active=False
        self.rows=[]
        self.loaded={}
        blob=(Path(__file__).resolve().parents[2]/'deploy2tf/motion-plaza/crouch.zip').read_bytes()
        spec,model=client.parse(blob)
        row=dict(action='install',id='crouch',version='1.0.0',sha256=client.digest(blob),model=client.digest(model))
        def rpc(method,args=None):
            if method=='robot.skills':return dict(skills=self.rows,built_in=['ground_pick'])
            if method=='robot.policies':return dict(skills=list(self.loaded),slots=[])
            if method=='robot.busStatus':return dict(mode='motion',phase='control',policy_enabled=self.active,
                native=dict(torque_enabled=self.active),torque_off_pending=False,loaded_models=self.loaded)
            if method=='pad.bindings':return {'bindings':[{'button':'a','skill':'ground_pick'}]}
            if method=='robot.setSkill':
                self.rows=[dict(args,overridden=True)]
                self.loaded[args['name']]=dict(sha256=client.digest(Path(args['path']).read_bytes()))
                return {}
            raise AssertionError(method)
        with tempfile.TemporaryDirectory() as tmp, patch.object(device,'BASE',Path(tmp)),patch.object(device,'rpc',rpc),patch.object(client,'catalog',lambda:{'rows':[row]}),patch.object(client,'fetch',return_value=blob),patch.object(device.subprocess,'check_output',return_value=b'{"plaza_guard":1}'),patch.object(device.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=b'{"valid":true}')):
            self.active=True
            with self.assertRaises(ValueError):client.transfer(self,row)
            self.active=False
            for v in ['1.0.0','1.1.0']:
                row['version']=v
                res=client.transfer(self,row)
                self.assertEqual(res['items'][-1]['version'],v)
                self.assertEqual(res['items'][0]['keys'],['a'])
            self.assertEqual(len(self.rows),1)
            self.assertFalse(list(Path(tmp).glob('.transfer-*')))
    def _manage(self,cmd,privileged,record_output,input_data):
        self.assertLess(len(input_data),524288)
        with patch.object(sys,'stdin',io.StringIO(input_data)):
            return device.main()
