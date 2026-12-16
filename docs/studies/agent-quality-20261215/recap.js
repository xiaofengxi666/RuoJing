// Optional, post-round feedback for the isolated cloud game copy.
// Work with finished actions, never mutate the live game or simulate an input.
function recapChoice(actions, letters) {
  function possible(choices) {
    let tank = 1;
    for (const move of choices) {
      tank = move === 1 ? tank - 1 : Math.min(2, tank + 1);
      if (tank < 0) return false;
    }
    return true;
  }
  let best;
  for (let i = 0; i < actions.length; i++) {
    if (actions[i] !== 2) continue;
    // Consider one unused delivery or swap with a neighbouring delivery.
    for (const other of [i, i - 1, i + 1]) {
      if (i !== other && actions[other] !== 1) continue;
      const gain = letters[i] - (i === other ? 0 : letters[other]);
      if (gain <= (best?.gain ?? 0)) continue;
      const alternative = actions.slice();
      if (other !== i) alternative[other] = 2;
      alternative[i] = 1;
      if (possible(alternative)) best = {i, other, gain};
    }
  }
  return best;
}

function showRecap(actions, letters) {
  const tip = document.getElementById('recap');
  const plan = recapChoice(actions, letters);
  tip.hidden = !plan;
  if (!plan) return;

  const {i, other, gain} = plan;
  const one = i === other;
  const message = one ? `第 ${i + 1} 站也有油可用` : `对调第 ${Math.min(i, other)+1}、${Math.max(i, other)+1} 站的选择`;
  const detail = one ? `其他站照旧，试着送出这 ${gain} 封。` :
      `第 ${i + 1} 站有 ${letters[i]} 封，比第 ${other + 1} 站多 ${gain} 封。`;
  function render(open) {
    tip.setAttribute('aria-expanded', String(open));
    tip.querySelector('strong').textContent = open ? message : '还能多送几封吗？';
    tip.querySelector('small').textContent = open ? detail : '看一条线索';
    tip.querySelector('span').textContent = open ? '−' : '+';
    document.querySelectorAll('#log > div').forEach((el, n) => {
      el.classList.toggle('compare', open && (i === n || other === n));
    });
  }
  tip.onclick = () => render(tip.getAttribute('aria-expanded') !== 'true');
  render(false);
}

addEventListener('keydown', e => {
  if (e.code !== 'KeyH' || e.repeat || e.altKey || e.metaKey || e.ctrlKey || e.isComposing) return;
  const tip = document.getElementById('recap');
  if (!tip || !tip.getClientRects().length) return;
  e.preventDefault();
  tip.click();
});
