import {action, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: boat} = await loadStarter({
  art: 'assets/moon-skiff.svg', notes: [196, 294, 247, 330, 220, 330, 294, 392],
  effect: id => ({left: 262, center: 330, right: 392, release: 523})[id],
});

const stars = [1, 0, 2, 1, 0];
const color = '#ffd06a';
let elapsed = 0;
let canvas;

function star(ctx, x, y, radius) {
  ctx.beginPath();
  for (let i = 0; i < 10; i++) {
    const angle = Math.PI * (i / 5 - .5);
    const r = i % 2 ? radius * .44 : radius;
    ctx.lineTo(x + Math.cos(angle) * r, y + Math.sin(angle) * r);
  }
  ctx.closePath();
  ctx.fill();
}

function render(s, ctx, t) {
  ctx.fillStyle = '#193d54'; ctx.fillRect(0, 0, 360, 410);
  ctx.fillStyle = '#7ab3c5';
  for (let i = 0; i < 48; i++) ctx.fillRect((i * 53) % 360, (i * i * 7) % 330, i % 4 ? 2 : 3, 2);
  ctx.fillStyle = '#93bcb0';
  ctx.beginPath(); ctx.moveTo(0, 300);
  ctx.lineTo(57, 241); ctx.lineTo(89, 279); ctx.lineTo(145, 236); ctx.lineTo(230, 295); ctx.lineTo(310, 246);
  ctx.lineTo(360, 266); ctx.lineTo(360, 410); ctx.lineTo(0, 410); ctx.closePath(); ctx.fill();
  ctx.fillStyle = '#277f83'; ctx.fillRect(0, 345, 360, 65);
  ctx.fillStyle = '#63b7ab';
  for (let i = 0; i < 15; i++) ctx.fillRect((i * 79) % 360, 350 + i * 4, 23, 2);
  if (s.round < tuning.rounds) {
    const x = 60 + stars[s.round] * 120;
    const y = 49 + t * 274;
    ctx.strokeStyle = '#a6cad0'; ctx.setLineDash([3, 8]); ctx.beginPath();
    ctx.moveTo(x, 71); ctx.lineTo(x, 333); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = color; star(ctx, x, y, 20);
  }
  const x = 60 + 120 * s.lane;
  ctx.drawImage(boat, x - 37, 315, 74, 54);
  for (let i = 0; i < s.caught; i++) {
    ctx.fillStyle = color; star(ctx, 28 + 27 * i, 384, 9);
  }
}

mount({
  production,
  create() { elapsed = 0; return {lane: tuning.starting_lane, round: 0, caught: 0, falling: false}; },
  keys: {ArrowLeft: 'left', ArrowDown: 'center', ArrowRight: 'right', Space: 'release'},
  hit: (next, before) => next.caught > before.caught,
  step(s, id) {
    if (id === 'release' && !s.falling) {
      elapsed = 0;
      return {...s, falling: true};
    }
    const lane = ['left', 'center', 'right'].indexOf(id);
    return lane >= 0 && lane !== s.lane ? {...s, lane} : s;
  },
  tick(s, dt) {
    if (!s.falling) return s;
    elapsed += dt;
    if (elapsed < tuning.fall_ms) {
      render(s, canvas.getContext('2d'), elapsed / tuning.fall_ms);
      return s;
    }
    const round = s.round + 1;
    const caught = s.caught + Number(s.lane === stars[s.round]);
    return {...s, round, caught, falling: false, phase: round < tuning.rounds ? 'playing' : caught >= tuning.catch_goal ? 'won' : 'lost'};
  },
  hud: s => [['星轨', s.round + ' / ' + tuning.rounds], ['接住', s.caught + ' / ' + tuning.catch_goal]],
  draw(s) {
    canvas ??= picture(360, 410, '月湾、星轨与接星船', () => {});
    render(s, canvas.getContext('2d'), s.falling ? Math.min(1, elapsed / tuning.fall_ms) : 0);
    return canvas;
  },
  controls: s => [
    action('left', '←', {name: '左侧星轨', pressed: s.lane === 0}),
    action('center', '↓', {name: '中央星轨', pressed: s.lane === 1}),
    action('right', '→', {name: '右侧星轨', pressed: s.lane === 2}),
    action('release', '引下星星', {disabled: s.falling, className: 'primary'}),
  ],
  status: (s, mode) => ({menu: `在星星落水前接住 ${tuning.catch_goal} 颗。`, won: '接到的星星点亮了回家的航道。', lost: '湾里还缺几颗星。'})[mode]
    ?? (s.falling ? '星星正在下落' : '下一颗星已就位'),
  inspect: s => ({lane: s.lane, round: s.round, caught: s.caught, falling: s.falling}),
});
