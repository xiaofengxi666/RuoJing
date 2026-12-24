import {createGameAudio, loadTuning} from '../ruojing-production.js';

export async function loadStarter({art, notes, effect}) {
  window.__ruojingReady = false;
  const image = art ? new Image() : null;
  if (image) image.src = art;
  const production = {audio: createGameAudio({notes}), effect};
  const [tuning] = await Promise.all([
    loadTuning(undefined, (...change) => production.onTuning?.(...change)),
    image?.decode(),
    production.audio.prepare(),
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
  const startButton = action('start', '开始', {className: 'primary'});
  const restartButton = action('restart', '再玩一次', {className: 'primary'});
  const mute = production && action('mute', '静音', {pressed: false});
  const retry = production && action('retry', '从头来过');
  const hasShortcuts = Object.keys(game.keys ?? {}).length > 0;
  stage.tabIndex = hasShortcuts ? 0 : -1;
  if (production) {
    hud.setAttribute('data-rj-hud', '');
    toolbar.after(element('div', 'game-options', mute, retry));
  }
  let state = game.create();
  let mode = 'menu';
  let frame = 0;
  let editing = false;
  let previous = 0;
  window.__ruojingPauseForEdit = () => {
    editing = true;
    return () => { editing = false; previous = performance.now(); };
  };

  function playFocusTarget() {
    if (hasShortcuts) return stage;
    return root.querySelector('#stage button:enabled, #toolbar button:enabled') ?? stage;
  }

  function present() {
    const focused = document.activeElement;
    const hadFocus = document.hasFocus();
    root.dataset.phase = mode;
    const entries = game.hud(state).map(([label, value]) =>
      element('div', 'meter', element('span', 'rj-label', label), element('strong', '', String(value))));
    hud.replaceChildren(...entries);
    const view = game.draw(state, mode);
    if (stage.firstChild !== view) stage.replaceChildren(view);
    stage.inert = mode !== 'playing';
    const text = game.status(state, mode);
    if (status.textContent !== text) status.textContent = text;
    if (retry) retry.hidden = mode !== 'playing';
    if (mode === 'playing') {
      toolbar.replaceChildren(...(game.controls?.(state) ?? []));
      if (hadFocus && focused instanceof HTMLButtonElement && !focused.isConnected) {
        const replacement = document.getElementById(focused.id);
        const target = replacement instanceof HTMLButtonElement && !replacement.disabled ? replacement : playFocusTarget();
        target.focus({preventScroll: true});
      }
    } else {
      const primary = mode === 'menu' ? startButton : restartButton;
      if (toolbar.firstChild !== primary) {
        toolbar.replaceChildren(primary);
        if (hadFocus) primary.focus({preventScroll: true});
      }
    }
  }

  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  let cue;
  let nextAccent = 0;
  let nextTone = 0;

  function respond(id, before) {
    const finish = mode === 'won' || mode === 'lost';
    const hit = game.hit?.(state, before);
    if (!id && !finish && !hit) return;
    const now = performance.now();
    const tier = finish ? 'finish' : hit && now >= nextAccent ? 'hit' : 'tap';
    if (finish || now >= nextTone) {
      const note = id && production.effect?.(id, state, before);
      void production.audio.effect(note ?? (mode === 'lost' ? 196 : finish ? 784 : hit ? 523 : 392));
      nextTone = now + 60;
    }
    if (!finish && now < nextAccent) return;
    const target = tier === 'tap' && id ? document.getElementById(id) ?? status : status;
    const duration = finish ? 320 : hit ? 190 : 110;
    const width = finish ? 4 : hit ? 3 : 2;
    const mark = {boxShadow: `0 0 0 ${width}px var(--focus, #ff9b40)`};
    cue?.cancel();
    cue = target.animate([mark, reducedMotion.matches ? mark : {}], {id: `rj-${tier}`, duration, easing: 'ease-out'});
    if (tier !== 'tap') nextAccent = now + 140;
  }

  function apply(next, id) {
    if (next === state) return;
    const before = state;
    state = next;
    mode = state.phase ?? 'playing';
    present();
    if (production) respond(id, before);
  }

  function start() {
    cancelAnimationFrame(frame);
    cue?.cancel();
    nextAccent = nextTone = 0;
    state = game.create();
    mode = 'playing';
    present();
    playFocusTarget().focus({preventScroll: true});
    void production?.audio.startMusic();
    if (!game.tick) return;
    previous = performance.now();
    const update = now => {
      if (!editing) apply(game.tick(state, Math.min(Math.max(0, now - previous), 100)));
      previous = now;
      if (mode === 'playing') frame = requestAnimationFrame(update);
    };
    frame = requestAnimationFrame(update);
  }

  function dispatch(id) {
    if (editing) return;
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
      apply(game.step(state, id), id);
    }
  }

  root.addEventListener('click', event => {
    const button = event.target.closest('button[data-action]');
    if (button && !button.disabled) dispatch(button.dataset.action);
  });
  root.addEventListener('keydown', event => {
    if (mode !== 'playing' || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const id = game.keys?.[event.code];
    if (!id) return;
    const target = event.target;
    if (target.isContentEditable || target.closest('input, textarea, select, a[href], summary')) return;
    if ((event.code === 'Space' || event.key === 'Enter') && target.closest('button')) return;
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
