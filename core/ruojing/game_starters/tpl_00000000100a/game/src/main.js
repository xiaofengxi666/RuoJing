import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: cup} = await loadStarter({
  art: 'assets/porcelain-cup.svg', notes: [220, 294, 392, 440, 196, 262, 349, 392],
  effect: (_, next, previous) => next.returned > previous.returned ? 196 : next.served > previous.served ? 587 : 330,
});

const leaves = {
  green: {name: '青叶', color: '#afd274'},
  black: {name: '红釉', color: '#bb583c'},
  blossom: {name: '花窨', color: '#e5a5ae'},
};
const queue = [
  {leaf: 'green', strength: 1}, {leaf: 'black', strength: 3},
  {leaf: 'blossom', strength: 2}, {leaf: 'green', strength: 2},
];
const strengths = ['清', '和', '浓'];

mount({
  production,
  create: () => ({order: 0, leaf: '', strength: tuning.initial_strength, served: 0, returned: 0}),
  keys: {Digit1: 'green', Digit2: 'black', Digit3: 'blossom', KeyT: 'steep', KeyF: 'serve'},
  step(s, id) {
    if (Object.hasOwn(leaves, id)) return {...s, leaf: id};
    if (id === 'steep') return {...s, strength: s.strength % 3 + 1};
    if (id !== 'serve' || !s.leaf) return s;
    const card = queue[s.order];
    const correct = card.leaf === s.leaf && (!tuning.exact_strength || card.strength === s.strength);
    const served = s.served + Number(correct);
    const returned = s.returned + Number(!correct);
    const order = s.order + 1;
    return {order, served, returned, leaf: '', strength: tuning.initial_strength,
      phase: returned >= tuning.return_limit ? 'lost' : order >= tuning.order_count ? 'won' : 'playing'};
  },
  hud: s => [['订单', s.order + ' / ' + tuning.order_count], ['售出', s.served], ['退杯', s.returned + ' / ' + tuning.return_limit]],
  draw(s) {
    const order = s.order < tuning.order_count ? queue[s.order] : null;
    return element('div', 'scene', picture(585, 374, '茶档台面与透明泡杯', ctx => {
      ctx.fillStyle = '#dbe6da'; ctx.fillRect(0, 0, 585, 374);
      ctx.fillStyle = '#284e47'; ctx.fillRect(0, 0, 585, 88);
      for (let i = 0; i < 13; i++) {
        ctx.fillStyle = i % 2 ? '#e2b66e' : '#ae5746';
        ctx.fillRect(i * 45, 0, 45, 68);
        ctx.beginPath(); ctx.arc(i * 45 + 22.5, 67, 22.5, 0, Math.PI); ctx.fill();
      }
      ctx.fillStyle = '#1e5351'; ctx.fillRect(0, 234, 585, 140);
      ctx.fillStyle = '#f1dfb8'; ctx.beginPath(); ctx.ellipse(297, 300, 158, 43, 0, 0, 7); ctx.fill();
      ctx.fillStyle = '#8aafac'; ctx.beginPath(); ctx.ellipse(297, 300, 100, 28, 0, 0, 7); ctx.fill();
      ctx.drawImage(cup, 198, 158, 226, 138);
      ctx.fillStyle = s.leaf ? leaves[s.leaf].color : '#c5d7d0';
      ctx.beginPath(); ctx.ellipse(290, 188, 81, 24, 0, 0, 7); ctx.fill();
      ctx.strokeStyle = '#7d998d'; ctx.lineWidth = 2; ctx.stroke();
      for (let i = 0; s.leaf && i < s.strength; i++) {
        ctx.strokeStyle = '#f7ead0'; ctx.lineWidth = 4; ctx.beginPath();
        ctx.moveTo(263 + 27 * i, 169); ctx.bezierCurveTo(280 + 27 * i, 148, 249 + 27 * i, 119, 272 + 27 * i, 100); ctx.stroke();
      }
    }), element('article', 'scene-copy order-slip',
      element('h2', '', order ? '待做订单' : '收档'),
      element('p', 'tea-order', order ? leaves[order.leaf].name + ' · ' + strengths[order.strength - 1] : '今日结账'),
      element('p', '', s.leaf ? '泡杯 · ' + leaves[s.leaf].name + ' · ' + strengths[s.strength - 1] : '泡杯待选茶')));
  },
  controls: s => [
    ...Object.entries(leaves).map(([key, value]) => action(key, value.name, {pressed: s.leaf === key})),
    action('steep', '浓淡 · ' + strengths[s.strength - 1]),
    action('serve', '出杯', {disabled: !s.leaf, className: 'primary'}),
  ],
  status: (s, mode) => ({menu: `按 ${tuning.order_count} 张订单出杯，退杯 ${tuning.return_limit} 次便收档。`,
    won: '订单做完，收起茶档。', lost: '达到退杯上限，今日提前收档。'})[mode]
    ?? (s.returned ? `已有 ${s.returned} 杯退回` : '午场'),
  inspect: s => ({leaf: s.leaf, strength: s.strength, served: s.served, order: s.order, returned: s.returned}),
});
