"""Desktop bridge to a fixed, operator-configured BoBo store and the connected robot."""
import base64,json,os,re,threading,urllib.request,urllib.parse
from pathlib import Path
from skill_package import parse,digest,LIMIT

URL=os.environ.get('BOBO_SKILL_STORE','http://127.0.0.1:8765').rstrip('/')
LOCK=threading.Lock()
CODE=Path(__file__).with_name('skill_device.py').read_text(encoding='utf8')
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def fetch(path,limit):
    u=urllib.parse.urlsplit(URL)
    if u.scheme!='https' and not (u.scheme=='http' and u.hostname in ('localhost','127.0.0.1','::1')):
        raise ValueError('非本机商店须配置 HTTPS')
    try:
        with urllib.request.build_opener(NoRedirect).open(URL+path,timeout=12) as response:
            data=response.read(limit+1)
    except OSError as e:raise ValueError('商店连接失败，请检查服务和文件状态') from e
    if len(data)>limit:raise ValueError('商店响应过大')
    return data

def catalog():
    rows=json.loads(fetch('/api/skills',4*1024*1024))
    return {'url':URL,'rows':rows}

def transfer(transport,payload):
    target=transport.target
    def send(action,**kw):
        if transport.target!=target:raise ValueError('连接已切换，请刷新')
        return transport._manage(['python3','-c',CODE,transport.path],privileged=action!='list',
            record_output=False,input_data=json.dumps(dict(action=action,**kw)))
    if payload.get('action')=='list':return send('list')
    if payload.get('action')!='install':raise ValueError('无效请求')
    key=payload.get('id','')
    if not re.fullmatch('[a-z][a-z0-9_-]{0,39}',key):raise ValueError('无效动作')
    row=next((r for r in catalog()['rows'] if r['id']==key),None)
    if not row or row['sha256']!=payload.get('sha256') or row['version']!=payload.get('version'):
        raise ValueError('商店版本已变化，请刷新')
    v=row['version']
    if not re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}',v):raise ValueError('版本号无效')
    blob=fetch('/download/'+key+'/'+v+'.zip',LIMIT)
    spec,model=parse(blob)
    if digest(blob)!=row['sha256'] or digest(model)!=row['model'] or spec['name']!=key:
        raise ValueError('技能包校验失败')
    stage=send('start')['stage']
    try:
        for name,buf in [('source.zip',blob),('policy.onnx',model)]:
            for i in range(0,len(buf),240000):
                send('chunk',stage=stage,file=name,data=base64.b64encode(buf[i:i+240000]).decode())
        return send('finish',stage=stage,version=v,spec=spec,model=digest(model),sha256=digest(blob))
    finally:
        try:send('clean',stage=stage)
        except Exception:pass

def handle(service,payload):
    if not LOCK.acquire(False):raise ValueError('正在处理技能，请稍后刷新')
    installing=False
    try:
        if payload.get('action')=='install':
            with service.lock:
                if service.closed or service.busy or service.stopping:
                    raise ValueError('请等待当前服务操作完成')
                installing=service.busy=service.store.service_operation=True
        return transfer(service.transport,payload)
    finally:
        if installing:
            with service.lock:
                service.busy=False
                service.store.service_operation=service.stopping
        LOCK.release()
