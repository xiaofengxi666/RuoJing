import { bindInput } from './input.js';

let phase = 'menu', x = 0, y = 0, moves = 0;
function render() {
  document.querySelector('#phase').textContent = phase;
  document.querySelector('#moves').textContent = String(moves);
  document.querySelector('#feedback').textContent = phase === 'won' ? '抵达星球！你赢了。' : phase === 'lost' ? '撞上障碍，请重开。' : '绕过中央障碍，到达右下角。';
  const board = document.querySelector('#board');
  board.replaceChildren();
  for (let row = 0; row < 3; row++) for (let col = 0; col < 3; col++) {
    const cell = document.createElement('div');
    cell.className = 'cell' + (row === 1 && col === 1 ? ' wall' : '') + (row === y && col === x ? ' player' : '');
    cell.textContent = row === y && col === x ? '🚀' : row === 1 && col === 1 ? '✕' : row === 2 && col === 2 ? '★' : '·';
    board.append(cell);
  }
}
function reset() { phase = 'playing'; x = 0; y = 0; moves = 0; render(); }
function move(dx, dy) {
  if (phase !== 'playing') return;
  const nx = x + dx, ny = y + dy;
  if (nx < 0 || nx > 2 || ny < 0 || ny > 2) return;
  x = nx; y = ny; moves++;
  if (x === 1 && y === 1) phase = 'lost';
  if (x === 2 && y === 2) phase = 'won';
  render();
}
bindInput(move, reset);
window.__ruojingInspect = () => ({ phase, x, y, moves });
render();
