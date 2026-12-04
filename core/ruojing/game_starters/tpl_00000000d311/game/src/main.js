import rules from './rules.json' with { type: 'json' };
import { boostWindow, choicesAt, createEnvironment, inspectRound, maxCharge, newRound, places, startRound, stepRound, tickRate, trails } from './logic.js';
import { mapRenderer } from './map.js';
import { courierAudio } from './audio.js';

const get = id => document.getElementById(id);
const canvas = get('map');
const drawMap = mapRenderer(canvas);
const audio = courierAudio();
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
const stepMs = 1000 / tickRate;
const inputKeys = {
  ArrowUp: 'up', KeyW: 'up', ArrowDown: 'down', KeyS: 'down',
  ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right', Space: 'boost',
};
const held = new Map();
const pending = [];
const pads = [...document.querySelectorAll('[data-direction]')];
const boost = get('boost');
const sound = get('sound');
const timer = get('time');
const counter = get('delivery-count');
const notice = get('notice');
const stopList = get('stops');
const charge = get('charge');
let round = newRound(rules);
let previousPosition = round.position;
let effects = [];
let cue = { message: '', until: 0 };
let lastFrame = 0;
let accumulated = 0;

get('brief').textContent = `在 ${rules.time_limit} 秒内投递 ${rules.delivery_goal} 封信。`;
window.__ruojingInspect = () => ({ ...inspectRound(round), audioEnabled: audio.enabled });
window.__rj = createEnvironment(rules);
window.__ruojingSelfTests = () => [
  { name: '电量在容量范围内', passed: round.charge >= 0 && round.charge <= maxCharge },
  { name: '每个邮筒只计一次', passed: new Set(round.delivered).size === round.delivered.length },
  { name: '已投递邮筒属于当前订单', passed: round.delivered.every(stop => round.activeStops.includes(stop)) },
];

function updateMessage() {
  let message;
  if (round.phase === 'ready') message = '已备好今日的信';
  else if (round.phase === 'won') message = '今日投递完成';
  else if (round.phase === 'lost') message = '送信时间已到';
  else if (boostWindow(round)) message = '现在冲刺，越过泥地';
  else if (round.ride?.slip > 0) message = '车轮打滑，正在恢复';
  else if (cue.until > round.tick) message = cue.message;
  else if (round.ride && trails[round.ride.trail].shortcut && !round.ride.clean && !round.ride.missed) message = '等冲刺按钮亮起';
  else if (!round.ride && round.node === 'spring') message = '→ 石脊长坡　↓ 泥地近路';
  else if (!round.ride && round.node === 'bridge') message = '← 泥地近路　↑ 石脊长坡';
  else if (round.ride) message = '驶向' + places[round.ride.to].name;
  else message = places[round.node].name + ' · 按方向选路';
  if (notice.textContent !== message) notice.textContent = message;
}

function syncHud(previous) {
  const { phase, secondsLeft, delivered, goal } = inspectRound(round);
  const seconds = String(secondsLeft % 60).padStart(2, '0');
  const minutes = String(Math.floor(secondsLeft / 60)).padStart(2, '0');
  const timeText = `${minutes}:${seconds}`;
  if (timer.textContent !== timeText) timer.textContent = timeText;
  timer.classList.toggle('urgent', phase === 'playing' && secondsLeft <= 10);
  const inWindow = boostWindow(round);
  const boosting = round.tick < round.boostedUntil;
  if (!previous || inWindow !== boostWindow(previous)) boost.dataset.window = inWindow;
  if (!previous || boosting !== (previous.tick < previous.boostedUntil)) boost.dataset.active = boosting;
  if (!previous || previous.phase !== phase || previous.charge !== round.charge) {
    boost.disabled = phase !== 'playing' || !round.charge;
    charge.textContent = `${round.charge}/${maxCharge}`;
  }
  const exits = choicesAt(round);
  if (!previous || previous.phase !== phase || choicesAt(previous) !== exits) {
    for (const pad of pads) {
      pad.dataset.exit = Object.hasOwn(exits, pad.dataset.direction);
      pad.disabled = phase !== 'playing';
    }
  }
  updateMessage();
  if (previous?.delivered === round.delivered && previous.phase === phase) return;
  counter.textContent = `${delivered}/${goal}`;
  stopList.replaceChildren(...round.activeStops.map(stop => {
    const item = document.createElement('li');
    const mark = document.createElement('mark');
    const sent = round.delivered.includes(stop);
    item.dataset.sent = sent;
    mark.textContent = sent ? '✓' : '✉';
    mark.setAttribute('aria-label', sent ? '已送达' : '待投递');
    item.append(mark, places[stop].name);
    return item;
  }));
}

