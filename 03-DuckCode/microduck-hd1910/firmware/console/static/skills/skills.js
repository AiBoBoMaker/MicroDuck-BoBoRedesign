const $=id=>document.getElementById(id);
const node=(tag,text,cls='')=>Object.assign(document.createElement(tag),{className:cls,textContent:text??''});
const titles={walk:'行走',ground_pick:'弯腰捡物',sit_toggle:'坐下 / 起立',kick_left:'左脚踢球',kick_right:'右脚踢球',roulade:'前滚翻',crouch:'深蹲后起立',idle_chest:'抖一抖',handstand:'倒立',hop_stable:'跳跃'};
const keys={dpad_down:'↓',dpad_left:'←',dpad_right:'→',dpad_up:'↑'};
let items=[],catalog=[],tab='mine',busy=false,online=false,idle=false,error='',storeError='',pending;
const config=fetch('/api/config').then(r=>r.json());
async function device(body){
 const r=await fetch('/api/skills',{method:'POST',headers:{'Content-Type':'application/json','X-Control-Token':(await config).control_token},body:JSON.stringify(body)});
 const d=await r.json();if(!r.ok)throw Error(d.error);return d;
}
function sync(d){items=d.items;idle=d.idle;online=true;error=''}
const ver=v=>v.split('.').reduce((n,x)=>n*100000+Number(x),0);
function render(){
 const mine=tab==='mine';
 $('mine').classList.toggle('active',mine);$('shop').classList.toggle('active',!mine);
 $('refresh').disabled=busy;
 $('duck').textContent=online?'已读取 '+items.length+' 项能力　·　'+(idle?'已卸力，可安装':'安装前请切到运行并停止、松开'):(error||'正在读取鸭子…');
 $('cards').replaceChildren();
 const q=$('search').value.trim().toLowerCase();
 for(const record of mine?items:catalog){
  const id=record.id,local=items.find(x=>x.id===id),m=catalog.find(x=>x.id===id);
  const title=m?.title||titles[id]||id;
  if(!(title+' '+id+' '+(m?.author||'')).toLowerCase().includes(q))continue;
  const same=local?.sha256&&local.sha256===m?.sha256&&(!local.version||local.version===m.version);
  const v=local?.version||m?.history.find(h=>h.sha256===local?.sha256)?.version;
  const update=local&&m&&!same&&(!v||ver(v)<ver(m.version));
  const card=node('article'),info=node('div','','info');
  if(m&&(m.gif||m.cover)){
   const pic=node('div','','preview'),img=node('img');
   img.alt=title;img.loading='lazy';img.src='/api/skill-media/'+(m.cover||m.gif);
   if(m.gif){pic.onmouseenter=()=>img.src='/api/skill-media/'+m.gif;pic.onmouseleave=()=>img.src='/api/skill-media/'+(m.cover||m.gif)}
   if(m.gif){
    const play=node('button','▶ GIF');
    play.setAttribute('aria-label','播放或暂停预览');
    play.onclick=()=>{const animated=img.src.endsWith('.gif');img.src='/api/skill-media/'+(animated&&m.cover||m.gif)};
    pic.append(play);
   }
   pic.append(img);card.append(pic);
  }
  info.append(node('small',id),node('h2',title));
  if(m)info.append(node('span',m.author+'　·　v'+m.version+'　·　'+m.total+' 次下载'),node('p',m.description),node('time','更新 '+new Date(m.updated).toLocaleDateString('zh-CN')));
  if(local)info.append(node('p',(v?'本机 v'+v:local.sha256?'本机已安装':'设备自带 / 本地')+'　'+local.keys.map(k=>keys[k]||k.toUpperCase()).join(' · ')));
  if(m&&(!local||update)){
   const btn=node('button',update?'更新至 v'+m.version:'下载并安装','primary');
   btn.disabled=busy||!idle||!online;
   btn.onclick=()=>{pending=m;$('title').textContent=title+' · v'+m.version;$('desc').textContent=m.description;$('confirm').showModal()};
   info.append(btn);
  }else if(m)info.append(node('small',same?'已是最新版本':'已安装'));
  card.append(info);$('cards').append(card);
 }
 if(!$('cards').children.length)$('cards').append(node('p',mine&&!online?'请先在运行页连接鸭子':storeError&&!mine?'请先启动技能商店':'没有匹配的技能'));
}
async function refresh(){
 if(busy)return;
 busy=true;online=idle=false;items=[];error=storeError='';$('notice').textContent='正在同步…';render();
 await Promise.all([device({action:'list'}).then(sync).catch(e=>error=e.message).finally(render),
  fetch('/api/skill-store').then(r=>r.json()).then(d=>{
   $('site').href=d.url;$('site').hidden=!d.url;
   if(d.error)throw Error(d.error);catalog=d.rows;
  }).catch(e=>{catalog=[];storeError=e.message})]);
 busy=false;$('notice').textContent=storeError;render();
}
$('cancel').onclick=()=>$('confirm').close();
$('ok').onclick=async()=>{
 $('confirm').close();if(busy||!pending)return;
 const {id,version,sha256}=pending;busy=true;render();$('notice').textContent='下载并校验模型，等待鸭子回读…';
 try{sync(await device({action:'install',id,version,sha256}));$('notice').textContent=pending.title+' 安装完成，已回读'}
 catch(e){$('notice').textContent=e.message+'，请刷新核对';idle=false}
 finally{busy=false;render()}
};
$('mine').onclick=()=>{tab='mine';render()};
$('shop').onclick=()=>{tab='shop';render()};
$('search').oninput=render;$('refresh').onclick=refresh;
document.addEventListener('bobo-resume',refresh);refresh();
