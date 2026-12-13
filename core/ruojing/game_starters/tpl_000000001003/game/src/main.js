import {action, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: glider} = await loadStarter({
  art: 'assets/glider.svg', notes: [220, 294, 349, 440, 196, 262, 330, 392],
  effect: (_, next, previous) => next.hits > previous.hits ? 165 : next.lift > previous.lift ? 523 : 330,
});

const route = [
  {trees: [1, 3], lift: 0}, {trees: [0, 3], lift: 1}, {trees: [0, 1], lift: 2},
  {trees: [0, 2], lift: 3}, {trees: [0, 3], lift: 2}, {trees: [1, 3], lift: 2},
];
const columns = 4;
const directions = {left: -1, ahead: 0, right: 1};
const integrity = s => Math.max(0, tuning.wing_strength - s.hits);
let eventSeq = 0;
const events = [];

mount({
  production,
  create() {
    events.length = 0;
    return {lane: 1, leg: 0, lift: 0, hits: 0};
  },
  keys: {ArrowLeft: 'left', ArrowUp: 'ahead', ArrowRight: 'right'},
  step(state, id) {
    if (!Object.hasOwn(directions, id)) return state;
    const lane = state.lane + directions[id];
    if (lane < 0 || lane >= columns) return state;
    const segment = route[state.leg];
    const hits = state.hits + Number(segment.trees.includes(lane));
    const lift = state.lift + (segment.lift === lane ? tuning.gust_yield : 0);
    const leg = state.leg + 1;
    const finished = leg >= tuning.route_length;
    const phase = hits >= tuning.wing_strength || (finished && lift < tuning.lift_goal) ? 'lost' : finished ? 'won' : 'playing';
    const event = hits > state.hits ? 'tree_hit' : lift > state.lift ? 'updraft_caught' : 'clear_pass';
    events.push({seq: ++eventSeq, event, leg, lane});
    if (events.length > 32) events.shift();
    return {lane, leg, lift, hits, phase};
  },
  hud: s => [['航段', s.leg + ' / ' + tuning.route_length], ['气流', s.lift + ' / ' + tuning.lift_goal], ['机翼', integrity(s)]],
  draw(s) {
    return picture(360, 407, '俯视林间航线，绿色树冠和金色上升气流', ctx => {
      ctx.fillStyle = '#f4ce86'; ctx.fillRect(0, 0, 360, 407);
      const cell = 79;
      ctx.fillStyle = '#d6df9f'; ctx.fillRect(22, 0, columns * cell, 407);
      for (let i = 0; i < 4; i++) {
        ctx.fillStyle = i % 2 ? '#bbd390' : '#cedc9b';
        ctx.fillRect(22 + i * cell, 0, cell, 407);
      }
      for (let offset = 4; offset >= 0; offset--) {
        const row = s.leg + offset < tuning.route_length ? route[s.leg + offset] : null;
        const y = 275 - offset * 59;
        ctx.strokeStyle = '#6f9c6d'; ctx.setLineDash([5, 6]);
        ctx.beginPath(); ctx.moveTo(22, y + 30); ctx.lineTo(338, y + 30); ctx.stroke();
        ctx.setLineDash([]);
        if (!row) continue;
        for (const i of row.trees) {
          const x = 61 + i * cell;
          ctx.fillStyle = '#447449'; ctx.beginPath(); ctx.ellipse(x + 4, y + 6, 23, 21, .2, 0, 7); ctx.fill();
          ctx.fillStyle = '#196052'; ctx.beginPath(); ctx.ellipse(x, y - 1, 23, 17, .3, 0, 7); ctx.fill();
          ctx.fillStyle = '#63a472'; ctx.beginPath(); ctx.ellipse(x - 7, y - 7, 11, 7, -.2, 0, 7); ctx.fill();
        }
        const x = 61 + row.lift * cell;
        ctx.fillStyle = '#bd600a';
        ctx.font = 'bold 29px system-ui'; ctx.textAlign = 'center';
        ctx.fillText('↑', x, y + 10);
      }
      ctx.translate(61 + s.lane * cell, 351);
      ctx.fillStyle = '#6e9c72'; ctx.beginPath(); ctx.ellipse(5, 11, 30, 13, 0, 0, 7); ctx.fill();
      ctx.drawImage(glider, -36, -36, 72, 64);
    });
  },
  controls: s => [
    action('left', '←', {name: '向左滑翔', disabled: s.lane === 0}),
    action('ahead', '↑', {name: '向前滑翔'}),
    action('right', '→', {name: '向右滑翔', disabled: s.lane === columns - 1}),
  ],
  status: (s, mode) => ({menu: `穿越林道，获得至少 ${tuning.lift_goal} 点气流。`, lost: integrity(s) ? '气流不足，纸翼落在林边。' : '机翼撞坏，滑翔结束。',
    won: '纸翼飞出了林道。'})[mode] ?? '下一航段',
  inspect: s => ({lane: s.lane, leg: s.leg, lift: s.lift, integrity: integrity(s), event_seq: eventSeq, events: events.slice()}),
});
