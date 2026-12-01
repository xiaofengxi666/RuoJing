import {createGameAudio, loadTuning} from '../ruojing-production.js';

export async function loadStarter({art, notes, effect}) {
  window.__ruojingReady = false;
  const image = art ? new Image() : null;
  if (image) image.src = art;
  const production = {audio: createGameAudio({notes}), effect};
  const [tuning] = await Promise.all([
    loadTuning(undefined, (...change) => production.onTuning?.(...change)),
    image?.decode(),
  ]);
  return {tuning, production, image};
}

export function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter(child => child != null));
  return node;
}

export function action(id, text, {className = '', disabled = false, name, pressed} = {}) {
  const node = element('button', className, text);
  node.type = 'button';
  node.id = id;
  node.dataset.action = id;
  node.disabled = disabled;
  if (name) {
    node.setAttribute('aria-label', name);
    node.title = name;
  }
  if (pressed !== undefined) node.setAttribute('aria-pressed', String(pressed));
  return node;
}

export function picture(width, height, label, draw) {
  const canvas = element('canvas', 'art');
  canvas.width = width;
  canvas.height = height;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', label);
  draw(canvas.getContext('2d'));
  return canvas;
}

export function mount(game) {
  const root = document.querySelector('main');
  const hud = document.querySelector('#hud');
  const stage = document.querySelector('#stage');
  const toolbar = document.querySelector('#toolbar');
  const status = document.querySelector('#status');
  const production = game.production;
  const mute = production && action('mute', '静音', {pressed: false});
  const retry = production && action('retry', '从头来过');
  if (production) {
    hud.setAttribute('data-rj-hud', '');
    toolbar.after(element('div', 'game-options', mute, retry));
  }
  let state = game.create();
  let mode = 'menu';
  let frame = 0;

  function present() {
    const focused = document.activeElement?.id;
    root.dataset.phase = mode;
    const entries = game.hud(state).map(([label, value]) =>
      element('div', 'meter', element('span', '', label), element('strong', '', String(value))));
    hud.replaceChildren(...entries);
    const view = game.draw(state, mode);
    if (stage.firstChild !== view) stage.replaceChildren(view);
    stage.inert = mode !== 'playing';
    const text = game.status(state, mode);
    if (status.textContent !== text) status.textContent = text;
    if (mode === 'menu') {
      toolbar.replaceChildren(action('start', '开始', {className: 'primary'}));
    } else if (mode === 'playing') {
      toolbar.replaceChildren(...(game.controls?.(state) ?? []));
    } else {
      toolbar.replaceChildren(action('restart', '再玩一次', {className: 'primary'}));
    }
    if (retry) retry.hidden = mode !== 'playing';
    const previous = focused && document.getElementById(focused);
    if (previous instanceof HTMLButtonElement && !previous.disabled && !stage.inert) {
      previous.focus({preventScroll: true});
    } else if (mode === 'won' || mode === 'lost') {
      document.querySelector('#restart').focus({preventScroll: true});
    }
  }

  function apply(next) {
    if (next === state) return;
    state = next;
    mode = state.phase ?? 'playing';
    present();
  }

  function start() {
    cancelAnimationFrame(frame);
    state = game.create();
    mode = 'playing';
    present();
    root.focus({preventScroll: true});
    void production?.audio.startMusic();
    if (!game.tick) return;
    let previous = performance.now();
    const update = now => {
      apply(game.tick(state, Math.min(Math.max(0, now - previous), 100)));
      previous = now;
      if (mode === 'playing') frame = requestAnimationFrame(update);
    };
    frame = requestAnimationFrame(update);
  }

  function dispatch(id) {
    if (id === 'mute' && production) {
      const muted = production.audio.mute(!production.audio.muted);
      mute.setAttribute('aria-pressed', String(muted));
      mute.textContent = muted ? '恢复声音' : '静音';
      return;
    }
    if ((mode === 'menu' && id === 'start') ||
        ((mode === 'won' || mode === 'lost') && id === 'restart') ||
        (production && mode === 'playing' && id === 'retry')) {
      start();
    } else if (mode === 'playing') {
      const next = game.step(state, id);
      if (production && next !== state) {
        const frequency = production.effect?.(id, next, state) ?? (next.phase === 'lost' ? 196 : 392);
        void production.audio.effect(frequency);
      }
      apply(next);
    }
  }

  root.addEventListener('click', event => {
    const button = event.target.closest('button[data-action]');
    if (button && !button.disabled) dispatch(button.dataset.action);
  });
  window.addEventListener('keydown', event => {
    if (mode !== 'playing' || event.altKey || event.ctrlKey || event.metaKey) return;
    const id = game.keys?.[event.code];
    if (!id) return;
    event.preventDefault();
    if (!event.repeat) dispatch(id);
  });
  window.__ruojingInspect = () => ({
    ...game.inspect(state), phase: mode,
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
  });
  if (production) production.onTuning = () => present();
  present();
  if (production) window.__ruojingReady = true;
}
