"""Sent via the existing management transport. Only data comes from the catalog."""
import base64, hashlib, json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path

BASE=Path('/opt/robot/feetech-ft5-r5/motions')
BINARY='/opt/robot/daemon/current/bin/robotd'
# Known R18 packages predate store receipts.
SEEDS={
 'f1681e4fb2bdcf4518547d6066cc620d20a3b926d28ca34f5489694fe366cf9b',
 '11f3bc750cfbe28d75903a8a26fb9607a72c2479e4df4283dc5764cc1e169a2f',
 '4134779d98c4a60fee1622d9ef34e12ad11d9ff88f3a64335af5d2b4983ca37b',
 '420d295d2c6b49ac79e8a7c78d4a0804e4f225b0858bd193052303879a1b62d2',
}

def rpc(method,args=None):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(sys.argv[1])
        sock.sendall((json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=args or {}))+'\n').encode())
        row=json.loads(sock.makefile('rb').readline(524288))
        result=row.get('result',{})
        if row.get('error') or result.get('accepted') is False:
            raise ValueError((row.get('error') or {}).get('message') or result.get('reason','设备拒绝操作'))
        return result

def idle():
    b=rpc('robot.busStatus')
    return (b.get('mode')=='motion' and b.get('phase')=='control' and b.get('policy_enabled') is False
            and b.get('native',{}).get('torque_enabled') is False and b.get('torque_off_pending') is False)

def inventory():
    report=rpc('robot.skills')
    pol=rpc('robot.policies')
    bindings=rpc('pad.bindings')['bindings']
    names=report.get('built_in',[])+pol.get('skills',[])
    if any(s['slot']=='walk' and s.get('path') and not s.get('error') for s in pol['slots']):names.insert(0,'walk')
    items=[]
    for name in dict.fromkeys(names):
        s=next((x for x in report['skills'] if x['name']==name),{})
        path=Path(s.get('path') or '.')
        source=path.parent/'source.zip'
        sha=version=''
        if path.parent.parent==BASE and source.is_file():
            sha=hashlib.sha256(source.read_bytes()).hexdigest()
            receipt=path.parent/'version'
            if receipt.is_file():version=receipt.read_text().strip()
            elif sha in SEEDS:version='1.0.0'
        items.append(dict(id=name,version=version,sha256=sha,keys=[x['button'] for x in bindings if x['skill']==name]))
    return dict(items=items,idle=idle())

def install(d,stage):
    if not idle():raise ValueError('请切到运行，停止并松开鸭子后重试')
    if json.loads(subprocess.check_output([BINARY,'deployment-info'])).get('plaza_guard')!=1:
        raise ValueError('请先升级带动作姿态检查的 robotd')
    spec=d['spec']
    name=spec['name']
    old=next((r for r in rpc('robot.skills')['skills'] if r['name']==name),None)
    if old and (not old.get('overridden') or Path(old.get('path','')).parent.parent!=BASE):
        raise ValueError('已有同名系统或自定义动作，未覆盖')
    if old:
        current=next((item for item in inventory()['items'] if item['id']==name),None)
        if current and current['version'] and tuple(map(int,current['version'].split('.'))) >= tuple(map(int,d['version'].split('.'))):
            raise ValueError('当前版本已相同或更新，请刷新')
    directory=BASE/(d['sha256']+'-'+d['version'])
    directory.mkdir(exist_ok=True)
    for f,sha in [('source.zip',d['sha256']),('policy.onnx',d['model'])]:
        src=stage/f
        if hashlib.sha256(src.read_bytes()).hexdigest()!=sha:raise ValueError('上传内容校验失败')
        os.replace(src,directory/f)
    path=str(directory/'policy.onnx')
    res=subprocess.run([BINARY,'validate-policy',path],capture_output=True,timeout=30,
        env=dict(os.environ,ORT_DYLIB_PATH='/usr/local/lib/libonnxruntime.so'))
    if res.returncode or not json.loads(res.stdout).get('valid'):raise ValueError('模型未通过 robotd 校验')
    (directory/'version').write_text(d['version'])
    params=spec.pop('params')
    if not idle():raise ValueError('卸力状态变化，已取消注册')
    rpc('robot.setSkill',dict(spec,path=path,**params))
    try:
        for _ in range(60):
            time.sleep(.2)
            p=rpc('robot.policies')
            b=rpc('robot.busStatus')
            actual=((b.get('loaded_models') or {}).get(name) or {}).get('sha256')
            if name in p['skills'] and actual==d['model'] and not p.get('change_error'):
                if any(s['name']==name and s.get('path')==path for s in rpc('robot.skills')['skills']):
                    return inventory()
        raise ValueError('未确认新模型已加载')
    except Exception:
        if idle():
            if old:rpc('robot.setSkill',old)
            else:rpc('robot.removeSkill',{'name':name})
        raise

def main():
    d=json.load(sys.stdin)
    if d['action']=='list':return inventory()
    if d['action']=='start':
        if not idle():raise ValueError('请先在运行页停止并松开')
        BASE.mkdir(parents=True,exist_ok=True)
        return {'stage':Path(tempfile.mkdtemp(dir=BASE,prefix='.transfer-')).name}
    stage=BASE/d['stage']
    if not stage.is_dir() or stage.parent!=BASE or not stage.name.startswith('.transfer-'):raise ValueError('传输目录无效')
    if d['action']=='chunk':
        with (stage/d['file']).open('ab') as out:out.write(base64.b64decode(d['data'],validate=True))
        return {'ok':True}
    if d['action']=='finish':return install(d,stage)
    if d['action']=='clean':
        for n in ['source.zip','policy.onnx']:(stage/n).unlink(missing_ok=True)
        stage.rmdir()
        return {'ok':True}
    raise ValueError('未知操作')

if __name__=='__main__':
    try:print(json.dumps(main()))
    except Exception as exc:sys.exit(str(exc))
