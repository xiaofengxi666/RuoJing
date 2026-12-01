import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: ferry} = await loadStarter({
  art: 'assets/ferry.svg', notes: [196, 262, 247, 330, 165, 220, 196, 294],
  effect: id => id === 'cross' ? 294 : 440,
});

const cargo = [
  {id: 'metal', label: '铁件', color: '#b94b35'},
  {id: 'salt', label: '盐桶', color: '#e8ad4a'},
  {id: 'seedling', label: '苗盆', color: '#316b52'},
];

mount({
  production,
  create: () => ({side: 0, banks: [0, 0, 0], selected: null, crossings: 0, spent: 0, spill: ''}),
  keys: {Digit1: 'metal', Digit2: 'salt', Digit3: 'seedling', Enter: 'cross'},
  step(s, id) {
    if (id !== 'cross') {
      const index = cargo.findIndex(item => item.id === id);
      if (index < 0 || s.banks[index] !== s.side) return s;
      return {...s, selected: s.selected === index ? null : index};
    }
    const side = 1 - s.side;
    const banks = s.banks.map((bank, index) => index === s.selected ? side : bank);
    const crossings = s.crossings + 1;
    const spill = banks[1] === side ? '' :
      tuning.metal_sensitive && banks[0] === s.side ? '铁件沾盐' :
      tuning.plant_sensitive && banks[2] === s.side ? '苗盆沾盐' : '';
    const finished = banks.every(bank => bank === 1);
    const spent = s.spent + (s.selected === null ? tuning.empty_crossing_cost : 1);
    const exhausted = !finished && spent >= tuning.crossing_limit;
    const phase = spill || exhausted ? 'lost' : finished ? 'won' : 'playing';
    return {side, banks, phase, spill: spill || (exhausted ? '渡航额度已用完' : ''), selected: null, crossings, spent};
  },
  hud: s => [['渡航额度', s.spent + ' / ' + tuning.crossing_limit], ['到岸', s.banks.filter(x => x).length + ' / 3']],
  draw(s) {
    const river = picture(896, 368, '两岸、渡船和三件货物的位置', ctx => {
      ctx.fillStyle = '#92ced3'; ctx.fillRect(0, 0, 896, 368);
      for (let i = 0; i < 45; i++) {
        ctx.fillStyle = i % 2 ? '#cce9e3' : '#74b4bd';
        ctx.fillRect(238 + (i * 123) % 426, (i * 47) % 362, 28 + i % 24, 3);
      }
      for (const x of [0, 671]) {
        ctx.fillStyle = '#2e6a57'; ctx.fillRect(x, 0, 225, 368);
        ctx.fillStyle = '#78a760'; ctx.fillRect(x, 0, 225, 80);
        ctx.fillStyle = '#d3b079'; ctx.fillRect(x, 109, 225, 116);
        ctx.fillStyle = '#f7ddae'; ctx.fillRect(x, 212, 225, 6);
      }
      const boat = s.side ? 603 : 242;
      ctx.drawImage(ferry, boat - 12, 135, 96, 88);
      cargo.forEach((item, index) => {
        const x = (s.banks[index] ? 706 : 27) + index * 55;
        ctx.fillStyle = item.color; ctx.fillRect(x, 150, 44, 41);
        ctx.strokeStyle = '#fff2c6'; ctx.lineWidth = 3; ctx.strokeRect(x + 5, 155, 34, 31);
        if (s.selected === index) ctx.strokeRect(x - 2, 147, 48, 47);
      });
      ctx.textAlign = 'center'; ctx.font = 'bold 24px system-ui'; ctx.fillStyle = '#fff7d7';
      ctx.fillText('出发岸', 112, 273); ctx.fillText('到达岸', 785, 273);
    });
    const banks = ['出发岸', '到达岸'].map((name, i) => {
      const names = cargo.filter((_, j) => s.banks[j] === i).map(c => c.label);
      return element('span', '', name + ' · ' + (names.length ? names.join('、') : '空'));
    });
    return element('div', '', river, element('div', 'banks', ...banks));
  },
  controls: s => [...cargo.map((c, i) => action(c.id, c.label,
    {disabled: s.banks[i] !== s.side, pressed: s.selected === i})),
    action('cross', s.selected === null ? '单人渡河' : '载货渡河', {className: 'primary'})],
  status: (s, mode) => ({menu: '每次最多渡运一件货，留意当前货物的留守限制。',
    won: '三件货物安全抵达。', lost: s.spill + '，货运暂停。'})[mode]
    ?? (s.side ? '渡船在到达岸' : '渡船在出发岸'),
  inspect: s => ({side: s.side, freight: s.banks.filter(x => x).length, selected: s.selected ?? -1,
    crossings: s.crossings, remaining: Math.max(0, tuning.crossing_limit - s.spent)}),
});
