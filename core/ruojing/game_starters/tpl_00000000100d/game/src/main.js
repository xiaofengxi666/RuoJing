import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const {tuning, production, image: turbine} = await loadStarter({
  art: 'assets/wind-turbine.svg', notes: [147, 220, 294, 220, 131, 196, 261, 220],
  effect: (_, next, previous) => next.damage > previous.damage ? 165 : next.wave > previous.wave ? 523 : 330,
});

const channels = ['西渠', '中渠', '东渠'];
const waves = [[3, 1, 0], [2, 2, 2], [1, 1, 3]];
const sites = [
  {id: 'west', coverage: [2, 1, 0]}, {id: 'middle', coverage: [1, 2, 1]},
  {id: 'east', coverage: [0, 1, 2]},
];
const capacity = state => channels.map((_, i) => sites.reduce((n, site) => n +
  (state.active.includes(site.id) && site.coverage[i] ? site.coverage[i] + tuning.fan_bonus : 0), 0));
const shield = s => Math.max(0, tuning.shield_limit - s.damage);
const incoming = wave => (waves[wave] ?? [0, 0, 0]).map(count => count ? Math.max(0, count + tuning.surge) : 0);

mount({
  production,
  create: () => ({wave: 0, active: [], damage: 0, diverted: 0}),
  keys: {Digit1: 'west', Digit2: 'middle', Digit3: 'east', Space: 'open-sluice'},
  step(s, id) {
    if (sites.some(site => site.id === id)) {
      if (s.active.includes(id)) return {...s, active: s.active.filter(item => item !== id)};
      return s.active.length < tuning.fan_limit ? {...s, active: [...s.active, id]} : s;
    }
    if (id !== 'open-sluice') return s;
    const fan = capacity(s);
    const arriving = incoming(s.wave);
    const diverted = arriving.reduce((n, count, i) => n + Math.min(count, fan[i]), 0);
    const leaked = arriving.reduce((sum, n) => sum + n, 0) - diverted;
    const damage = s.damage + leaked;
    const wave = s.wave + 1;
    return {...s, damage, wave, diverted: s.diverted + diverted,
      phase: damage >= tuning.shield_limit ? 'lost' : wave === waves.length ? 'won' : 'playing'};
  },
  hud: s => [['涌潮', s.wave + ' / 3'], ['屏障', shield(s)], ['已引流', s.diverted]],
  draw(s) {
    const pressure = capacity(s);
    const arriving = incoming(s.wave);
    const map = picture(900, 338, '三条风渠和各渠的来潮', ctx => {
      ctx.fillStyle = '#20575c'; ctx.fillRect(0, 0, 900, 338);
      for (let i = 0; i < channels.length; i++) {
        const x = 78 + i * 291;
        ctx.fillStyle = '#304848'; ctx.fillRect(x, 0, 161, 338);
        ctx.fillStyle = '#5ec0ae'; ctx.fillRect(x + 12, 15, 137, 298);
        ctx.strokeStyle = '#bdede1'; ctx.lineWidth = 2; ctx.setLineDash([7, 13]);
        ctx.beginPath(); ctx.moveTo(x + 80, 21); ctx.lineTo(x + 80, 298); ctx.stroke(); ctx.setLineDash([]);
        for (let n = 0; n < arriving[i]; n++) {
          ctx.fillStyle = '#a05340'; ctx.beginPath(); ctx.moveTo(x + 28, 43 + n * 36); ctx.lineTo(x + 52, 72 + n * 36);
          ctx.lineTo(x + 76, 43 + n * 36); ctx.closePath(); ctx.fill();
        }
        ctx.globalAlpha = s.active.includes(sites[i].id) ? 1 : .48;
        ctx.drawImage(turbine, x + 32, 183, 97, 106);
        ctx.globalAlpha = 1;
      }
    });
    return element('div', '', map, element('div', 'lane-labels',
      ...channels.map((name, i) => element('span', '', name + ' · ' + pressure[i] + ' / ' + arriving[i]))));
  },
  controls: s => [
    ...sites.map(({id}, i) => action(id, channels[i] + '风机',
      {pressed: s.active.includes(id), disabled: s.active.length >= tuning.fan_limit && !s.active.includes(id)})),
    action('open-sluice', '开闸', {className: 'primary'}),
  ],
  status: (s, mode) => ({menu: '布置风机，引开三轮逆潮。', won: '涌潮平息，屏障仍在。', lost: '来潮冲破屏障。'})[mode]
    ?? `最多开启 ${tuning.fan_limit} 台风机。各渠显示风力 / 来潮。`,
  inspect: s => ({wave: s.wave, fans: s.active.length, shield: shield(s), diverted: s.diverted}),
});
