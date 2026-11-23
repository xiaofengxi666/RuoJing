import { In, afterFrame, initInput } from './rj.js';

// The page, stylesheet, movement keys and touch joystick come from the same
// frozen compiler as the DSL arm. The game supplies only its own state and rules.
export function startGame({ initialState, update, draw }) {
  const overlay = document.getElementById('rjover');
  const title = document.getElementById('rjovt');
  const message = document.getElementById('rjovm');
  let state, time, result, last;

  function restart() {
    state = initialState();
    time = 0;
    result = '';
    last = performance.now();
    overlay.classList.remove('on');
  }

  function end(outcome, text = '') {
    if (result) return;
    result = outcome;
    title.textContent = result === 'win' ? '胜利' : '失败';
    message.textContent = text;
    overlay.classList.add('on');
  }

  function frame(now) {
    const dt = Math.max(0, Math.min((now - last) / 1000, 0.05));
    last = now;
    if (!result) {
      time += dt;
      update(state, { dt, time, move: In.axis2('move'), end });
    }
    draw(state);
    afterFrame();
    requestAnimationFrame(frame);
  }

  initInput(In, {});
  document.getElementById('rjovb').addEventListener('click', restart);
  restart();
  window.__ruojingInspect = () => ({
    phase: result ? 'over' : 'playing', result, states: { ...state }, time,
  });
  window.__ruojingReady = true;
  requestAnimationFrame(frame);
}
