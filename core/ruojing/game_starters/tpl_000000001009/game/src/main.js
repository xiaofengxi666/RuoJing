import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: glasshouse} = await loadStarter({
  art: 'assets/greenhouse.svg', notes: [220, 330, 440, 392, 196, 294, 392, 349],
  effect: id => id === 'dusk' ? 247 : 587,
});

const rain = [3, 1, 2, 1];
const crops = [
  {id: 'herb', name: '香草', leaf: '#528449', fruit: '#d3e070'},
  {id: 'radish', name: '红萝卜', leaf: '#40794d', fruit: '#ee715f'},
  {id: 'bell', name: '风铃花', leaf: '#245d53', fruit: '#d68ab3'},
];
const demand = crop => tuning[crop.id + '_demand'];
const available = s => Math.min(tuning.tank_capacity, s.water);
const harvest = state => crops.filter((crop, i) => state.beds[i] >= demand(crop)).length;

mount({
  production,
  create: () => ({day: 0, water: rain[0], beds: [0, 0, 0]}),
  keys: {Digit1: 'herb', Digit2: 'radish', Digit3: 'bell', KeyN: 'dusk'},
  step(s, id) {
    if (id === 'dusk') {
      const day = s.day + 1;
      return day === rain.length ? {...s, phase: 'lost'} :
        {...s, day, water: Math.min(tuning.tank_capacity, s.water + rain[day])};
    }
    const index = crops.findIndex(crop => crop.id === id);
    if (index < 0 || !available(s) || s.beds[index] >= demand(crops[index])) return s;
    const next = {...s, water: available(s) - 1, beds: s.beds.map((n, i) => i === index ? n + 1 : n)};
    return {...next, phase: harvest(next) === crops.length ? 'won' : 'playing'};
  },
  hud: s => [['日期', (s.day + 1) + ' / ' + rain.length], ['蓄水', available(s) + ' / ' + tuning.tank_capacity], ['成熟', harvest(s) + ' / 3']],
  draw(s) {
    const greenhouse = picture(900, 355, '云上温室的三格苗圃', ctx => {
      ctx.drawImage(glasshouse, 0, 0);
      crops.forEach((crop, i) => {
        const x = 156 + 294 * i;
        const growth = Math.min(1, s.beds[i] / demand(crop));
        ctx.fillStyle = '#96684d'; ctx.fillRect(x - 98, 260, 197, 49);
        ctx.fillStyle = '#5e4c35'; ctx.fillRect(x - 98, 258, 197, 15);
        for (let n = -1; n <= 1; n++) {
          const plant = x + n * 55;
          const height = 25 + 82 * growth - Math.abs(n) * 11;
          ctx.strokeStyle = crop.leaf; ctx.lineWidth = 4; ctx.beginPath();
          ctx.moveTo(plant, 266); ctx.lineTo(plant, 264 - height); ctx.stroke();
          for (const direction of [-1, 1]) {
            ctx.fillStyle = crop.leaf; ctx.beginPath(); ctx.ellipse(plant + direction * 11, 257 - height, 17, 7, direction * -.65, 0, 7); ctx.fill();
          }
          if (growth === 1) {
            ctx.fillStyle = crop.fruit; ctx.beginPath(); ctx.ellipse(plant, 245 - height, 11, 12, 0, 0, 7); ctx.fill();
          }
        }
      });
    });
    return element('div', '', greenhouse, element('div', 'crop-labels',
      ...crops.map((crop, i) => element('span', '', crop.name + ' · ' + s.beds[i] + ' / ' + demand(crop)))));
  },
  controls: s => [
    ...crops.map((crop, i) => action(crop.id, '浇' + crop.name, {disabled: !available(s) || s.beds[i] >= demand(crop)})),
    action('dusk', s.day + 1 === rain.length ? '收工' : '等次日雨水', {className: 'primary'}),
  ],
  status: (s, mode) => ({menu: '四天内让三格苗圃成熟。', won: '三种植物同时成熟。', lost: '雨季过去，还有苗圃没成熟。'})[mode]
    ?? (rain[s.day + 1] ? '明日降雨 ' + rain[s.day + 1] + ' 格' : '今天是最后一天'),
  inspect: s => ({day: s.day + 1, water: available(s), mature: harvest(s), hydrated: s.beds.reduce((sum, n) => sum + n, 0)}),
});
