const yard = document.querySelector('#yard');
const menu = document.querySelector('#menu');
const resume = document.querySelector('#resume');
const moves = document.querySelector('#moves');

function closeMenu() {
  menu.hidden = true;
  yard.inert = false;
  yard.focus();
}

resume.addEventListener('click', closeMenu);
menu.addEventListener('keydown', event => {
  if (event.code !== 'Enter' && event.code !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();
  if (!event.repeat) closeMenu();
});

document.addEventListener('keydown', event => {
  if (event.repeat || !menu.hidden || document.activeElement !== yard) return;
  if (event.code === 'KeyM') {
    yard.inert = true;
    menu.hidden = false;
    resume.focus();
  } else if (event.code === 'Enter') {
    moves.value = String(Number(moves.value) + 1);
  }
});

yard.focus();
window.__ruojingInspect = () => ({
  menuOpen: !menu.hidden, focus: document.activeElement.id, moves: Number(moves.value),
});