function showPhase() {
  get('intro').hidden = round.phase !== 'ready';
  const finish = get('finish');
  finish.hidden = round.phase !== 'won' && round.phase !== 'lost';
  if (!finish.hidden) {
    const { stars, delivered, goal, secondsLeft, parSeconds, cleanShortcuts, skids } = inspectRound(round);
    get('result-title').textContent = round.phase === 'won' ? '信已送达' : '邮局收工了';
    const rating = get('result-stars');
    rating.hidden = round.phase === 'lost';
    rating.textContent = '★'.repeat(stars) + '☆'.repeat(3 - stars);
    rating.setAttribute('aria-label', `评级 ${stars}/3 星`);
    const outcome = [`送达 ${delivered}/${goal} 封`, `剩余 ${secondsLeft} 秒`];
    if (cleanShortcuts) outcome.push(`干净通过近路 ${cleanShortcuts} 次`);
    if (skids) outcome.push(`打滑 ${skids} 次`);
    get('result-detail').textContent = outcome.join(' · ');
    const hint = get('result-hint');
    hint.hidden = round.phase === 'lost' || stars === 3;
    hint.textContent = `三星目标：${parSeconds} 秒内送完，至少一次冲过泥地，全程不打滑。`;
    get('restart').focus({ preventScroll: true });
  }
}

function clearInput() {
  held.clear();
  pending.length = 0;
  for (const pad of pads) delete pad.dataset.held;
}

function begin() {
  if (round.phase === 'playing') return;
  round = startRound(rules);
  previousPosition = round.position;
  effects = [];
  cue = { message: '', until: 0 };
  clearInput();
  accumulated = 0;
  lastFrame = performance.now();
  syncHud();
  showPhase();
  canvas.focus({ preventScroll: true });
  requestAnimationFrame(frame);
}

function nextAction() {
  if (pending.length) return pending.shift();
  if (!round.ride && !round.queued) return [...held.values()].at(-1);
}

function feedback(time) {
  const { event, delivered, tick, position } = round;
  if (event === 'delivery' || event === 'clean' || event === 'skid') {
    effects.push({ type: event, x: position.x, y: position.y, since: time });
  }
  if (event === 'delivery') cue = { message: `已送达${places[delivered.at(-1)].name}`, until: tick + 46 };
  if (event === 'clean') cue = { message: '成功穿过泥地', until: tick + 55 };
  if (event === 'miss') cue = { message: '时机偏了，等按钮亮起再冲刺', until: tick + 50 };
  audio.cue(event);
}

function frame(time) {
  accumulated += Math.max(0, time - lastFrame);
  lastFrame = time;
  const previous = round;
  while (accumulated >= stepMs && round.phase === 'playing') {
    accumulated -= stepMs;
    previousPosition = round.position;
    round = stepRound(round, nextAction());
    if (round.event) feedback(time);
  }
  if (round !== previous) syncHud(previous);
  effects = effects.filter(effect => time - effect.since < 780);
  const interpolation = reducedMotion.matches || round.phase !== 'playing' ? 1 : Math.min(1, accumulated / stepMs);
  const position = {
    x: previousPosition.x + (round.position.x - previousPosition.x) * interpolation,
    y: previousPosition.y + (round.position.y - previousPosition.y) * interpolation,
  };
  drawMap(round, position, effects, time, reducedMotion.matches);
  if (round.phase !== 'playing') {
    clearInput();
    audio.cue(round.phase);
    showPhase();
    return;
  }
  audio.update(round.deadline - round.tick <= tickRate * 10);
  requestAnimationFrame(frame);
}

function press(token, action) {
  if (round.phase !== 'playing' || held.has(token)) return;
  if (action !== 'boost') held.set(token, action);
  if (pending.length < 3) pending.push(action);
}

window.addEventListener('keydown', event => {
  if (round.phase !== 'playing' || !Object.hasOwn(inputKeys, event.code) || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.code === 'Space' && event.target instanceof HTMLButtonElement) return;
  event.preventDefault();
  if (!event.repeat) press(event.code, inputKeys[event.code]);
});
window.addEventListener('keyup', event => held.delete(event.code));
window.addEventListener('blur', clearInput);
document.addEventListener('visibilitychange', () => { if (document.hidden) clearInput(); });
for (const pad of pads) {
  pad.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    pad.setPointerCapture(event.pointerId);
    pad.dataset.held = 'true';
    press(event.pointerId, pad.dataset.direction);
  });
  pad.addEventListener('lostpointercapture', event => {
    held.delete(event.pointerId);
    delete pad.dataset.held;
  });
  pad.addEventListener('click', event => {
    if (event.detail === 0) press(null, pad.dataset.direction);
    held.delete(null);
  });
}

boost.addEventListener('click', () => press(null, 'boost'));
sound.addEventListener('click', async () => {
  const enabled = await audio.toggle();
  sound.setAttribute('aria-pressed', String(enabled));
  sound.textContent = enabled ? '声音开' : '声音关';
});
get('start').addEventListener('click', begin);
get('restart').addEventListener('click', begin);
syncHud();
showPhase();
drawMap(round, round.position, effects, 0, reducedMotion.matches);
window.__ruojingReady = true;
