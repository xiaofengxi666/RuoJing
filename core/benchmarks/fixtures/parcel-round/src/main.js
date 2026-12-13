import {createHarborAudio} from './audio.js';
import {createRound} from './round.js';

window.__ruojingReady = false;
const config = await (await fetch(new URL('../tuning.json', import.meta.url))).json();
const settings = Object.fromEntries(config.parameters.map(p => [p.id, p.value]));
const round = createRound(settings);
const audio = createHarborAudio(settings);
const byId = id => document.getElementById(id);
const labels = {ready: '等待开工', loading: '装箱中', delivered: '已交货'};
function render() {
  const {phase, count, score, capacity} = round.inspect();
  byId('status').textContent = labels[phase];
  byId('count').textContent = count;
  byId('score').textContent = score;
  byId('start').disabled = phase !== 'ready';
  byId('deliver').disabled = phase !== 'loading' || count < capacity;
  byId('collect').disabled = phase !== 'loading' || count >= capacity;
}
function collect() {
  if (round.collect()) audio.pickup();
  render();
}
function deliver() { round.deliver(); render(); }
function restart() { round.reset(); render(); }
byId('start').onclick = () => { round.start(); void audio.start(); render(); };
byId('collect').onclick = collect;
byId('deliver').onclick = deliver;
byId('restart').onclick = restart;
byId('toggle').onclick = event => {
  const muted = audio.toggle();
  event.currentTarget.textContent = muted ? '恢复声音' : '静音';
  event.currentTarget.setAttribute('aria-pressed', String(muted));
};
document.addEventListener('keydown', event => {
  const command = {Space: collect, KeyD: deliver, KeyR: restart}[event.code];
  if (!command || event.repeat) return;
  event.preventDefault();
  command();
});
window.__ruojingInspect = round.inspect;
render();
window.__ruojingReady = true;
