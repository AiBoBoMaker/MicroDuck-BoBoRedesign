import {automaticPitch, followKey, stopBacking} from './backing.js';
import {stage} from './stage.js';
import {planner} from './voice.js';

const get = id => document.getElementById(id);
const lyrics = get('lyrics'), words = get('words'), start = get('start');
const keys = new Map();
const easy = get('easy');
const manualTips = get('tips').textContent;
function updateTips() {
  const track = get('track').value;
  const guide = !track || track === 'canon.mp3' ? '按卡农歌词顺序定音' : '跟随伴奏当前音高';
  get('tips').textContent = easy.checked
    ? guide + ' · 字母、数字、标点或空格都能唱 · 按住延音 · 退格回退 · Esc 停止'
    : manualTips;
}
easy.onchange = updateTips;
get('track').addEventListener('change',updateTips);
updateTips();
let call, module, context, node, gain, active, tag = 0;
let syllables = [], cursor = 0;
const status = message => { get('status').textContent = message; };

async function dictionary(name) {
  const response = await fetch(name + '.txt.gz');
  if (!response.ok) throw Error('找不到词典 ' + name);
  return new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).text();
}

const repeat = get('repeat');
function wrapLyrics() {
  if (repeat.checked && cursor >= syllables.length) cursor = 0;
}
repeat.onchange = show;
function show() {
  if (!active) wrapLyrics();
  const position = active?.index ?? cursor;
  Array.from(words.children).forEach((word, i) => {
    word.className = i === position ? 'next' : i < position ? 'done' : '';
  });
  const word = words.children[position];
  if (word) words.scrollLeft = word.offsetLeft - words.offsetLeft - words.clientWidth / 3;
  status(!syllables.length ? '请输入可发音的文字' :
    !word ? '唱完了，点「从头开始」再来一次' :
    (active ? '正在唱 ' : '下一音 ') + word.textContent + ' · ' + (position+1) + '/' + syllables.length);
}

function stop() {
  stage.end();
  node?.port.postMessage({stop:true});
  active?.button.classList.remove('down');
  active = null;
  get('note').textContent = '—';
}

function seek(index) {
  stop();
  cursor = Math.max(0, Math.min(index, syllables.length));
  show();
}

function parse() {
  if (!call) return;
  stop();
  words.replaceChildren();
  syllables = call('lyricsToSyllables', {text:lyrics.value}).filter(s => s.nucleus && !s.melisma);
  syllables.forEach((s, i) => {
    const button = document.createElement('button');
    button.textContent = s.text;
    button.onclick = () => seek(i);
    words.append(button);
  });
  seek(0);
}

async function load() {
  if (!window.isSecureContext || !window.AudioWorkletNode || !window.DecompressionStream)
    throw Error('请用新版 Chrome 打开本机 127.0.0.1 中控');
  const [bytes, zh, en] = await Promise.all([
    fetch('chimera.wasm').then(r => r.arrayBuffer()), dictionary('mandarin'), dictionary('cmudict')
  ]);
  module = await WebAssembly.compile(bytes);
  call = planner(module);
  call('zhLoad', {text:zh});
  call('g2pLoad', {text:en});
  parse();
  start.disabled = false;
  start.textContent = '▶ 开启演唱';
}

function adjustVolume() {
  if (gain) gain.gain.setTargetAtTime(get('volume').value / 100, context.currentTime, .01);
}

start.onclick = async () => {
  start.disabled = true;
  try {
    context = new AudioContext({latencyHint:'interactive'});
    await context.resume();
    await context.audioWorklet.addModule('processor.js');
    const voice = new AudioWorkletNode(context,'bobo-singer',{
      numberOfInputs:0, outputChannelCount:[1], processorOptions:module
    });
    gain = context.createGain();
    adjustVolume();
    voice.connect(gain).connect(context.destination);
    voice.onprocessorerror = () => {
      stop();
      node = null;
      status('引擎异常，请刷新页面');
    };
    voice.port.onmessage = () => {
      node = voice;
      start.textContent = '● 演唱已开启';
      show();
    };
  } catch (e) {
    await context?.close();
    start.disabled = false;
    status('无法开启发声：' + e.message);
  }
};

