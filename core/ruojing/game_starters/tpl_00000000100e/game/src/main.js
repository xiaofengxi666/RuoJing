import {action, element, loadStarter, mount} from '../vendor/ruojing-starters/game.js';

const lake = ['#########', '#S..#..G#', '#.#.....#', '#...#...#', '##..##..#', '#.......#', '#########'];
const width = lake[0].length;
const cells = lake.join('');
const offsets = {left: -1, right: 1, up: -width, down: width};
const notes = {left: 294, right: 392, up: 523, down: 349};
const {tuning, production, image: skaterImage} = await loadStarter({art: 'assets/skater.svg', effect: id => notes[id]});

function skater() {
  const image = skaterImage.cloneNode();
  image.className = 'skater';
  image.alt = '滑冰信使';
  image.draggable = false;
  return image;
}

mount({
  production,
  create: () => ({at: cells.indexOf('S'), trail: [], slides: 0, spent: 0}),
  keys: {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down'},
  step(s, id) {
    const offset = offsets[id];
    if (!offset) return s;
    let at = s.at;
    const trail = [];
    while (cells[at + offset] !== '#' && trail.length < tuning.glide_range) {
      at += offset;
      trail.push(at);
      if (cells[at] === 'G') break;
    }
    if (at === s.at && tuning.wall_cost === 0) return s;
    const slides = s.slides + 1;
    const cost = trail.length ? Math.max(.25, 1 - (trail.length >= 3 ? tuning.long_slide_bonus : 0)) : tuning.wall_cost;
    const spent = s.spent + cost;
    return {at, trail, slides, spent, phase: cells[at] === 'G' ? 'won' : spent >= tuning.slide_limit ? 'lost' : 'playing'};
  },
  hud: s => [['消耗', s.spent + ' / ' + tuning.slide_limit], ['停靠', cells[s.at] === 'G' ? '抵达' : '途中']],
  draw(s) {
    return element('div', 'ice-field', element('div', 'board ice-board',
      ...[...cells].map((tile, i) => {
        const kind = tile === '#' ? ' bank' : tile === 'G' ? ' finish' : tile === 'S' ? ' launch' : '';
        return element('div', 'tile floe' + kind + (s.trail.includes(i) ? ' trace' : ''),
          i === s.at ? skater() : tile === 'G' ? '旗' : null);
      })));
  },
  controls: () => [
    action('left', '←', {name: '向左滑'}), action('up', '↑', {name: '向上滑'}),
    action('down', '↓', {name: '向下滑'}), action('right', '→', {name: '向右滑'}),
  ],
  status: (s, mode) => ({menu: '计算停靠点，在滑行额度用尽前抵达旗标。', won: '送达旗标。', lost: '滑行额度已用尽。'})[mode]
    ?? (s.slides ? '滑过 ' + s.trail.length + ' 格' : '选择滑行方向'),
  inspect: s => ({position: s.at, slides: s.slides, spent: s.spent, reached: cells[s.at] === 'G'}),
});
