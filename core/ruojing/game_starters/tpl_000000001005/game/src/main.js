import {action, element, loadStarter, mount} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: spring} = await loadStarter({
  art: 'assets/spring-valve.svg', notes: [196, 261, 329, 294, 174, 261, 349, 329],
});

const ports = [2, 12, 6, 7, 5, 9, 3, 3, 8];
const starts = [0, 3, 1, 2, 3, 1, 2, 3, 0];
const fixed = new Set([0, 8]);
const directions = [
  {bit: 1, back: 4, dx: 0, dy: -1}, {bit: 2, back: 8, dx: 1, dy: 0},
  {bit: 4, back: 1, dx: 0, dy: 1}, {bit: 8, back: 2, dx: -1, dy: 0},
];

function layout(rotations) {
  return ports.map((value, i) => ((value << rotations[i]) | (value >> (4 - rotations[i]))) & 15);
}

function connected(tiles) {
  const visited = new Map([[0, 0]]);
  for (const [index, distance] of visited) {
    if (distance >= tuning.pressure_range) continue;
    for (const {bit, back, dx, dy} of directions) {
      if (!(tiles[index] & bit)) continue;
      const x = index % 3 + dx;
      const y = Math.floor(index / 3) + dy;
      const next = x + y * 3;
      if (x >= 0 && x < 3 && y >= 0 && y < 3 && (tiles[next] & back) && !visited.has(next)) {
        visited.set(next, distance + 1);
      }
    }
  }
  return visited;
}

mount({
  production,
  create: () => ({turns: 0, rotations: starts}),
  step(s, id) {
    const index = Number(id.slice(5));
    if (!id.startsWith('pipe-') || !Number.isInteger(index) || index < 0 || index >= ports.length || fixed.has(index)) return s;
    const rotations = s.rotations.map((value, i) => i === index ? (value + tuning.rotation_step) % 4 : value);
    const turns = s.turns + 1;
    const wet = connected(layout(rotations));
    const irrigated = wet.has(8) && wet.size >= tuning.wet_goal;
    return {rotations, turns, phase: irrigated ? 'won' : turns >= tuning.turn_limit ? 'lost' : 'playing'};
  },
  hud: s => [['转动', s.turns + ' / ' + tuning.turn_limit], ['通水', connected(layout(s.rotations)).size + ' 格']],
  draw(s) {
    const tiles = layout(s.rotations);
    const visited = connected(tiles);
    const cells = tiles.map((ports, index) => {
      const water = visited.has(index);
      const style = 'tile pipe' + (water ? ' wet' : '') + (fixed.has(index) ? ' fixture' : '');
      const spokes = directions.filter(d => ports & d.bit).map(d => element('span', 'spoke spoke-' + d.bit));
      const valve = index === 0 ? spring.cloneNode() : null;
      if (valve) { valve.className = 'piece-art'; valve.alt = '泉眼阀门'; }
      const joint = element('span', 'joint', valve ?? (index === 8 ? '苗' : ''));
      if (fixed.has(index)) return element('div', style, ...spokes, joint);
      return action('pipe-' + index, element('span', 'pipe-shape', ...spokes, joint), {
        className: style, name: '旋转第 ' + (index + 1) + ' 格管件',
      });
    });
    return element('div', 'pipe-field', element('div', 'board pipes', ...cells));
  },
  status: (s, mode) => ({menu: `在 ${tuning.turn_limit} 次旋转内把水送到苗圃。`, won: '苗床开始灌水。', lost: '阀门关闭，灌溉要求尚未达成。'})[mode]
    ?? '水压已到 ' + connected(layout(s.rotations)).size + ' 格',
  inspect: s => ({turns: s.turns, wet: connected(layout(s.rotations)).size, irrigated: connected(layout(s.rotations)).has(8)}),
});
