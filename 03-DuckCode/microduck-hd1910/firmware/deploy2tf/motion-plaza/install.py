"""Install pinned HD1910 skills without executing any upstream code or changing pad defaults."""
import hashlib
import json
import subprocess
import os
from pathlib import Path
import shutil
import tempfile
import zipfile
try:
    import tomllib
except ImportError:  # Ubuntu 22.04, Python 3.10
    import tomli as tomllib

HERE = Path(__file__).resolve().parent
PIN = {
    'handstand': '420d295d2c6b49ac79e8a7c78d4a0804e4f225b0858bd193052303879a1b62d2',
    'hop_stable': '4134779d98c4a60fee1622d9ef34e12ad11d9ff88f3a64335af5d2b4983ca37b',
    'crouch': 'f1681e4fb2bdcf4518547d6066cc620d20a3b926d28ca34f5489694fe366cf9b',
    'idle_chest': '11f3bc750cfbe28d75903a8a26fb9607a72c2479e4df4283dc5764cc1e169a2f',
}

def install(root=Path('/')):
    cfg = root / 'etc/robot/robotd.toml'
    old = cfg.read_bytes()
    data = tomllib.loads(old.decode())
    existing = {s['name']:s for s in data['policy'].get('skill', [])}
    new = old
    for name, digest in PIN.items():
        package = HERE / (name + '.zip')
        if hashlib.sha256(package.read_bytes()).hexdigest() != digest:
            raise ValueError('动作包校验失败 ' + name)
        with zipfile.ZipFile(package) as z:
            prefix = 'crouch-leywl/' if name == 'crouch' else ''
            model = z.read(prefix + 'policy.onnx')
            text = z.read(prefix + 'skill.toml').decode()
        # 'title' is Studio display metadata, not part of robotd SkillDef.
        text = ''.join(line for line in text.splitlines(True) if not line.startswith('title ='))
        base = Path('opt/robot/feetech-ft5-r5/motions') / digest[:16]
        path = '/' + str(base / 'policy.onnx')
        text = text.replace('[[policy.skill]]', '[[policy.skill]]\npath = "' + path + '"')
        skill = tomllib.loads(text)['policy']['skill'][0]
        if skill['name'] != name or (name in existing and existing[name] != skill):
            raise ValueError('保留已有同名配置，请先核对 ' + name)
        dest = root / base
        dest.mkdir(parents=True, exist_ok=True)
        for filename, content in [('policy.onnx',model),('source.zip',package.read_bytes())]:
            target = dest / filename
            if target.exists():
                if target.read_bytes() != content:
                    raise ValueError(str(target))
            else:
                with target.open('xb') as f:
                    f.write(content)
        if name not in existing:
            new += b'\n' + text.encode() + b'\n'
    tomllib.loads(new.decode())
    if old == new:
        return
    backup = cfg.with_name('robotd.toml.before-plaza-' + hashlib.sha256(old).hexdigest()[:12])
    if not backup.exists():
        shutil.copy2(cfg,backup)
    print('backup',backup)
    with tempfile.NamedTemporaryFile(dir=cfg.parent,delete=False) as tmp:
        tmp.write(new)
    shutil.copymode(cfg,tmp.name)
    if cfg.read_bytes() != old:
        raise RuntimeError('配置已被修改，请重试')
    os.replace(tmp.name,cfg)

if __name__ == '__main__':
    binary = '/opt/robot/daemon/current/bin/robotd'
    if json.loads(subprocess.check_output([binary, 'deployment-info'])).get('plaza_guard') != 1:
        raise SystemExit('缺少动作姿态保护，请先更新 R18 robotd')
    install()
