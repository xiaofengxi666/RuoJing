// Standalone, opt-in adaptive director. No remote calls, account or saved profile.
(() => {
  'use strict';
  const config = __RUOJING_DIRECTOR_CONFIG__;
  const host = document.createElement('div');
  host.id = 'ruojing-local-director';
  const root = host.attachShadow({ mode: 'open' });
  const styles = document.createElement('style');
  styles.textContent = `
    :host { all:initial; position:fixed; right:max(10px,env(safe-area-inset-right)); bottom:max(10px,env(safe-area-inset-bottom));
      display:flex; flex-direction:column; gap:8px; align-items:end; z-index:2147483600;
      color:#edfcff; font:14px/1.55 system-ui,sans-serif; pointer-events:none }
    button, aside { pointer-events:auto; box-sizing:border-box; color:inherit; background:#14283bf5;
      border:1px solid #65869d; border-radius:12px; box-shadow:0 4px 18px #06131e33 }
    button { cursor:pointer; font:inherit; padding:7px 11px; min-height:36px; touch-action:manipulation }
    button:focus-visible { outline:3px solid #f8ce7a; outline-offset:2px }
    button[aria-pressed=true], #enable { color:#173338; background:#98e7d4 }
    aside { width:min(285px,90vw); max-height:65vh; padding:13px; overflow:auto; overflow-wrap:anywhere }
    p { margin:4px 0 10px; white-space:pre-wrap }
    aside button { margin-right:5px }
  `;
  const panel = document.createElement('aside');
  panel.hidden = true;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.textContent = '局内引导';
  toggle.setAttribute('aria-pressed', 'false');
  // Keyboard activation of the guide must not also trigger a game move.
  for (const name of ['keydown', 'keyup', 'pointerdown', 'pointerup', 'click']) {
    host.addEventListener(name, event => event.stopPropagation());
  }
  root.append(styles, panel, toggle);
  document.body.append(host);
  const labels = { resource: '资源量', challenge: '挑战强度', music: '音乐层次', event: '事件频率', story: '剧情间隔', pace: '节拍时长' };
  const signals = Object.entries(config.signals || {}).filter(([, value]) => value !== 1);
  const aidDelay = config.aid_delay || 0;
  let hintsOnly = false, unconfirmed = [], confirmed = [], round;
  const activeSignals = new Set();
  let enabled = false, changed = false, losses = 0, playing = false, activeLevel;
  let inputs = 0, repeated = 0, prior, reason = '', timer, lastResult, assisted = false;
  function clearInputs() { inputs = repeated = 0; prior = undefined; }
  function input(event) {
    if (!enabled || event.repeat || event.composedPath().includes(host)) return;
    const action = event.code || event.target;
    if (prior === action) repeated++;
    inputs++;
    prior = action;
  }
  function adapt(on) {
    if (config.assist) {
      const { id, original, value } = config.assist;
      if (on && !changed || !on && changed) {
        const next = on ? value : original;
        try { if (window.__ruojingSetTuning?.(id, next) === next) changed = on; } catch {}
      }
    }
    assisted = on;
    const accepted = new Set();
    const modifiers = Object.fromEntries(signals.map(([key, value]) => [key, on ? value : 1]));
    window.dispatchEvent(new CustomEvent('ruojing:adapt', { detail: {
      enabled: on, pace: on ? config.pace : 1, hint: on ? reason : '', failures: on ? losses : 0,
      modifiers, accept: key => accepted.add(key),
    }}));
    const requested = [...signals.map(([key]) => key), ...(config.pace !== 1 ? ['pace'] : [])];
    for (const key of requested) {
      if (!accepted.has(key)) continue;
      if (on) activeSignals.add(key);
      else activeSignals.delete(key);
    }
    unconfirmed = requested.filter(key => !accepted.has(key)).map(key => labels[key]);
    confirmed = requested.filter(key => accepted.has(key)).map(key =>
      labels[key] + ' ×' + (key === 'pace' ? config.pace : config.signals[key]));
  }
  function close() { panel.hidden = true; }
  function show(message, options) {
    panel.replaceChildren();
    const text = document.createElement('p');
    text.textContent = message;
    text.setAttribute('role', 'status');
    panel.append(text);
    for (const [label, fn, id] of options) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = label; button.id = id;
      button.addEventListener('click', fn);
      panel.append(button);
    }
    panel.hidden = false;
  }
  function reset() {
    losses = 0; reason = ''; clearInputs();
    if (assisted || changed || activeSignals.size) adapt(false);
    close();
    const left = [...(changed ? ['辅助参数'] : []), ...Array.from(activeSignals, key => labels[key])];
    if (left.length) show('游戏未确认' + left.join('、') + '恢复。请重新载入游戏以恢复原设置。', [['知道了', close, 'close']]);
  }
  function panelText() {
    let message = '引导已开启 · 连续失败 ' + losses + ' 次';
    if (reason) message += '\n' + config.hints[reason];
    if (!assisted && (changed || activeSignals.size)) message += '\n游戏未确认恢复原设置，请重新载入游戏。';
    if (hintsOnly) message += '\n只看提示，不调整游戏。';
    if (assisted && confirmed.length) message += '\n游戏已确认调整 · ' + confirmed.join('、') + '。';
    if (assisted && unconfirmed.length) message += '\n游戏未确认' + unconfirmed.join('、') + '调整。';
    if (assisted && config.assist) message += changed
      ? '\n已启用授权的参数辅助 · ' + config.assist.name + ' ' + config.assist.original + ' → ' + config.assist.value + '。'
      : '\n游戏未接受参数辅助。';
    return message;
  }
  function menu() {
    show(panelText(), [['收起', close, 'close'], ['关闭引导', disable, 'disable']]);
  }
  function outcome(result, level, cause) {
    if (!enabled) return;
    if (level != null && activeLevel != null && level !== activeLevel) reset();
    if (level != null) activeLevel = level;
    if (result === 'won') { reset(); return; }
    if (result !== 'lost') return;
    losses++;
    if (losses >= config.threshold) {
      reason = ['clarity', 'execution', 'strategy'].includes(cause) ? cause
        : inputs <= 1 ? 'clarity' : repeated / (inputs - 1) >= .7 ? 'strategy' : 'execution';
      const eligible = !hintsOnly && losses >= config.threshold + aidDelay && (!config.aid_causes || config.aid_causes.includes(reason));
      if (eligible && (config.assist || config.pace !== 1 || signals.length)) adapt(true);
      else if (assisted || changed || activeSignals.size) adapt(false);
      menu();
    }
    clearInputs();
  }
  function listen(event) {
    const d = event.detail;
    if (!d || typeof d !== 'object') return;
    if (d.round != null && ['won', 'lost'].includes(d.result)) {
      if (d.round === round && d.level === activeLevel) return;
      round = d.round;
    }
    outcome(d.result, d.level, d.cause);
  }
  // Match the labels accepted by reported_phase, including split DSL results.
  function reportedResult(state) {
    const text = value => typeof value === 'string' ? value.trim().toLowerCase() : '';
    const outcome = value => /^(won|win|victory|cleared|clear|胜利|通关)$/.test(value) ? 'won'
      : /^(lost|lose|failed|defeat|dead|game_over|gameover|失败)$/.test(value) ? 'lost' : '';
    const phase = text(state.phase) || text(state.status);
    if (!phase || /^(over|end|ended|finished|result|gameover|game_over)$/.test(phase)) {
      return outcome(text(state.result) || text(state.outcome)) || outcome(phase);
    }
    return outcome(phase);
  }
  function poll() {
    if (!enabled) return;
    let state;
    try { state = window.__ruojingInspect?.(); } catch { return; }
    if (!state) return;
    const result = reportedResult(state);
    const level = state.level ?? state.stage;
    if (activeLevel != null && level != null && level !== activeLevel) {
      reset(); lastResult = undefined; playing = false;
    }
    activeLevel = level;
    if (playing && result && result !== lastResult) outcome(result, level);
    playing = !result;
    lastResult = result;
  }
  async function enable(only = false) {
    const prompt = root.getElementById('enable');
    if (config.assist && !only) {
      try {
        const doc = await (await fetch('tuning.json', { cache: 'no-store' })).json();
        const item = doc.parameters.find(p => p.id === config.assist.id);
        if (item?.value !== config.assist.original) throw Error();
      } catch {
        if (!panel.hidden && !enabled && root.getElementById('enable') === prompt) {
          show('辅助参数不可用或已变化，可只开启提示。', [['只看提示', () => enable(true), 'hints'], ['暂不开启', close, 'close']]);
        }
        return;
      }
      if (panel.hidden || enabled || root.getElementById('enable') !== prompt) return;
    }
    enabled = true; playing = false; lastResult = activeLevel = round = undefined; hintsOnly = only;
    toggle.textContent = '引导已开'; toggle.setAttribute('aria-pressed', 'true');
    addEventListener('keydown', input, true); addEventListener('pointerdown', input, true);
    if (config.source === 'event') addEventListener('ruojing:outcome', listen);
    else { poll(); timer = setInterval(poll, 200); }
    close();
  }
  function disable() {
    enabled = false;
    clearInterval(timer);
    removeEventListener('ruojing:outcome', listen);
    removeEventListener('keydown', input, true); removeEventListener('pointerdown', input, true);
    toggle.textContent = '局内引导'; toggle.setAttribute('aria-pressed', 'false');
    reset();
  }
  toggle.onclick = () => {
    if (!panel.hidden) return close();
    if (enabled) return menu();
    const scope = [config.pace !== 1 ? '节奏建议 ×' + config.pace : '',
      ...signals.map(([key, value]) => labels[key] + '建议 ×' + value),
      config.assist ? config.assist.name + ' ' + config.assist.original + ' → ' + config.assist.value : ''].filter(Boolean);
    const causes = { clarity: '规则不清', strategy: '策略重复', execution: '操作困难' };
    const eligible = (config.aid_causes || Object.keys(causes)).map(key => causes[key]).join('、');
    const help = scope.length ? '连续失败 ' + (config.threshold + aidDelay) + ' 次且可能因' + eligible + '时，允许 ' + scope.join('、') + '。' : '';
    const choices = [['本局开启', () => enable(), 'enable']];
    if (scope.length) choices.push(['只看提示', () => enable(true), 'hints']);
    choices.push(['暂不开启', close, 'close']);
    show('仅在本机统计本局胜负、操作次数与重复情况。连续失败 ' + config.threshold +
      ' 次显示提示。' + help + '随时可关闭，胜利后恢复。不会上传或保存。', choices);
  };
  addEventListener('pagehide', disable);
})();
