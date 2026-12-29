import {PadBindings} from './pad-bindings.js';
import {PadControls} from './webpad-controls.js';
import {ControlSocket} from './control-socket.js';
import {showFeedback} from './feedback.js';
import {actionSlots,supportsFeature} from './service-builds.js';
import {jointExecutionProfile,jointProfileSummary,jointExecutionNotice} from './execution-profile.js';
export function skillReady(s,slot){
  const b=s?.bus||{},n=b.native||{};
  return s?.service_sample_fresh===true&&b.mode==='motion'&&b.phase==='control'&&b.homed===true&&b.policy_enabled===true&&n.imu_ready===true&&n.torque_state_confirmed===true&&!b.torque_off_pending&&typeof b.loaded_models?.[slot]?.sha256==='string'&&(slot==='ground_pick'||slot==='sitstand'?typeof s.capabilities?.[slot]==='string':s.capabilities?.skills?.includes(slot)===true);
}
export class ControlPanel {
  constructor(cfg,root){
    this.cfg=cfg;this.root=root;this.client=crypto.randomUUID().replaceAll('-','');this.seq=0;this.connected=false;this.connecting=false;
    this.disabled=true;this.armed=false;this.epoch=0;this.real=false;this.s=null;this.options={};this.frames=[];this.sending=false;
    this.feedback=root.querySelector('#control-feedback');this.pad=new PadControls(this);this.retry=0;this.linkEpoch=0;this.sessionUsed=false;
    window.__boboSyncVoiceLatch=active=>this.pad.syncVoiceLatch(active);
    this.socket=new ControlSocket(cfg.control_token,message=>{this.suspend();this.connected=false;this.retry=Date.now()+1500;if(!this.servicePaused())showFeedback(this.feedback,message,'error');},status=>{this.state={...this.state,...status};this.real=!!status.real_connected;if((this.real&&!this.roam)||status.available===false)this.suspend();this.paint();});
    this.volumeDirty=false;this.volumeBusy=false;this.mouthDirty=false;
    const volume=root.querySelector('#control-volume'),mouth=root.querySelector('#control-mouth');
    this.voiceVolume=document.getElementById('bobo-volume');
    this.voiceVolumeValue=document.getElementById('bobo-volume-value');
    for(const slider of [volume,this.voiceVolume].filter(Boolean)){
      slider.addEventListener('input',()=>{
        this.volumeDirty=true;
        volume.value=slider.value;
        if(this.voiceVolume)this.voiceVolume.value=slider.value;
        root.querySelector('#control-volume-value').textContent=slider.value+'%';
        if(this.voiceVolumeValue)this.voiceVolumeValue.textContent=slider.value+'%';
      });
      slider.addEventListener('change',()=>this.applyVolume());
    }
    mouth.addEventListener('input',()=>{this.mouthDirty=true;root.querySelector('#control-mouth-value').textContent=Number(mouth.value).toFixed(0)+'%';});
    mouth.addEventListener('change',()=>this.applyPadSettings());
    for(const button of root.querySelectorAll('[data-head-amplitude]'))button.onclick=()=>{this.headRad=Number(button.dataset.headAmplitude);this.mouthDirty=true;this.applyPadSettings();};
    this.roamButton=root.querySelector('#roam-toggle');
    this.roamPhase=root.querySelector('#roam-phase');
    this.roam=null;
    this.roamButton.onclick=()=>{
      if(this.roam){this.stopRoam();return;}
      const reason=this.roamBlock();
      if(reason){this.roamPhase.textContent=reason;showFeedback(this.feedback,reason,'warning');return;}
      this.roamResult='';
      this.roam={pending:false};
      this.roamPhase.textContent='正在检查…';
      this.paint();
      void this.roamPulse('start');
    };
    window.addEventListener('keydown',e=>{if(e.key==='Escape')this.stopRoam();});
    this.mapping=new PadBindings(this,skillReady);
    this.timer=setInterval(()=>this.tick(),100);
    for(const event of ['blur','pagehide'])window.addEventListener(event,()=>this.suspend());
    window.addEventListener('pagehide',()=>this.socket.close());
    document.addEventListener('visibilitychange',()=>{if(document.hidden)this.suspend();});
  }
  async post(command){
    const epoch=this.epoch,queuedAt=performance.now();
    const run=async()=>{
      const active=command.frame?.mapping|| (command.frame?.roam?this.roam:this.armed);
      if(command.action==='webpad_state'&&(!active||epoch!==this.epoch))return {accepted:true,cancelled:true};
      if(command.action==='webpad_state'&&performance.now()-queuedAt>400)throw Error('输入已过期，已暂停网页动作');
      const payload={...command,client:this.client,seq:++this.seq};let result;
      if(['webpad_state','webpad_close'].includes(command.action)){
        result=await this.socket.request(payload);this.inputRtt=result.browser_rtt_ms;
      }else{
        const response=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json','X-Control-Token':this.cfg.control_token},body:JSON.stringify(payload),signal:AbortSignal.timeout(command.action==='connect'?20000:12000)});
        result=await response.json();if(!response.ok)throw Error(result.error||'控制请求失败');
      }
      if(result.real_connected!==undefined)this.real=result.real_connected;
      if(result.accepted!==true)throw Error(result.error||result.reason||'手柄输入未确认');
      if(result.audio)this.audio=result.audio;
      if(command.action!=='set_volume')this.state=result;this.paint();return result;
    };
    try{return await run();}
    catch(e){
      if(e.name==='TimeoutError'||e.name==='AbortError')throw Error(command.action==='set_volume'?'音量请求超时；未确认成功，请查看系统日志':command.action==='connect'?'手柄接口连接超时，请查看系统日志':'手柄回执超时；动作未重发');
      throw e;
    }
  }
  applyPadSettings(){
    window.dispatchEvent(new CustomEvent('r17-pad-settings',{detail:{mouth_percent:Number(this.root.querySelector('#control-mouth').value),head_rad:this.headRad??this.state?.settings?.head_rad??this.s?.control?.webpad?.settings?.head_rad}}));
  }
  async applyVolume(){
    if(this.volumeBusy)return;
    const value=Number(this.root.querySelector('#control-volume').value);let resend=false;
    this.volumeBusy=true;this.paint();
    try{const result=await this.post({action:'set_volume',volume:value});this.audio=result.audio;resend=Number(this.root.querySelector('#control-volume').value)!==value;this.volumeDirty=resend;showFeedback(this.feedback,`音量 ${result.volume}% 已回读确认并保存，重启后恢复`,'completed');}
    catch(e){this.volumeDirty=false;showFeedback(this.feedback,e.message,'error');}
    finally{this.volumeBusy=false;this.paint();if(resend)this.applyVolume();}
  }
  async connect(){
    if(this.connecting||Date.now()<this.retry||this.servicePaused())return;this.connecting=true;const linkEpoch=this.linkEpoch;
    try{if(this.sessionUsed){this.client=crypto.randomUUID().replaceAll('-','');this.seq=0;this.sessionUsed=false;}if(!(this.s?.control?.connected===true&&this.s?.control?.webpad?.available===true))await this.post({action:'connect'});if(linkEpoch!==this.linkEpoch||this.servicePaused())return;await this.socket.open();this.sessionUsed=true;if(linkEpoch!==this.linkEpoch||this.servicePaused())return;this.connected=true;this.localPadError=false;showFeedback(this.feedback,'手柄已就绪 · Start 回 HOME，按键映射可在手柄下方查看','completed');}
    catch(e){this.retry=Date.now()+5000;if(linkEpoch===this.linkEpoch&&!this.servicePaused()&&!this.recoveringLink())showFeedback(this.feedback,e.message,'error');}
    finally{this.connecting=false;this.paint();}
  }
  roamBlock(){
    const b=this.s?.bus,n=b?.native;
    if(this.options.offline||this.options.replay)return '离线或回放模式无法溜达';
    if(!this.connected||this.linkBlocked||this.servicePaused())return '请连接鸭子并切换到运行模式，等待运动服务就绪';
    if(!this.s?.service_sample_fresh)return '实时反馈已中断，请检查连接';
    if(!b?.homed)return '请先按 Start 回 HOME';
    if(!b.policy_enabled)return '请站稳后再按 Start 启用行走策略';
    if(b.torque_off_pending||!n?.torque_state_confirmed)return '等待舵机上力确认';
    if(!n.imu_ready)return '等待 IMU 就绪';
    if(this.armed||this.sending||this.pad.active())return '请松开按键并将摇杆回中';
    return '';
  }
  roamReady(){return !this.roamBlock();}
  async roamPulse(op){
    const run=this.roam;
    if(!run||run.pending)return;
    run.pending=true;
    try{
      const reply=await this.post({action:'webpad_state',frame:{roam:op}});
      if(this.roam!==run)return;
      if(!reply.roam_phase)throw Error('请更新中控和 robotd');
      this.roamPhase.textContent=reply.roam_phase;
    }catch(e){
      if(this.roam===run)this.stopRoam(e.message);
    }finally{run.pending=false;}
  }
  stopRoam(reason='已停止'){
    if(!this.roam)return;
    this.roam=null;
    this.roamResult=reason;
    this.roamPhase.textContent=reason;
    if(this.connected)this.post({action:'webpad_close'}).catch(()=>{});
    this.paint();
  }
  change(arm=true){
    this.stopRoam('手柄已接管');
    // R3/Guide latch must still send while other pad inputs are disabled.
    const voiceEdge=[...this.pad.buttons].some(b=>b==='rs'||b==='guide');
    if(this.disabled&&!voiceEdge)return;if(arm)this.armed=true;if(!this.armed)return;
    if(this.frames.length>=32){this.suspend();showFeedback(this.feedback,'输入回执延迟过大，已暂停网页输入','error');return;}
    const frame=this.pad.frame(),key=JSON.stringify([frame.buttons.slice().sort(),frame.axes.dx,frame.axes.dy,...['lt','rt'].map(k=>[frame.axes[k]>0,frame.axes[k]>=.3])]);
    const next={frame,key,at:performance.now()},last=this.frames.at(-1);
    if(last?.key===key)this.frames[this.frames.length-1]=next;else this.frames.push(next);
    this.sendFrames();
  }
  async sendFrames(){
    if(this.sending)return;this.sending=true;const linkEpoch=this.linkEpoch;
    try{while(this.frames.length&&this.armed&&linkEpoch===this.linkEpoch){const next=this.frames.shift();if(performance.now()-next.at>400)throw Error('输入已过期，已暂停网页动作');await this.post({action:'webpad_state',frame:next.frame});if(!this.frames.length&&!this.pad.active())this.armed=false;}}
    catch(e){if(linkEpoch===this.linkEpoch){this.suspend();if(e.status!==409){this.connected=false;this.retry=Date.now()+1500;}if(!this.servicePaused())showFeedback(this.feedback,e.message,e.status===409?'warning':'error');}}
    finally{this.sending=false;}
  }
  tick(){
    if(this.roam){
      if(document.hidden||!this.roamButton.getClientRects().length||!this.roamReady())this.stopRoam(this.roamBlock()||'已退出自由溜达');
      else void this.roamPulse('pulse');
      return;
    }
    if(document.hidden||this.options.replay||this.options.offline||this.servicePaused())return;
    if(!this.connected){if(supportsFeature(this.s?.bus,'webpad'))this.connect();return;}
    if(this.armed&&!this.disabled&&!this.sending&&!this.frames.length)this.change(false);
  }
  suspend(){
    this.stopRoam('已退出自由溜达');
    const active=this.armed;this.armed=false;this.epoch++;this.frames=[];this.pad.reset();
    if(active&&this.connected)this.post({action:'webpad_close'}).catch(()=>{});
  }
  servicePaused(){
    const job=this.s?.service_control;
    return !!(this.s?.service_operation||this.s?.connection_paused||job?.stopping||job?.busy&&!['set-pad-settings'].includes(job?.job?.action)||job?.job?.result?.input?.status==='recovering');
  }
  recoveringLink(){return this.recovering&&Date.now()<this.recoveryUntil&&this.s?.service_control?.job?.status!=='error';}
  linkFeedback(message,status){this.linkMessage=message;showFeedback(this.feedback,message,status);}
  render(s,options={}){
    // A command receipt is useful immediately; the next snapshot owns state.
    this.audio=s.control?.audio;
    this.s=s;this.options=options;const previousAvailable=this.state?.available,pad=s.control?.webpad;if(pad){this.state={...this.state,...pad};if(pad.real_connected!==undefined)this.real=pad.real_connected;}
    const maintenance=this.servicePaused();
    if(maintenance&&!this.maintenance){this.suspend();this.recovering=false;this.localPadError=false;this.linkFeedback(s.connection_paused?'Zero 关机已提交，手柄连接已暂停':'服务操作进行中，手柄输入已暂停；长连接保持开启','running');}
    if(!maintenance&&this.maintenance){this.retry=0;this.recovering=true;this.recoveryUntil=Date.now()+8000;this.linkFeedback('服务操作结束，正在恢复手柄连接…','running');}
    this.maintenance=maintenance;
    if(s.connection_paused){this.suspend();this.connected=false;this.socket.close();}
    if(s.control?.connected===false&&this.connected){this.suspend();this.connected=false;this.retry=Date.now()+1500;}
    const recovering=this.recoveringLink();
    if(pad?.available===false&&!maintenance&&!recovering&&!this.localPadError){this.localPadError=true;this.suspend();this.linkFeedback('手柄本地接口不可用：'+(pad.error||'等待恢复'),'error');}
    if(pad?.available===true&&!maintenance){
      if(this.recovering&&previousAvailable!==true&&!this.connected)this.retry=0;
      if((this.localPadError||this.recovering&&this.connected)&&this.feedback.textContent===this.linkMessage)this.linkFeedback('手柄本地接口已恢复，无需刷新页面','completed');
      this.localPadError=false;if(this.connected)this.recovering=false;
    }
    if((this.real&&!this.roam)||options.replay||options.offline||maintenance)this.suspend();this.paint();
  }
  paint(){
    this.real=!!(this.state?.event_authoritative?this.state.real_connected:this.s?.control?.webpad?.real_connected??this.state?.real_connected);
    const bus=this.s?.bus||{},loaded=bus.policy_enabled?bus.active_model??bus.loaded_models?.walk:bus.loaded_models?.walk;
    const profile=jointExecutionProfile(loaded),joint=!!profile;
    const uniformApplied=joint&&bus.policy_enabled&&bus.scale_use==='joint_uniform'&&Number.isFinite(bus.active_action_scale);
    this.linkBlocked=!this.connected||!this.cfg.service_enabled||!supportsFeature(bus,'webpad')||bus.mode!=='motion'||bus.phase!=='control'||this.state?.available===false||this.servicePaused()||this.options.replay||this.options.offline;
    this.disabled=this.linkBlocked||this.real;
    const reason=this.roamBlock();
    this.roamButton.disabled=false;
    this.roamButton.setAttribute('aria-disabled',String(!this.roam&&!!reason));
    this.roamButton.textContent=this.roam?'停止溜达':'开启自由溜达';
    this.roamButton.setAttribute('aria-pressed',String(!!this.roam));
    if(!this.roam)this.roamPhase.textContent=reason||this.roamResult||'就绪 · 操作手柄即停止';
    const audio=this.audio||this.s?.control?.audio,volume=this.root.querySelector('#control-volume');
    if(!this.volumeDirty&&Number.isInteger(audio?.volume)){volume.value=audio.volume;this.root.querySelector('#control-volume-value').textContent=audio.volume+'%';}
    if(!Number.isInteger(audio?.volume))this.root.querySelector('#control-volume-value').textContent='—';
    volume.disabled=!this.connected||this.volumeBusy||!Number.isInteger(audio?.volume)||this.options.replay||this.options.offline||!!this.s?.service_operation;
    if(this.voiceVolume){
      this.voiceVolume.disabled=volume.disabled;
      if(this.voiceVolume.value!==volume.value)this.voiceVolume.value=volume.value;
      this.voiceVolumeValue.textContent=this.volumeBusy?'保存中…':this.root.querySelector('#control-volume-value').textContent;
    }
    const mouth=this.root.querySelector('#control-mouth'),settings=this.state?.settings||this.s?.control?.webpad?.settings;
    const settingJob=this.s?.service_control?.job;
    if(settingJob?.action==='set-pad-settings'&&settingJob.status==='completed'&&this.settingJob!==settingJob.at&&settings?.mouth_percent===settingJob.command.mouth_percent&&settings?.head_rad===settingJob.command.head_rad){this.settingJob=settingJob.at;this.mouthDirty=false;this.headRad=undefined;}
    if(!this.mouthDirty&&settings){mouth.value=settings.mouth_percent;this.headRad=settings.head_rad;this.root.querySelector('#control-mouth-value').textContent=settings.mouth_percent.toFixed(0)+'%';}
    if(!settings){this.root.querySelector('#control-mouth-value').textContent='—';if(!this.mouthDirty)this.headRad=undefined;}
    const settingsDisabled=!settings||!supportsFeature(bus,'live_pad_settings')||!!this.s?.service_control?.busy||!!this.s?.service_operation||this.options.replay||this.options.offline;
    mouth.disabled=settingsDisabled;
    for(const button of this.root.querySelectorAll('[data-head-amplitude]')){button.disabled=settingsDisabled;const selected=Number(button.dataset.headAmplitude)===(this.headRad??settings?.head_rad);button.classList.toggle('selected',selected);button.setAttribute('aria-pressed',String(selected));}
    this.root.querySelector('#control-audio-status').textContent=Number.isInteger(audio?.volume)?'嘴巴限制与头部幅度对网页、真实手柄共同生效；运行中更新，不卸力。':'音量等待配置 · 幅度保存到 Zero，重启后保留。';
    this.root.querySelector('[data-button="start"] small').textContent=bus.policy_enabled?'关闭策略 / 回 HOME':!bus.homed||bus.home_start_guard?.ready!==true?'回 HOME':'启用策略 / 保持';
    this.mapping.paint();
    this.pad.paint();this.root.querySelector('#control-status').textContent=this.servicePaused()?'服务操作中':this.real?'真实手柄已接管':this.disabled?'等待运动服务':this.armed?'网页手柄输入中':'网页手柄就绪';
    const guard=bus.home_start_guard;
    const homeDetail=guard&&Number.isFinite(guard.max_joint_error_deg)&&Number.isFinite(guard.tilt_deg)?`；关节最大偏差 ${guard.max_joint_error_deg.toFixed(1)}°，机身倾角 ${guard.tilt_deg.toFixed(1)}°`:'';
    this.root.querySelector('#control-reason').textContent=this.real?'真实手柄接管 · 网页动作输入暂停；'+(bus.policy_enabled?'策略运行中':guard?.reason||'请确认实际 HOME 后启用策略'):(bus.policy_enabled?'策略已启用：摇杆回中＝原地保持，推摇杆＝行走':!bus.homed?'按 Start 直接回 HOME；到位后再次按 Start 进入保持':guard?.ready?'实际 HOME、机身直立已确认：可按 Start 进入保持':guard?'Start 可回 HOME；暂不能进入保持：'+guard.reason+homeDetail:'Start 回 HOME；请升级本版随包固件以取得实际 HOME 反馈');
    this.root.querySelector('#control-link-latency').textContent=this.connected?`WebSocket 长连接 · ${Number.isFinite(this.inputRtt)?'输入回执 '+Math.round(this.inputRtt)+' ms':'等待首次输入回执'}`:'手柄长连接未就绪';
    if(bus.last_enable_refusal&&bus.last_enable_refusal!==this.lastEnableRefusal){this.lastEnableRefusal=bus.last_enable_refusal;showFeedback(this.feedback,bus.last_enable_refusal,'error');}
    if(!bus.last_enable_refusal)this.lastEnableRefusal=null;
    const model=this.root.querySelector('#control-model');
    const task=loaded?.task,modelLabel=task?.startsWith('Mjlab-VelStand-')?'联合行走／起身 / Walk':actionSlots.find(row=>row.task_prefixes.some(prefix=>task?.startsWith('Mjlab-'+prefix+'-')))?.label||'自训模型';
    const inference=bus.policy_enabled?joint?uniformApplied?'统一输出参数 · 推理中':'统一参数已加载，实际值待回读':'正在推理':joint?'统一输出参数 · 策略未启用':'策略未启用';
    model.textContent=loaded?`${modelLabel} · ${loaded.sha256.slice(0,12)} · ${inference}`:'尚未确认运行模型';model.title=[task,loaded?.sha256,profile&&jointProfileSummary(profile)].filter(Boolean).join(' · ');
    const fresh=this.s?.service_sample_fresh===true;
    // Expert mode moves this block out of the pad, so it is not under this.root.
    const set=(id,value)=>{const el=document.getElementById('parameter-'+id);if(el)el.textContent=value;};
    const number=value=>typeof value==='number'&&Number.isFinite(value);
    const fmt=value=>number(value)?value.toFixed(2):'—';
    set('status',fresh?uniformApplied?'机器人回读 · 联合模型统一输出':'机器人实际回读':'等待机器人新鲜反馈');
    set('action-label',joint?'联合基础缩放':'官方动作缩放');
    set('action',fresh?fmt(profile?.action_scale??bus.action_scale):'—');set('sit',fresh?'1.00':'—');
    if(joint)set('action-default','联合模型 · 默认 1.00');
    for(const [label,key] of [['head','head_lowpass'],['legs','legs_lowpass']]){
      const a=fresh?(bus.policy_enabled?bus.active_target_filters?.[key]??(joint?null:bus[key]):profile?null:bus[key]):null;set(label,fmt(a));
      set(label+'-desc',number(a)?a===1?'直通，不做低通平滑':`本帧 ${Math.round(a*100)}% + 上帧 ${Math.round((1-a)*100)}%`:'等待实际滤波参数');
    }
    set('voltage',fresh?fmt(bus.voltage_scale_mult)+' 倍':'—');
    set('voltage-desc',fresh&&typeof bus.voltage_adapt==='boolean'?(bus.voltage_adapt?`已开启 · 参考 ${bus.nominal_voltage??'—'} V`:'已关闭 · 不作电压补偿'):'等待实际电压补偿参数');
    set('actual',fresh&&bus.policy_enabled?number(bus.active_action_scale)?bus.active_action_scale.toFixed(3):'未推理':'—');
    set('actual-desc',fresh&&bus.policy_enabled?joint?`联合模型 · 基础 ${fmt(profile.action_scale)} × 电压补偿`:({walking:'行走',hold:'零速度保持',sitstand:'起坐',ground_pick:'低头捡物',roulade:'前滚翻',kick_right:'右脚踢球'}[bus.scale_use]||'当前模型')+' · 基础倍率 × 电压补偿':'启用策略后显示实际推理倍率');
    const readback=document.getElementById('control-readback');
    if(readback)readback.textContent=joint?`${fresh?uniformApplied?'实际倍率与滤波由机器人回读；':bus.policy_enabled?'等待实际推理参数；':'配置已加载，策略未启用；':'等待新鲜反馈；'}${jointProfileSummary(profile)}。${jointExecutionNotice}`:'头、腿滤波及电压补偿沿用官方配置；中控仅调整动作缩放。';
  }
}
