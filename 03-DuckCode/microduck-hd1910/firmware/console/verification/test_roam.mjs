import assert from 'node:assert/strict';
import {ControlPanel} from '../static/control.js';

globalThis.document={hidden:false};
const panel=Object.create(ControlPanel.prototype);
const sent=[];
Object.assign(panel,{
  connected:true,disabled:false,armed:false,sending:false,epoch:0,frames:[],
  pad:{buttons:new Set(),active:()=>false,reset(){}},options:{},
  s:{service_sample_fresh:true,bus:{homed:true,policy_enabled:true,
    native:{imu_ready:true,torque_state_confirmed:true}}},
  roamButton:{getClientRects:()=>[{}]},roamPhase:{},paint(){},
  async post(cmd){sent.push(cmd);return {roam_phase:'慢走'};}
});
assert.ok(panel.roamReady());
panel.s.bus.native.imu_ready=false;
assert.ok(!panel.roamReady());
panel.s.bus.native.imu_ready=true;
panel.real=true;
panel.disabled=true;
assert.ok(panel.roamReady(),'idle connected gamepad permits explicit roam');
panel.s.bus.homed=false;
assert.match(panel.roamBlock(),/HOME/);
panel.s.bus.homed=true;
panel.tick();
assert.equal(sent.length,0,'never start automatically');
panel.roam={pending:false};
await panel.roamPulse('start');
assert.equal(sent[0].frame.roam,'start');
assert.equal(panel.roamPhase.textContent,'慢走');
panel.tick();
panel.tick();
assert.equal(sent.length,2,'only one pulse in flight');
assert.equal(sent[1].frame.roam,'pulse');
document.hidden=true;
panel.tick();
assert.equal(sent[2].action,'webpad_close');
assert.equal(panel.roam,null);
document.hidden=false;
panel.tick();
assert.equal(sent.length,3,'never auto-resume');
panel.roam={pending:false};
panel.change(false);
assert.equal(sent[3].action,'webpad_close');
assert.equal(panel.roam,null);
console.log('Roam UI checks passed');
