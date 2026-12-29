import assert from 'node:assert/strict';
import {PadBindings} from '../static/pad-bindings.js';
class Node {
  constructor(){this.children=[];this.dataset={};this.nodes=new Map();}
  append(...items){this.children.push(...items);}
  add(option){this.append(option);}
  replaceChildren(){this.children=[];}
  setAttribute(){}
  querySelector(s){if(!this.nodes.has(s))this.nodes.set(s,new Node());return this.nodes.get(s);}
}
globalThis.document={createElement:()=>new Node()};
globalThis.Option=class {constructor(text,value){Object.assign(this,{text,value});}};
const panel={root:new Node(),connected:true,cfg:{service_enabled:true},options:{},client:'abc',
  servicePaused:()=>false,s:{service_sample_fresh:true,bus:{phase:'control',mode:'motion',policy_enabled:false}},
  paint(){map.paint();},async post({frame:{mapping}}){
    const bindings=[...map.rows.keys()].map(button=>({button,skill:button===mapping.button?mapping.skill||'roulade':'roulade',overridden:!!mapping.skill&&button===mapping.button}));
    return {mapping:{bindings,skills:['roulade','bow','sit_toggle']}};
  }};
const map=new PadBindings(panel,()=>true);
map.client=panel.client;
await map.load();
assert.equal(map.rows.size,8);
assert.ok(!map.rows.has('y')&&!map.rows.has('rt'));
const up=map.rows.get('dpad_up');
up.select.value='bow';up.select.onchange();
assert.equal(up.save.disabled,false);
await up.save.onclick();
assert.equal(up.select.value,'bow');
assert.equal(up.reset.disabled,false);
assert.equal(up.pad.dataset.unavailable,'false');
panel.s.bus.policy_enabled=true;
map.paint();
assert.equal(up.reset.disabled,false);
const a=map.rows.get('a');
a.select.value='sit_toggle';a.select.onchange();
await map.load();
assert.equal(a.select.value,'sit_toggle');
assert.equal(map.commit.disabled,false);
await map.commit.onclick();
assert.equal(map.support.get('a').skill,'sit_toggle');
assert.equal(map.commit.disabled,true);
panel.s.bus.policy_enabled=false;
await up.reset.onclick();
assert.equal(up.select.value,'roulade');
console.log('Pad mapping UI passed');
