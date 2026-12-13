import {action, element, loadStarter, mount} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: crateArt} = await loadStarter({
  art: 'assets/salt-crate.svg', notes: [147, 220, 196, 262, 165, 247, 220, 294],
  effect: (_, next, previous) => next.pushes > previous.pushes ? 247 : 330,
});

const yard = ['#######', '#     #', '# $ . #', '# $ . #', '#@    #', '#######'];
const width = yard[0].length;
const tiles = yard.join('');
const cells = [...tiles];
const docks = new Set(cells.flatMap((type, i) => type === '.' ? [i] : []));
const initialCrates = cells.flatMap((type, i) => type === '$' ? [i] : []);
const directions = {left: -1, right: 1, up: -width, down: width};
const parked = state => state.crates.filter(index => docks.has(index)).length;
const effort = s => (s.steps - s.pushes) * tuning.move_cost + s.pushes * tuning.push_cost;

const offsets = Object.values(directions);
const floor = index => index >= 0 && index < tiles.length && tiles[index] !== '#';
const solvable = new Map();
const stateKey = (position, crates) => `${position}:${[...crates].sort((left, right) => left - right)}`;

function canFinish(position, crates) {
  const start = stateKey(position, crates);
  if (solvable.has(start)) return solvable.get(start);
  const queue = [{position, crates}];
  const visited = new Set([start]);
  for (const current of queue) {
    if (parked(current) === docks.size) {
      solvable.set(start, true);
      return true;
    }
    const free = index => floor(index) && !current.crates.includes(index);
    const reachable = new Set([current.position]);
    for (const square of reachable) {
      for (const offset of offsets) {
        if (free(square + offset)) reachable.add(square + offset);
      }
    }
    for (const box of current.crates) {
      for (const offset of offsets) {
        if (!reachable.has(box - offset) || !free(box + offset)) continue;
        const moved = current.crates.map(index => index === box ? box + offset : index);
        const key = stateKey(box, moved);
        if (visited.has(key) || solvable.get(key) === false) continue;
        if (visited.size >= 4096) return true;
        visited.add(key);
        queue.push({position: box, crates: moved});
      }
    }
  }
  for (const key of visited) solvable.set(key, false);
  return false;
}

mount({
  production,
  create: () => ({position: tiles.indexOf('@'), crates: initialCrates, steps: 0, pushes: 0}),
  keys: {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', KeyR: 'reset-yard'},
  hit: (next, before) => next.pushes > before.pushes,
  step(s, id) {
    if (id === 'reset-yard') return {position: tiles.indexOf('@'), crates: initialCrates, steps: 0, pushes: 0};
    const offset = directions[id];
    if (!offset || !floor(s.position + offset)) return s;
    const position = s.position + offset;
    const pushing = s.crates.includes(position);
    const destination = position + offset;
    if (pushing && (!floor(destination) || s.crates.includes(destination))) return s;
    const crates = pushing ? s.crates.map(index => index === position ? destination : index) : s.crates;
    const next = {position, crates, steps: s.steps + 1, pushes: s.pushes + Number(pushing)};
    const stuck = tuning.strict_corners && pushing && !canFinish(position, crates);
    const phase = parked(next) === docks.size ? 'won' : stuck || effort(next) >= tuning.effort_limit ? 'lost' : 'playing';
    return {...next, phase};
  },
  hud: s => [['到位', parked(s) + ' / ' + docks.size], ['移步', s.steps],
    ['体力余量', Math.max(0, tuning.effort_limit - effort(s))]],
  draw(s) {
    return element('div', 'yard-frame', element('div', 'board yard',
      ...cells.map((type, i) => {
        const tile = element('div', 'tile yard-tile' + (type === '#' ? ' wall' : '') + (docks.has(i) ? ' dock' : ''));
        if (s.position === i) tile.append(element('span', 'worker'));
        if (s.crates.includes(i)) {
          const crate = crateArt.cloneNode();
          crate.className = 'piece-art salt-crate' + (docks.has(i) ? ' delivered' : '');
          crate.alt = docks.has(i) ? '已入位木箱' : '盐箱';
          tile.append(crate);
        }
        return tile;
      })));
  },
  controls: () => [
    action('left', '←', {name: '向左'}), action('up', '↑', {name: '向上'}),
    action('down', '↓', {name: '向下'}), action('right', '→', {name: '向右'}),
    action('reset-yard', '重置'),
  ],
  status: (s, mode) => ({menu: '把两箱盐推到白环货位。', playing: '盐仓', won: '两箱盐均已入位。',
    lost: effort(s) >= tuning.effort_limit ? '体力已用尽。' : '盐箱卡死，无法全部推到货位。'})[mode],
  inspect: s => ({steps: s.steps, pushes: s.pushes, parked: parked(s), position: s.position,
    energy: Math.max(0, tuning.effort_limit - effort(s))}),
});
