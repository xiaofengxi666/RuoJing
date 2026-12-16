(() => {
  if (window === parent) return;
  const { parent: origin, seed } = document.currentScript.dataset;
  const realTimeout = setTimeout.bind(window);
  let random = Number(seed);
  Object.defineProperty(window, '__ruojingSeed', { value: random });
  Math.random = () => {
    random = (Math.imul(random, 1664525) + 1013904223) >>> 0;
    return random / 4294967296;
  };

  // All frozen lanes share the preview origin. Start each one with its own
  // empty Web Storage, including live comparisons, checks and recordings.
  for (const key of ['localStorage', 'sessionStorage']) {
    const data = new Map();
    const store = {
      get length() { return data.size; },
      key: i => Array.from(data.keys())[i] ?? null,
      getItem: name => data.get(String(name)) ?? null,
      setItem(name, value) { data.set(String(name), String(value)); },
      removeItem(name) { data.delete(String(name)); },
      clear() { data.clear(); },
    };
    Object.defineProperty(window, key, { value: new Proxy(Object.create(null), {
      get: (_, name) => name in store ? Reflect.get(store, name) : data.get(name),
      set(_, name, value) { store.setItem(name, value); return true; },
      deleteProperty(_, name) { store.removeItem(name); return true; },
      has: (_, name) => name in store || data.has(name),
      ownKeys: () => Array.from(data.keys()).filter(name => !(name in store)),
      getOwnPropertyDescriptor: (_, name) => data.has(name) && !(name in store)
        ? { value: data.get(name), enumerable: true, configurable: true, writable: true } : undefined,
    }) });
  }

  const recording = new URLSearchParams(location.search).get('__ruojing_timeline') === 'record';
  const timeline = window.__ruojingTimeline?.({ observe, clickTarget, recording });
  if (recording) {
    const start = async event => {
      if (event.source !== parent || event.origin !== origin) return;
      const data = event.data;
      if (data?.type === 'ruojing.coplay.command' && data.action === 'ready'
          && typeof data.id === 'string' && /^[a-f0-9-]{36}$/.test(data.id)) {
        const reply = { type: 'ruojing.coplay.result', id: data.id };
        try { await timeline.waitReady(); }
        catch (error) { reply.error = String(error.message || error).slice(0, 160); }
        parent.postMessage(reply, origin);
        return;
      }
      if (data?.type !== 'ruojing.record.start') return;
      removeEventListener('message', start);
      const request = event.data.request;
      const finish = e => {
        if (e.source !== parent || e.origin !== origin || e.data?.type !== 'ruojing.record.stop' ||
            e.data.request !== request) return;
        timeline?.stop();
        removeEventListener('message', finish);
      };
      addEventListener('message', finish);
      parent.postMessage({ type: 'ruojing.record.clock', request, at: 0 }, origin);
      timeline?.start((at, state) => parent.postMessage({ type: 'ruojing.record.clock', request, at, state }, origin));
    };
    addEventListener('message', start);
    return;
  }
  const wait = timeline?.wait || (ms => new Promise(resolve => realTimeout(resolve, ms)));
  let release;
  function resume() {
    const callback = release;
    release = undefined;
    callback?.();
  }
  addEventListener('pagehide', resume);

  // Keep button identity across layouts. A canvas needs the exact hit point.
  function targetSelector(element) {
    if (!element || element.tagName === 'CANVAS') return '';
    const target = element.closest('button,a,input[type=button],input[type=submit],[role=button],[data-rj-action],[data-action]');
    if (target && /^[A-Za-z_][A-Za-z0-9_-]{0,60}$/.test(target.id) && document.querySelectorAll('#' + target.id).length === 1) {
      return '#' + target.id;
    }
    for (const { name, value } of (target || element).attributes) {
      if (!/^(data-rj-[a-z0-9_-]+|data-action)$/.test(name) || !/^[A-Za-z0-9_-]{1,40}$/.test(value)) continue;
      const selector = '[' + name + '="' + value + '"]';
      if (document.querySelectorAll(selector).length === 1) return selector;
    }
    return '';
  }

  // The replay runner clicks a named control at its center. A covered button
  // must not receive a synthetic click through a modal or an end screen.
  function clickable(target, x, y) {
    if (!target || target.closest(':disabled,[inert],[aria-disabled="true"]')) return false;
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rect.height) return false;
    const hit = document.elementFromPoint(x ?? rect.left + rect.width / 2, y ?? rect.top + rect.height / 2);
    const style = getComputedStyle(target);
    if (!target.contains(hit) || style.visibility !== 'visible' || style.pointerEvents === 'none') return false;
    for (let node = target; node; node = node.parentElement) {
      const css = getComputedStyle(node);
      if (css.opacity === '0' || css.contentVisibility === 'hidden') return false;
    }
    return true;
  }

  function controls() {
    const buttons = [];
    for (const element of document.querySelectorAll('button,[role=button],[data-rj-action],[data-action]')) {
      if (!clickable(element)) continue;
      const label = (element.getAttribute('aria-label') || element.innerText || '').trim().slice(0, 24);
      const selector = targetSelector(element);
      if (label && selector) buttons.push({ label, selector });
      if (buttons.length === 8) break;
    }
    return buttons;
  }

  function observe() {
    try {
      const state = window.__ruojingInspect?.();
      const raw = state && typeof state === 'object' && JSON.stringify(state);
      if (raw && raw.length <= 8000) return { state: JSON.parse(raw) };
    } catch {}
    return { text: (document.body?.innerText || '').trim().slice(0, 600) };
  }

  // This runs only on an explicit request in a disposable copy. Never
  // send input, change a tuning value, or write a verification receipt.
  async function checkStudio() {
    const table = new URL('tuning.json', location.href);
    const loaded = performance.getEntriesByType('resource').some(entry => {
      const url = new URL(entry.name);
      return url.origin === table.origin && url.pathname === table.pathname &&
        (!entry.responseStatus || entry.responseStatus === 200) && ['fetch', 'xmlhttprequest'].includes(entry.initiatorType);
    });
    const result = { ...observe(), loaded, setter: typeof window.__ruojingSetTuning === 'function', pause: 'missing' };
    if (typeof window.__ruojingPauseForEdit !== 'function') return result;
    result.pause = 'error';
    try {
      const restore = window.__ruojingPauseForEdit();
      if (typeof restore !== 'function') return result;
      try {
        result.before = observe().state;
        await wait(180);
        result.after = observe().state;
      } finally { restore(); }
      result.pause = 'resumed';
    } catch {}
    return result;
  }

  function clickTarget(input) {
    const { selector } = input;
    let { x: clientX, y: clientY } = input;
    let target;
    if (selector) {
      if (typeof selector !== 'string' || !/^(#[A-Za-z_][A-Za-z0-9_-]{0,60}|\[data-(rj-[a-z0-9_-]+|action)="[A-Za-z0-9_-]{1,40}"\])$/.test(selector)) throw Error('无法复用该操作目标');
      const matches = document.querySelectorAll(selector);
      if (matches.length !== 1) throw Error('未找到唯一的操作目标');
      target = matches[0];
      const rect = target.getBoundingClientRect();
      clientX = rect.left + rect.width / 2;
      clientY = rect.top + rect.height / 2;
    } else target = document.elementFromPoint(clientX, clientY);
    if (!clickable(target, clientX, clientY)) throw Error('此处不能点击');
    return { target, clientX, clientY };
  }

  async function step(input) {
    if (!input || !Number.isFinite(input.duration_ms)) throw Error('缺少操作时长');
    const duration = Math.max(60, Math.min(2500, input.duration_ms));
    if (input.kind === 'key' && /^(Arrow(Up|Down|Left|Right)|Space|Enter|Escape|ShiftLeft|Key[A-Z]|Digit[0-9])$/.test(input.code)) {
      const code = input.code;
      const key = code.startsWith('Key') ? code.slice(3).toLowerCase() : code.startsWith('Digit') ? code.slice(5)
        : ({ Space: ' ', ShiftLeft: 'Shift' })[code] ?? code;
      const target = document.activeElement || document.body;
      const send = type => target.dispatchEvent(new KeyboardEvent(type, { code, key, bubbles: true, cancelable: true }));
      send('keydown');
      await wait(duration);
      send('keyup');
    } else if (input.kind === 'click' && Number.isFinite(input.x) && Number.isFinite(input.y)) {
      const { target, clientX, clientY } = clickTarget(input);
      const fire = (type, buttons) => {
        const options = { clientX, clientY, bubbles: true, cancelable: true, buttons, pointerId: 1, pointerType: 'mouse', isPrimary: true };
        target.dispatchEvent(type.startsWith('pointer') ? new PointerEvent(type, options) : new MouseEvent(type, options));
      };
      fire('pointerdown', 1); fire('mousedown', 1);
      await wait(Math.min(duration, 500));
      fire('pointerup', 0); fire('mouseup', 0); fire('click', 0);
    } else throw Error('暂不支持同步此操作');
    await wait(100);
  }

  addEventListener('message', async event => {
    const data = event.data;
    if (event.source !== parent || event.origin !== origin || data?.type !== 'ruojing.coplay.command'
        || typeof data.id !== 'string' || !/^[a-f0-9-]{36}$/.test(data.id)) return;
    const reply = payload => parent.postMessage({ type: 'ruojing.coplay.result', id: data.id, ...payload }, origin);
    try {
      if (timeline) {
        reply(await timeline.run(data));
        return;
      }
      if (data.action === 'ready' || data.action === 'checkStudio') {
        for (let attempt = 0; attempt < 120 && window.__ruojingReady === false; attempt++) await wait(50);
        if (window.__ruojingReady === false) throw Error('游戏尚未准备好');
        if (data.action === 'checkStudio') {
          reply(await checkStudio());
          return;
        }
      } else if (data.action === 'locate' && Number.isFinite(data.x) && Number.isFinite(data.y)) {
        const hit = document.elementFromPoint(data.x, data.y);
        reply({ selector: targetSelector(hit) });
        return;
      } else if (data.action === 'check' && !release && data.input?.kind === 'click') {
        // Preflight all lanes before dispatch. For instance, one may already show the end screen.
        try { clickTarget(data.input); reply({ available: true }); }
        catch { reply({ available: false }); }
        return;
      } else if (data.action === 'pause') {
        if (document.pointerLockElement) document.exitPointerLock();
        if (!release) {
          const callback = window.__ruojingPauseForEdit?.();
          if (typeof callback === 'function') release = callback;
        }
      } else if (data.action === 'resume') resume();
      else if (data.action === 'step' && !release) await step(data.input);
      else if (data.action === 'pick' && release && Number.isFinite(data.x) && Number.isFinite(data.y)
          && data.x >= 0 && data.x < 1 && data.y >= 0 && data.y < 1) {
        const x = data.x * innerWidth, y = data.y * innerHeight;
        const element = document.elementFromPoint(x, y);
        const control = element?.closest('button,[role=button],[data-rj-action],[data-action]');
        const label = (control?.getAttribute('aria-label') || control?.innerText || element?.getAttribute('aria-label') || '').trim().slice(0, 60);
        let hit;
        try { hit = window.__rjTrace?.pickAt?.(x, y); } catch {}
        const entityType = typeof hit?.entityType === 'string' ? hit.entityType.slice(0, 120) : undefined;
        const entityId = Number.isSafeInteger(hit?.entityId) ? hit.entityId : undefined;
        reply({ entityType, entityId, selector: targetSelector(element), label });
        return;
      } else return;
      reply({ ...observe(), paused: !!release, canPause: typeof window.__ruojingPauseForEdit === 'function', controls: controls() });
    } catch (error) {
      reply({ error: String(error.message || error).slice(0, 160) });
    }
  });
})();