function press(key, id, shift) {
  if (!node) return status('请先开启演唱');
  wrapLyrics();
  if (cursor >= syllables.length) return;
  if (context.state !== 'running') context.resume();
  const midi = easy.checked ? automaticPitch(cursor) : keys.get(key).pitch + (shift ? 12 : 0);
  const {button} = easy.checked ? [...keys.values()].find(k => k.pitch === midi) : keys.get(key);
  const syl = syllables[cursor];
  const tone = get('tone').value;
  const body = {female:Number(tone === 'female'), child:Number(tone === 'child')};
  tag += 2;
  const options = {body, tag, vibrato:Number(get('vibrato').value)};
  if (active) options.legatoFrom = {syl:active.syl, midi:active.midi};
  const plan = call('planNoteOn', {syl, midi, options});
  active?.button.classList.remove('down');
  followKey();
  stage.begin(plan, midi, cursor);
  active = {id, button, index:cursor++, syl, midi, body, tag};
  node.port.postMessage({body, plan});
  button.classList.add('down');
  get('note').textContent = noteName(midi);
  show();
}

function release(id) {
  if (active?.id !== id) return;
  stage.end();
  const {syl, midi, body, tag, button} = active;
  node.port.postMessage({tag, plan:call('planNoteOff', {syl, midi, body})});
  button.classList.remove('down');
  active = null;
  get('note').textContent = '—';
  show();
}

function noteName(n) {
  return 'C C♯ D D♯ E F F♯ G G♯ A A♯ B'.split(' ')[n%12] + (Math.floor(n/12)-1);
}
let white = 0;
[...'AWSEDFTGYHUJKOLP;'].forEach((letter, i) => {
  const code = letter === ';' ? 'Semicolon' : 'Key' + letter;
  const button = document.createElement('button');
  const pitch = 60+i;
  button.textContent = letter;
  const name = document.createElement('small');
  name.textContent = noteName(pitch);
  button.append(name);
  if (name.textContent.includes('♯')) {
    button.className = 'black';
    button.style.left = white * 10 + '%';
  } else white++;
  keys.set(code, {button,pitch});
  get('keys').append(button);
  button.onpointerdown = e => {
    if (e.button !== 0) return;
    button.focus({preventScroll:true});
    button.setPointerCapture(e.pointerId);
    press(code, e.pointerId, e.shiftKey);
  };
  button.onlostpointercapture = e => release(e.pointerId);
});

window.addEventListener('keydown', e => {
  if (e.code === 'Escape') { stopBacking(); stage.disconnect(); seek(cursor); return; }
  if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey || e.target === lyrics) return;
  const code = e.code;
  const guided = easy.checked && (e.key.length === 1 || /^Key[A-Z]$|^Digit[0-9]$/.test(code));
  if (!guided && !keys.has(code) && !['Space','Backspace','Escape'].includes(code)) return;
  e.preventDefault();
  if (e.repeat) return;
  if (guided || keys.has(code)) press(code,code,e.shiftKey);
  else if (code === 'Backspace' && repeat.checked && cursor === 0) seek(syllables.length-1);
  else seek(cursor + (code === 'Space' ? 1 : -1));
});
window.addEventListener('keyup', e => release(e.code));
document.addEventListener('bobo-suspend', () => {
  stopBacking();
  stage.disconnect();
  seek(cursor);
});
window.addEventListener('blur', () => seek(cursor));
lyrics.oninput = parse;
lyrics.onkeydown = e => {
  if (e.code !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
  e.preventDefault();
  if (e.repeat) return;
  lyrics.blur();
  if (!node && !start.disabled) start.click();
};
get('volume').oninput = adjustVolume;
get('reset').onclick = () => { stopBacking(); seek(0); };
load().catch(e => { start.textContent = '加载失败'; status(e.message); });
