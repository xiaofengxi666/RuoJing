export function bindInput(move, reset) {
  const directions = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };
  const keys = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' };
  for (const [action, delta] of Object.entries(directions)) {
    document.querySelector(`[data-action=${action}]`).onclick = () => move(...delta);
  }
  document.querySelector('[data-action=start]').onclick = reset;
  document.querySelector('[data-action=restart]').onclick = reset;
  addEventListener('keydown', event => {
    const direction = keys[event.key];
    if (direction) { event.preventDefault(); move(...directions[direction]); }
  });
}
