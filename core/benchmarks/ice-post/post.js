const levels = [
  {name: '远岸', ridges: [1], destination: 3, hint: '等一拍冻硬雪脊，再向右滑过。停在亮灯的小屋下方，向上投递。'},
  {name: '雪湾', ridges: [1], destination: 1, hint: '邮灯移到近岸了。这次，能不能让雪脊帮你停一下？'},
  {name: '双岬', ridges: [1, 2], destination: 2, hint: '两道雪脊，一盏邮灯。最后一封信交给你了。'},
];
const element = id => document.getElementById(id);
const point = cell => 92 + cell * 191;
const buttons = ['start', 'next', 'restart'];
const keys = {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'post', Space: 'wait', KeyR: 'reset'};
let audio, muted = false;
let phase = 'menu', level = 0, position = 0, moves = 0, delivered = false, hard = false;

element('forest').innerHTML = Array.from({length: 39}, (_, index) => {
  const scale = .4 + (index * 13 % 21) / 30;
  return `<use href="#pine" transform="translate(${index * 21 - 8} ${193 - 88 * scale}) scale(${scale})"/>`;
}).join('');

function sound(from, to, length) {
  if (muted || !window.AudioContext) return;
  audio ??= new AudioContext();
  const oscillator = audio.createOscillator(), gain = audio.createGain(), now = audio.currentTime;
  oscillator.frequency.setValueAtTime(from, now);
  oscillator.frequency.exponentialRampToValueAtTime(to, now + length);
  gain.gain.setValueAtTime(.035, now);
  gain.gain.exponentialRampToValueAtTime(.001, now + length);
  oscillator.connect(gain).connect(audio.destination);
  oscillator.start();
  oscillator.stop(now + length);
}

function dock(cell) {
  const lit = cell === levels[level].destination;
  const windowColor = lit ? '#fff2a2' : '#29495b';
  return `<g transform="translate(${point(cell)} 201)">
    ${lit ? '<ellipse cy="-25" rx="96" ry="97" fill="url(#glow)"/>' : ''}
    <use href="#hut" color="${lit ? '#b84933' : '#507285'}"/>
    <path fill="${windowColor}" d="M-29-35h13v17h-13zM16-35h13v17H16zM-6-32H6v10H-6z"/>
    <path d="M0 9V91" stroke="${lit ? '#ffe892' : '#9bd4dc'}" stroke-dasharray="9 7" stroke-width="6"/>
    ${lit ? `<path d="M-10 75 0 62 10 75" fill="none" stroke="#ffe892" stroke-width="7"/>
      <rect x="-22" y="-133" rx="3" width="44" height="29" fill="#fff1bc"/>
      <path d="M-21-131 0-114 21-131" fill="none" stroke="#b7432c" stroke-width="4"/>` : ''}
  </g>`;
}

function render(message) {
  const route = levels[level];
  element('stop').textContent = `0${level + 1} / ${route.name}`;
  element('moves').textContent = `${moves} 步`;
  element('ice').textContent = hard ? '硬冰 · 滑过' : '软雪 · 刹停';
  element('docks').innerHTML = [1, 2, 3].map(dock).join('');
  element('ridges').innerHTML = route.ridges.map(cell =>
    `<use href="#${hard ? 'flat' : 'drift'}" x="${point(cell)}" y="316"/>`).join('');
  element('runner').classList.toggle('moving', moves > 0);
  element('runner').style.transform = `translate(${point(position)}px, ${delivered ? 215 : 316}px)`;
  element('scene').textContent = `从左到右有三间小屋，第${route.destination}间亮灯。第${route.ridges.join('、')}间下方是${hard ? '硬冰' : '软雪'}。信使在${position ? `第${position}间下方` : '岸边'}。`;
  element('hint').textContent = message || route.hint;
  const primary = phase === 'menu' ? 'start' : phase === 'won' ? 'restart' : delivered ? 'next' : null;
  element('actions').hidden = Boolean(primary);
  element('advance').hidden = !primary;
  element('reset').hidden = Boolean(primary);
  for (const id of buttons) element(id).hidden = id !== primary;
}

function arrive(next) {
  level = next;
  phase = 'playing';
  position = moves = 0;
  delivered = hard = false;
  render();
}

function act(id) {
  if (id === 'mute') {
    muted = !muted;
    element(id).setAttribute('aria-pressed', String(muted));
    element(id).textContent = muted ? '声音 · 关' : '声音 · 开';
    return;
  }
  if (id === 'start' || id === 'restart') return arrive(0);
  if (id === 'next') return arrive(level + 1);
  if (phase !== 'playing' || delivered) return;
  if (id === 'reset') return arrive(level);
  const route = levels[level];
  if (id === 'post') {
    if (position !== route.destination) {
      sound(210, 126, .18);
      return render('还没对准邮灯。看信封下方的金色虚线，先滑到那里。');
    }
    delivered = true;
    moves++;
    if (level === levels.length - 1) phase = 'won';
    sound(523, 1046, .35);
    return render(phase === 'won' ? '三封信都送到了。谢谢你，冬夜里的小信使。' : '信已送达。收好回执，看看下一封要寄去哪里。');
  }
  if (id === 'wait') {
    hard = !hard;
    moves++;
    sound(hard ? 392 : 587, hard ? 784 : 294, .23);
    return render(hard ? '雪脊冻平了。下一滑会穿过冰面，直到岸边。' : '浮雪又堆成了脊。下一滑会停在遇到的第一道雪脊上。');
  }
  const direction = id === 'right' ? 1 : -1;
  if (position + direction < 0 || position + direction > 3) return render('已经到岸了，可以往回滑。');
  const previous = position;
  do {
    position += direction;
  } while (position > 0 && position < 3 && (hard || !route.ridges.includes(position)));
  moves++;
  sound(440, 196, Math.abs(position - previous) > 1 ? .34 : .12);
  render(position === route.destination ? '邮灯就在上方。向上投递这封信。' :
    position === 3 ? '滑到最右岸了。若想中途停靠，先让冰面变软再往回滑。' :
    position === 0 ? route.hint : '雪脊接住了你。再滑一次就能离开它。');
}

document.querySelector('main').addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button) act(button.id);
});
window.addEventListener('keydown', event => {
  if (event.ctrlKey || event.altKey || event.metaKey) return;
  const id = event.code === 'Enter' ? buttons.find(name => !element(name).hidden) : keys[event.code];
  if (!id || (event.code === 'Enter' && event.target.closest('button:not([hidden])'))) return;
  event.preventDefault();
  if (!event.repeat) act(id);
});
window.__ruojingInspect = () => ({phase, level, position, moves, delivered, hard, destination: levels[level].destination});
render('天黑前，把三封信送到亮灯的邮局。左右滑行，停稳后向上投递。');
