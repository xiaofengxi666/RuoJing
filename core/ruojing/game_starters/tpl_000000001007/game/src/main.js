import {action, element, loadStarter, mount} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: faceplate} = await loadStarter({
  art: 'assets/lamp-face.svg', notes: [165, 247, 330, 247, 196, 294, 369, 294],
});

const width = 4;
const panels = [[0, 5, 6], [1, 6, 8, 14]];
const toggles = Array.from({length: width ** 2}, (_, i) =>
  Array.from({length: width ** 2}, (_, j) => j).filter(j =>
    Math.abs(i % width - j % width) + Math.abs(Math.floor(i / width) - Math.floor(j / width)) <= 1)
    .reduce((mask, j) => mask | (1 << j), 0));
const stageMask = index => {
  const cells = tuning.scramble_extra ? [...panels[index], 3, 13] : panels[index];
  return cells.reduce((mask, cell) => mask ^ toggles[cell], 0);
};
const on = (mask, pos) => Boolean(mask & (1 << pos));
const lit = mask => toggles.reduce((sum, _, pos) => sum + Number(on(mask, pos)), 0);

mount({
  production,
  create: () => ({panel: 0, mask: stageMask(0), touches: 0}),
  hit: (next, before) => before.mask !== 0 && next.mask === 0,
  step(s, id) {
    if (id === 'next-panel' && s.mask === 0 && s.panel + 1 < tuning.panel_count) {
      return {...s, panel: s.panel + 1, mask: stageMask(s.panel + 1)};
    }
    const index = Number(id.slice(5));
    if (s.mask === 0 || !id.startsWith('lamp-') || !Object.hasOwn(toggles, index)) return s;
    const mask = s.mask ^ toggles[index];
    const touches = s.touches + 1;
    const won = s.panel + 1 >= tuning.panel_count && !mask;
    return {...s, mask, touches, phase: won ? 'won' : touches >= tuning.touch_limit ? 'lost' : 'playing'};
  },
  hud: s => [['面板', (s.panel + 1) + ' / ' + tuning.panel_count], ['亮灯', lit(s.mask)], ['切换', s.touches + ' / ' + tuning.touch_limit]],
  draw(s) {
    return element('div', 'lamp-cabinet', element('div', 'board lamps',
      ...toggles.map((_, i) => {
        const lamp = faceplate.cloneNode();
        lamp.className = 'piece-art lamp-art';
        lamp.alt = '';
        lamp.style.filter = on(s.mask, i) ? `brightness(${tuning.lamp_brightness})` : 'saturate(.28) brightness(.64)';
        return action('lamp-' + i, lamp, {
          className: 'tile lamp', name: '第 ' + (i + 1) + ' 盏灯', pressed: on(s.mask, i),
        });
      })));
  },
  controls: s => s.mask ? [] : [action('next-panel', '下一面板', {className: 'primary'})],
  status: (s, mode) => ({menu: '熄灭全部面板上的灯。', won: '所有面板均已校准。', lost: '切换次数已用尽。'})[mode]
    ?? (s.mask ? '切换会反转当前灯和相邻灯。' : '这块面板已熄灭。'),
  inspect: s => ({panel: s.panel, lit: lit(s.mask), touches: s.touches}),
});
