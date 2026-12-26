import {ControlSocket} from '../control-socket.js';

const el = id => document.getElementById(id);
const link = el('link');
const message = text => { el('linkState').textContent = text; };
const rest = () => ({pitch:0, yaw:0, roll:0, open:0});
let note, session, raf, last = 0, sent = 0;
let pose = rest();

function target(now) {
  if (!note) return rest();
  const {start, midi, lips, closed, side} = note;
  const t = (now-start)/1000;
  const head = Number(el('tilt').value)/100;
  const jaw = Number(el('jaw').value)/100;
  const pitch = Math.max(-1, Math.min(1, (midi-67)/10));
  const mix = Math.min(1, Math.max(0, (t-.085)*5));
  const aperture = lips[0]*(1-mix) + lips.at(-1)*mix;
  return {
    pitch:head*(-.16*pitch + .05*Math.exp(-t*10) + .01*Math.sin(6*t)),
    yaw:head*(.07*side + .05*Math.sin(3*t)),
    roll:head*side*(.045 + .035*Math.cos(4*t)),
    open:closed && t<.055 ? 0 : jaw*aperture*(.91+.06*pitch+.03*Math.cos(13*t))
  };
}

function disconnect(reason='仅预览 · 实体联动已关闭') {
  const s = session;
  session = null;
  s?.socket?.close(); // Server releases only this socket's owner.
  link.textContent = '开启实体联动';
  link.setAttribute('aria-pressed','false');
  message(reason);
}

async function connect() {
  const s = session = {client:crypto.randomUUID(),seq:0};
  link.textContent = '取消连接';
  message('检查连接和 HOME 状态…');
  const fail = reason => { if (session===s) disconnect(reason); };
  try {
    const cfg = await fetch('/api/config').then(r=>r.json());
    if (session!==s) return;
    const response = await fetch('/api/control', {
      method:'POST', headers:{'Content-Type':'application/json','X-Control-Token':cfg.control_token},
      body:JSON.stringify({action:'connect',client:s.client,seq:++s.seq}),
      signal:AbortSignal.timeout(15000)
    });
    const pad = await response.json();
    if (!response.ok || !pad.accepted || pad.real_connected || pad.available===false)
      throw Error(pad.error || pad.reason || '请先释放实体手柄并连接鸭子');
    const snap = await fetch('/api/snapshot').then(r=>r.json());
    if (session!==s) return;
    const bus = snap.bus;
    if (!snap.service_sample_fresh || !snap.service_compatible || bus?.mode!=='motion' ||
        bus.phase!=='control' || !bus.homed || bus.torque_off_pending)
      throw Error('请在中控切到运动模式并回 HOME，确认有实时反馈');
    s.socket = new ControlSocket(cfg.control_token,fail,status=>{
      if (status.real_connected || status.available===false) fail(status.reason || '手柄接管或连接中断');
    });
    await s.socket.open();
    if (session!==s) return;
    s.ready = true;
    link.textContent = '关闭实体联动';
    link.setAttribute('aria-pressed','true');
    message('已就绪 · 从下一键开始，Esc 停止联动');
  } catch(e) { fail(e.message); }
}

async function send(s, close) {
  if (s.busy) return;
  s.busy = true;
  const at = performance.now();
  try {
    const result = await s.socket.request({
      client:s.client,seq:++s.seq,action:close?'webpad_close':'webpad_state',
      ...(close?{}:{frame:{singer:{...pose}}})
    });
    if (session!==s) return;
    if (!result.accepted || result.real_connected || performance.now()-at>400)
      throw Error(result.reason || '动作未及时确认，已停止联动');
    s.moving = !close;
    if (!close) message('联动中 · '+Math.round(result.browser_rtt_ms)+' ms · Esc 停止');
    else message('已就绪 · 等待下一键');
  } catch(e) {
    if (session===s) disconnect(e.message);
  } finally {
    s.busy = false;
    if (session===s && !raf && s.moving) send(s,true);
  }
}

function paint() {
  const degrees = pose.pitch*180/Math.PI;
  el('head').style.transform = 'translateX('+pose.yaw*170+'px) rotate('+(degrees+pose.roll*45)+'deg)';
  el('beak').style.transform = 'rotate('+pose.open*32+'deg)';
  el('pose').textContent = '俯仰 '+Math.round(-degrees)+'°　开口 '+Math.round(pose.open*100)+'%';
}

function tick(now) {
  const goal = target(now);
  const dt = Math.min(50,Math.max(1,now-last));
  last = now;
  for (const k of Object.keys(pose))
    pose[k] += (goal[k]-pose[k])*(1-Math.exp(-dt/(k==='open'?38:95)));
  const done = !note && Object.values(pose).every(v=>Math.abs(v)<.004);
  if (done) pose = rest();
  paint();
  raf = done ? 0 : requestAnimationFrame(tick);
  if (session?.performing && !session.busy && (done || now-sent>=50)) {
    sent = now;
    if (!done || session.moving) send(session,done);
  }
}

link.onclick = () => session ? disconnect() : connect();
function pause() {
  if (session) disconnect('页面已离开，实体联动已关闭');
  note = null;
  cancelAnimationFrame(raf);
  raf = 0;
  pose = rest();
  paint();
}
window.addEventListener('blur',pause);
window.addEventListener('pagehide',pause);
document.addEventListener('visibilitychange',()=>{if(document.hidden) pause();});

export const stage = {
  begin(plan,midi,index) {
    const shapes = plan.map(g=>g.targets);
    const lips = shapes.filter(t=>Number.isFinite(t.jaw)).map(t=>
      Math.max(.18,Math.min(.84,.18+.23*t.jaw+.14*(t.lipAp??.5))));
    note = {start:performance.now(),midi,lips:lips.length?lips:[.45],
      closed:shapes.some(t=>t.lipAp<0),side:Math.floor(index/2)%2?-1:1};
    if (session?.ready) session.performing = true;
    if (!raf) {
      last = note.start-16;
      raf = requestAnimationFrame(tick);
    }
  },
  end(){ note = null; },
  disconnect
};
