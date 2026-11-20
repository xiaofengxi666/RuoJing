const left = ['KeyA', 'ArrowLeft'];
const right = ['KeyD', 'ArrowRight'];
const up = ['KeyW', 'ArrowUp'];
const down = ['KeyS', 'ArrowDown'];
const opposites = new Map();
for (const [group, opposite] of [[left, right], [right, left], [up, down], [down, up]]) {
  for (const code of group) opposites.set(code, opposite);
}

export function bindMovementKeyboard({ onPress, onSuspend } = {}) {
  const held = new Set();
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  const active = group => Number(group.some(code => held.has(code)));
  const clear = () => held.clear();
  const suspend = () => { clear(); onSuspend?.(); };
  const shortcut = event => event.ctrlKey || event.altKey || event.metaKey ||
    ['Control', 'Alt', 'Meta', 'AltGraph'].includes(event.key);

  window.addEventListener('keydown', event => {
    if (shortcut(event) || event.isComposing || event.keyCode === 229 ||
        event.target?.isContentEditable || event.target?.closest?.('input, textarea, select')) {
      clear();
      return;
    }
    const opposite = opposites.get(event.code);
    if (!opposite || event.defaultPrevented || document.hidden) return;
    event.preventDefault();
    if (event.repeat || held.has(event.code)) return;
    for (const code of opposite) held.delete(code);
    held.add(event.code);
    onPress?.();
  }, options);
  window.addEventListener('keyup', event => {
    held.delete(event.code);
    if (shortcut(event)) clear();
  }, options);
  window.addEventListener('focus', clear, options);
  window.addEventListener('blur', suspend, options);
  window.addEventListener('pagehide', suspend, options);
  document.addEventListener('compositionstart', clear, options);
  document.addEventListener('visibilitychange', () => { if (document.hidden) suspend(); }, options);

  return {
    get x() { return active(right) - active(left); },
    get y() { return active(down) - active(up); },
    clear,
    dispose() { listeners.abort(); clear(); },
  };
}
