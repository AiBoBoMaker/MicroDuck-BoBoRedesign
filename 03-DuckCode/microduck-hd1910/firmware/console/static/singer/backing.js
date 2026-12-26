import {guidedPitch} from './pitch-guide.js';
const track = document.getElementById('track');
const toggle = document.getElementById('listen');
const volume = document.getElementById('mix');
const player = new Audio();
player.loop = true;
let armed = false;
volume.oninput = () => { player.volume = Number(volume.value) / 100; };
volume.oninput();

function paint() {
  toggle.disabled = !track.value;
  toggle.textContent = player.paused ? '▶ 播放伴奏' : 'Ⅱ 暂停伴奏';
  toggle.setAttribute('aria-pressed', String(!player.paused));
}
function play() {
  armed = false;
  player.play().catch(error => {
    if (error.name !== 'AbortError') toggle.textContent = '播放失败，点击重试';
  });
}
export function stopBacking() {
  player.pause();
  player.currentTime = 0;
  armed = !!track.value;
  paint();
}
export function followKey() {
  if (armed) play();
}
const canon = document.getElementById('canon');
const cue = document.getElementById('cue');
const fill = document.getElementById('useLyrics');
let lines = [];
function displayLine() {
  if (canon.hidden || !lines.length) return;
  const current = lines.findLast(line => line.time <= player.currentTime);
  cue.textContent = (current || lines[0]).text;
}
player.ontimeupdate = displayLine;
async function loadLyrics() {
  const response = await fetch('canon.lrc');
  if (!response.ok) throw Error();
  lines = [...(await response.text()).matchAll(/^\[(\d+):(\d+\.\d+)\](.+)$/gm)]
    .map(([,m,s,text]) => ({time:Number(m)*60+Number(s),text}));
  if (!lines.length) throw Error();
  displayLine();
  fill.disabled = false;
}
fill.onclick = () => {
  const lyrics = document.getElementById('lyrics');
  if (lyrics.value.trim() && lyrics.value !== lyrics.defaultValue && !confirm('替换当前歌词？')) return;
  stopBacking();
  lyrics.value = lines.map(line=>line.text).join('\n');
  lyrics.dispatchEvent(new Event('input'));
  displayLine();
};
track.onchange = () => {
  canon.hidden = track.value !== 'canon.mp3';
  if (!canon.hidden && !lines.length) loadLyrics().catch(()=>{cue.textContent='提词加载失败';});
  stopBacking();
  if (track.value) player.src = track.value;
  else player.removeAttribute('src');
  player.load();
};
toggle.onclick = () => {
  if (player.paused) play();
  else player.pause();
};
player.onplaying = player.onpause = paint;
window.addEventListener('pagehide', stopBacking);
window.addEventListener('blur', stopBacking);
document.addEventListener('visibilitychange', () => { if (document.hidden) stopBacking(); });
paint();

export function automaticPitch(index) {
  return guidedPitch(track.value, player.currentTime, index);
}
