"""Read a declarative single-motion package. Never extract or run its contents."""
import hashlib, io, math, re, zipfile
try:
    import tomllib
except ImportError:
    import tomli as tomllib

LIMIT = 16 * 1024 * 1024
def digest(blob):
    return hashlib.sha256(blob).hexdigest()

def parse(blob):
    if not 0 < len(blob) <= LIMIT:
        raise ValueError('动作包不能超过 16 MB')
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            files=z.infolist()
            if len(files)>64 or sum(f.file_size for f in files)>32*1024*1024:
                raise ValueError('压缩包内容过大')
            def one(name):
                matches=[f for f in files if f.filename.split('/')[-1]==name]
                if len(matches)!=1: raise ValueError('包内应有唯一的 '+name)
                return z.read(matches[0])
            model=one('policy.onnx')
            data=tomllib.loads(one('skill.toml').decode('utf8'))
            skill,=data['policy']['skill']
            key=skill['name']
            if not re.fullmatch('[a-z][a-z0-9_-]{0,39}', key) or key in ('walk','stand','sitstand','sit_toggle','ground_pick','roulade','kick_left','kick_right','stand_test','play_dead'):
                raise ValueError('技能名无效或属于系统保留动作')
            if not model or set(skill)-set('name title duration command unwind unwind_s chain params'.split()):
                raise ValueError('仅支持标准 HD1910 单动作包')
            def number(x,lo,hi):
                if type(x) not in (float,int) or not math.isfinite(x) or not lo<=x<=hi:
                    raise ValueError('动作参数超出范围')
                return float(x)
            def vector(field):
                v=skill.get(field,[0,0,0])
                if not isinstance(v,list) or len(v)!=3: raise ValueError('指令必须含三个数')
                return [number(x,-1,1) for x in v]
            params=skill.get('params',{})
            if set(params)-{'action_scale','gain_ratio'} or skill.get('chain',False) is not False:
                raise ValueError('不支持连发或额外舵机参数')
            spec=dict(name=key,duration=number(skill['duration'],0.02,30),command=vector('command'),
                      unwind=vector('unwind'),unwind_s=number(skill.get('unwind_s',0),0,5),chain=False,
                      params={k:number(v,0.01,1) for k,v in params.items()})
            return spec,model
    except (zipfile.BadZipFile,RuntimeError,KeyError,TypeError,AttributeError,NotImplementedError) as e:
        raise ValueError('动作包格式错误，请检查 skill.toml 和 policy.onnx') from e
