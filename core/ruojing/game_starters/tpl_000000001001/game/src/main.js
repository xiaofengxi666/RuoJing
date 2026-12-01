import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: conveyor} = await loadStarter({
  art: 'assets/conveyor.svg', notes: [262, 330, 392, 330, 294, 349, 440, 349],
  effect: (_, next, previous) => next.errors > previous.errors ? 196 : 523,
});

const batches = ['berry', 'lemon', 'plum', 'plum', 'berry', 'lemon'];
const fruit = {
  berry: {title: '草莓', color: '#ed4551', shine: '#ffb49e', key: 'Digit1'},
  lemon: {title: '柠檬', color: '#e6ae21', shine: '#fff6a4', key: 'Digit2'},
  plum: {title: '李子', color: '#7751aa', shine: '#cab4ec', key: 'Digit3'},
};

function fruitMark(ctx, key, x, y, size) {
  const {color, shine} = fruit[key];
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(size, size);
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(0, .43);
  ctx.bezierCurveTo(-.74, -.11, -.51, -.56, -.04, -.43);
  ctx.bezierCurveTo(.42, -.59, .68, -.06, 0, .43);
  ctx.fill();
  ctx.fillStyle = shine;
  ctx.beginPath(); ctx.ellipse(-.14, -.13, .085, .14, .6, 0, 7); ctx.fill();
  ctx.fillStyle = '#1c6b56';
  ctx.beginPath(); ctx.moveTo(0, -.37); ctx.lineTo(-.15, -.62); ctx.lineTo(.27, -.58); ctx.closePath(); ctx.fill();
  ctx.restore();
}

mount({
  production,
  create: () => ({batch: 0, jars: 0, errors: 0}),
  keys: Object.fromEntries(Object.entries(fruit).map(([id, item]) => [item.key, id])),
  step(state, id) {
    if (!Object.hasOwn(fruit, id)) return state;
    const matched = id === batches[state.batch];
    const batch = state.batch + 1;
    const jars = state.jars + Number(matched);
    const errors = state.errors + Number(!matched);
    const enough = jars >= Math.min(tuning.minimum_jars, tuning.batch_size);
    const phase = errors >= tuning.error_limit ? 'lost' : batch >= tuning.batch_size ? (enough ? 'won' : 'lost') : 'playing';
    return {batch, jars, errors, phase};
  },
  hud: s => [['本批', s.batch + ' / ' + tuning.batch_size], ['入罐', s.jars], ['错放', s.errors + ' / ' + tuning.error_limit]],
  draw(state) {
    return picture(360, 410, '分拣机和传送带上的水果', ctx => {
      ctx.drawImage(conveyor, 0, 0);
      ctx.fillStyle = '#19584d'; ctx.font = '700 19px system-ui'; ctx.textAlign = 'center';
      ctx.fillText(state.batch < tuning.batch_size ? fruit[batches[state.batch]].title : '封罐', 180, 250);
      for (let offset = tuning.lookahead; offset >= 0; offset--) {
        if (state.batch + offset >= tuning.batch_size) continue;
        const type = batches[state.batch + offset];
        if (type) fruitMark(ctx, type, 180, 197 - offset * 86, offset ? 58 : 93);
      }
      ctx.fillStyle = '#d6f6da'; ctx.fillRect(101, 349, 158, 18);
      ctx.fillStyle = '#ed7061'; ctx.fillRect(101, 349, Math.min(1, state.batch / tuning.batch_size) * 158, 18);
    });
  },
  controls: () => Object.entries(fruit).map(([id, item]) => action(id,
    element('span', 'fruit-' + id, item.title))),
  status: (s, mode) => ({menu: `分拣 ${tuning.batch_size} 枚水果，错放 ${tuning.error_limit} 枚就停线。`, lost: '本批果酱未达到入罐要求。',
    won: '这一批果酱已封罐。'})[mode] ?? '待分拣 · ' + fruit[batches[s.batch]].title,
  inspect: s => ({batch: s.batch, jars: s.jars, next: batches[s.batch] ?? '', errors: s.errors}),
});
