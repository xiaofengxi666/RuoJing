import {action, element, mount} from './game.js';

export function playStory({nodes, first, strings, illustrate, tuning, production}) {
  const current = state => nodes[state.node];
  const text = key => strings[key];
  const choices = state => current(state).choices ?? [];
  const available = (choice, state) => !choice.requires ||
    (state.flags.includes(choice.requires) && state.flags.length >= tuning.required_clues);
  const remaining = state => Math.max(0, tuning.decision_limit - state.decisions);
  mount({
    production,
    create: () => ({node: first, flags: [], decisions: 0, ending: ''}),
    step(state, id) {
      const choice = choices(state).find(item => item.id === id && available(item, state));
      if (!choice) return state;
      const next = nodes[choice.to];
      const expired = !next.ending && remaining(state) <= 1;
      return {
        node: choice.to, decisions: state.decisions + 1, ending: next.ending ?? (expired ? 'late' : ''),
        flags: choice.flag ? [...new Set([...state.flags, choice.flag])] : state.flags,
        phase: next.ending ? 'won' : expired ? 'lost' : 'playing',
      };
    },
    hud: state => [['线索', state.flags.length], ['选择余量', remaining(state)]],
    draw(state) {
      const node = current(state);
      const line = element('p', '', state.ending === 'late' ? strings.late : text(node.line));
      line.style.fontSize = tuning.text_size + 'px';
      return element('div', 'scene', illustrate(node.scene),
        element('article', 'scene-copy', element('h2', '', text(node.heading)), line));
    },
    controls(state) {
      return choices(state).filter(choice => available(choice, state) || tuning.preview_locked)
        .map(choice => action(choice.id, text(choice.id), {disabled: !available(choice, state)}));
    },
    status: state => state.ending === 'late' ? '结局 · 错过时机' :
      text(current(state).ending || current(state).place),
    inspect: state => ({
      node: state.node, decisions: state.decisions, ending: state.ending,
      clues: state.flags.length, remaining: remaining(state),
    }),
  });
}
