const keys = [
  ['a','A'], ['x','X'], ['lb','LB'], ['rb','RB'],
  ['dpad_up','↑','dy:-1'], ['dpad_down','↓','dy:1'],
  ['dpad_left','←','dx:-1'], ['dpad_right','→','dx:1']
];
const names = new Map(Object.entries({
  ground_pick:'弯腰捡物', sit_toggle:'坐下 / 起立', roulade:'前滚翻',
  kick_left:'左脚踢球', kick_right:'右脚踢球', play_dead:'装死',
  crouch:'深蹲后起立', idle_chest:'抖一抖', handstand:'倒立（需倒置）', hop_stable:'跳跃（需站稳）'
}));
const native = {dpad_up:'长按切换行走模式',dpad_left:'滑轮模式长按切换动作',dpad_right:'重启舵机'};
const title = (key, skill) => skill ? names.get(skill)||skill : native[key]||'未绑定';
const label = skill => names.has(skill) ? names.get(skill)+' · '+skill : skill;

export class PadBindings {
  constructor(panel, ready){
    this.panel=panel;
    this.ready=ready;
    this.root=panel.root.querySelector('#pad-bindings');
    this.list=this.root.querySelector('.binding-list');
    this.note=this.root.querySelector('output');
    this.refresh=this.root.querySelector('button');
    this.refresh.onclick=()=>this.load();
    this.commit=document.createElement('button');
    this.commit.type='button';
    this.commit.className='binding-save';
    this.commit.onclick=async()=>{
      for(const [button,skill] of [...this.pending]){
        if(!await this.load({button,skill}))break;
      }
    };
    this.root.querySelector('.binding-bar').append(this.commit);
    this.pending=new Map();
    this.rows=new Map();
    this.support=new Map();
    this.busy=false;
    this.root.ontoggle=()=>{if(this.root.open&&this.online()&&!this.busy)this.load();};
    for(const [key,name,axis] of keys){
      const pad=panel.root.querySelector(axis?'[data-dpad="'+axis+'"]':'[data-button="'+key+'"]');
      const row=document.createElement('div');
      const caption=document.createElement('label');
      const select=document.createElement('select');
      const save=document.createElement('button');
      const reset=document.createElement('button');
      caption.textContent=name;
      caption.htmlFor=select.id='binding-'+key;
      save.type=reset.type='button';
      save.textContent='保存';
      reset.textContent='恢复';
      reset.title='恢复 '+name+' 的默认功能';
      save.onclick=()=>this.load({button:key,skill:select.value});
      reset.onclick=()=>this.load({button:key,skill:null});
      select.onchange=()=>{
        if(select.value===this.support.get(key)?.skill)this.pending.delete(key);
        else this.pending.set(key,select.value);
        this.note.textContent=this.pending.size?'待保存 '+[...this.pending].map(([k,v])=>this.rows.get(k).name+' → '+title(k,v)).join('、'):'无待保存更改';
        this.paint();
      };
      row.append(caption,select,save,reset);
      this.list.append(row);
      this.rows.set(key,{pad,name,select,save,reset});
    }
    this.draw();
  }
  online(){
    const p=this.panel,b=p.s?.bus;
    return p.connected&&p.cfg.service_enabled&&!p.options.replay&&!p.options.offline
      &&!p.servicePaused()&&b?.mode==='motion'&&b.phase==='control';
  }
  async load(change={}){
    const p=this.panel;
    if(!this.online()||this.busy||p.armed||p.roam||p.sending)return;
    this.busy=true;
    const client=p.client;
    this.note.textContent=change.button?'正在保存并回读…':'正在读取鸭子的动作…';
    this.paint();
    try{
      const result=await p.post({action:'webpad_state',frame:{mapping:change}});
      if(client!==p.client||!this.online())return;
      if(!result.mapping)throw Error('未收到映射，请刷新或更新鸭子端程序');
      const {bindings,skills}=result.mapping;
      this.support=new Map(bindings.map(row=>[row.button,row]));
      this.skills=skills;
      const status=p.root.querySelector('#motion-compat');
      const missing=['handstand','hop_stable'].filter(k=>!skills.includes(k)).map(k=>names.get(k));
      if(status)status.textContent=missing.length?' 暂不可用：'+missing.join('、')+'（需配套驱动和模型）。':'';
      if(change.button){
        const saved=this.support.get(change.button);
        if(!saved||(change.skill===null?saved.overridden:saved.skill!==change.skill))throw Error('保存后回读不一致');
        this.pending.delete(change.button);
      }
      this.draw();
      this.note.textContent=change.button
        ?this.rows.get(change.button).name+' 已保存为 '+title(change.button,this.support.get(change.button).skill)+'，已回读，约 1 秒生效'
        :this.support.size<8?'当前固件只支持部分按键，请更新鸭子端程序':'已读取 '+skills.length+' 个可选动作';
      return true;
    }catch(e){
      this.note.textContent=e.message+'，请刷新核对';
    }finally{
      this.busy=false;
      p.paint();
    }
  }
  draw(){
    for(const [key,{select}] of this.rows){
      const row=this.support.get(key);
      const draft=this.pending.get(key);
      if(!row||row.skill===draft||!this.skills.includes(draft))this.pending.delete(key);
      select.replaceChildren();
      if(!row){
        select.add(new Option(this.support.size?'需要更新固件':'等待读取',''));
        continue;
      }
      if(!this.skills.includes(row.skill)){
        const option=new Option(title(key,row.skill)+(row.error?'（不可用）':''),row.skill);
        option.disabled=true;
        select.add(option);
      }
      for(const skill of this.skills)select.add(new Option(label(skill),skill));
      select.value=draft&&this.skills.includes(draft)?draft:row.skill;
    }
  }
  paint(){
    const p=this.panel, online=this.online();
    if(!online&&this.client){
      this.client=null;
      this.support.clear();
      this.pending.clear();
      this.draw();
      this.note.textContent='等待连接运动服务';
    }
    const idle=online&&!p.armed&&!p.sending&&!p.roam&&!this.busy;
    this.refresh.disabled=!idle;
    if(idle&&p.s.service_sample_fresh&&this.client!==p.client){
      this.client=p.client;
      void this.load();
      return;
    }
    const writable=idle&&p.s.service_sample_fresh;
    this.commit.disabled=!writable||!this.pending.size;
    this.commit.textContent=this.pending.size?'保存更改 ('+this.pending.size+')':'保存更改';
    if(this.pending.size&&!this.busy&&!writable)this.commit.textContent=p.roam?'请退出溜达':p.armed||p.sending?'请松开按键':'等待实时反馈';
    for(const [key,{pad,name,select,save,reset}] of this.rows){
      const row=this.support.get(key);
      select.disabled=!row||!idle;
      save.disabled=!row||!writable||!select.value||row.skill===select.value;
      reset.disabled=!row||!writable||!row.overridden;
      if(!pad)continue;
      const skill=row?.skill;
      const text=row?title(key,skill):'尚未读取';
      const enabled=!!skill&&!row.error&&this.ready(p.s,skill==='sit_toggle'?'sitstand':skill);
      pad.dataset.unavailable=String(!enabled);
      pad.title=name+' · '+text+(enabled?'':skill?'（等待动作就绪）':'');
      pad.setAttribute('aria-label',pad.title);
      if(key==='lb'||key==='rb')pad.textContent=name+' · '+text;
      const hint=p.root.querySelector('[data-binding-hint="'+key+'"]');
      if(hint)hint.textContent=text+(key==='x'&&skill==='roulade'?' · 按住连滚':'');
    }
  }
}
