import {action, element, loadStarter, mount, picture} from '../vendor/ruojing-starters/game.js';

const motifs = [
  ['blue', 'gold', 'blue'],
  ['rose', 'blue', 'gold', 'rose'],
  ['gold', 'rose', 'blue', 'rose', 'gold'],
];
const notes = {
  blue: {name: '低音', color: '#2388aa', key: 'Digit1'},
  gold: {name: '中音', color: '#e4ad37', key: 'Digit2'},
  rose: {name: '高音', color: '#b94765', key: 'Digit3'},
};
const pitches = {echo: 196, blue: 261.63, gold: 329.63, rose: 392};
const {tuning, production, image: windowGlass} = await loadStarter({
  art: 'assets/rain-window.svg', notes: [131, 196, 165, 196, 147, 175, 196, 165],
  effect: id => pitches[id] * 2 ** (tuning.pitch_shift / 12),
});

mount({
  production,
  create: () => ({bar: 0, cursor: 0, strikes: 0, reading: true}),
  keys: {...Object.fromEntries(Object.entries(notes).map(([id, note]) => [note.key, id])), Space: 'echo'},
  step(state, id) {
    if (state.reading) return id === 'echo' ? {...state, reading: false} : state;
    if (!Object.hasOwn(notes, id)) return state;
    const score = motifs[Math.min(state.bar, tuning.phrase_count - 1)];
    if (id !== score[state.cursor]) {
      const strikes = state.strikes + 1;
      return {...state, strikes, cursor: 0, reading: true, phase: strikes >= tuning.mistake_limit ? 'lost' : 'playing'};
    }
    if (state.cursor + 1 < score.length) return {...state, cursor: state.cursor + 1};
    const bar = state.bar + 1;
    return {...state, bar, cursor: 0, reading: true, phase: bar >= tuning.phrase_count ? 'won' : 'playing'};
  },
  hud: s => [['乐句', Math.min(tuning.phrase_count, s.bar + 1) + ' / ' + tuning.phrase_count], ['错音', s.strikes + ' / ' + tuning.mistake_limit]],
  draw(s, mode) {
    const pattern = motifs[Math.min(s.bar, tuning.phrase_count - 1)];
    const score = picture(350, 285, '雨夜玻璃窗和三行音阶', ctx => {
      ctx.drawImage(windowGlass, 0, 0);
      for (let n = 0; n < 3; n++) {
        ctx.fillStyle = '#79a9af'; ctx.fillRect(25, 104 + 40 * n, 300, 1);
      }
      pattern.forEach((id, index) => {
        const x = 175 + (index - (pattern.length - 1) / 2) * 50;
        const y = {blue: 183, gold: 143, rose: 103}[id];
        const visible = s.reading && index < tuning.preview_notes || mode === 'won' || index < s.cursor;
        ctx.strokeStyle = '#b4d6d4'; ctx.lineWidth = 2;
        ctx.fillStyle = visible ? notes[id].color : '#385666';
        ctx.beginPath(); ctx.ellipse(x, visible ? y : 143, 15, 19, 0, 0, 7); ctx.fill(); ctx.stroke();
      });
    });
    return element('div', '', score, element('p', 'score-reading', s.reading || mode === 'won'
      ? pattern.map((id, i) => mode === 'won' || i < tuning.preview_notes ? notes[id].name : '○').join(' · ')
      : Array.from(pattern, (_, i) => i < s.cursor ? '●' : '○').join(' ')));
  },
  controls: s => s.reading ? [action('echo', '开始回奏')] : Object.entries(notes).map(([id, note]) => action(id, note.name)),
  status: (s, phase) => ({menu: '读谱后依次回奏。', lost: '达到错音上限，乐谱停在这里。', won: '雨声已谱成一曲。'})[phase]
    ?? (s.reading ? '读谱' : '回奏 · ' + s.cursor + ' / ' + motifs[s.bar].length),
  inspect: s => ({phrases: s.bar, note: s.cursor, reading: s.reading, mistakes: s.strikes}),
});
