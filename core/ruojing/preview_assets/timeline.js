// Only installed in a frozen replay frame. The game, timers, random stream and
// held keys remain alive at the cursor. Seeking backwards opens a fresh frame.
window.__ruojingTimeline = ({ observe, clickTarget, recording }) => {
  const realRaf = requestAnimationFrame.bind(window);
  const realTimeout = setTimeout.bind(window);
  const wait = ms => new Promise(resolve => realTimeout(resolve, ms));
  const timers = new Map(), frames = new Map(), held = new Map();
  const rules = [], pending = [];
  let pressed, recordMark;
  let marks = [], nextMark = 0;
  let now = 0, frame = 1, serial = 0, calls = 0, running = false, live = false;
  let fault = '', ready = false, cursor = 0, limited = false;
  const recordError = e => { fault = String(e.message || e.reason || '资源加载失败').slice(0, 160); };
  // A branch must not update the creator's browser saves or the other lanes.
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
    Object.defineProperty(window, key, { value: new Proxy(store, {
      get: (target, name) => name in target ? target[name] : data.get(name),
      set(_, name, value) { store.setItem(name, value); return true; },
      deleteProperty(_, name) { store.removeItem(name); return true; },
    }) });
  }
  addEventListener('error', recordError, true);
  addEventListener('unhandledrejection', recordError);
  Object.defineProperty(performance, 'now', { value: () => now });
  const epoch = Date.UTC(2026, 0, 1);
  const NativeDate = Date;
  window.Date = new Proxy(NativeDate, {
    get: (target, key) => key === 'now' ? () => epoch + Math.floor(now) : target[key],
    apply: () => new NativeDate(epoch + now).toString(),
    construct: (target, args, constructor) => Reflect.construct(target, args.length ? args : [epoch + now], constructor),
  });
  window.requestAnimationFrame = callback => { frames.set(++serial, callback); return serial; };
  window.cancelAnimationFrame = id => frames.delete(id);
  function schedule(repeat) {
    return (fn, delay, ...args) => {
      if (typeof fn !== 'function') throw Error('回放不支持字符串计时器');
      const ms = Math.max(1, Number(delay) || 0);
      timers.set(++serial, { at: now + ms, interval: repeat ? ms : 0, fn, args });
      return serial;
    };
  }
  window.setTimeout = schedule(false);
  window.setInterval = schedule(true);
  window.clearTimeout = window.clearInterval = id => timers.delete(id);
  // Optional instrumentation records actual predicates (including false ones).
  window.__ruojingTraceRule = (label, passed, conditions = {}, source = '') => {
    if (typeof label !== 'string' || !label || typeof passed !== 'boolean') return passed;
    const tests = Object.entries(conditions || {}).filter(([, value]) => typeof value === 'boolean')
      .slice(0, 12).map(([name, value]) => [name.slice(0, 80), value]);
    // For sub-millisecond ticks, use the first integer cursor including the
    // tick. Rounding down would label a frame before its predicate has run.
    rules.push({ at: Math.ceil(now), label: label.slice(0, 80), passed, tests, source: String(source).slice(0, 120) });
    if (rules.length > 64) { rules.shift(); limited = true; }
    return passed;
  };

  // Games can opt in to changing the predicate itself. The game still owns
  // all consequences (scoring, transitions, presentation, save logic).
  let intervention = null, evaluations = 0, different = 0, firstChange;
  function editable() {
    // __ruojingRules is already the {createState, step} reducer in older games.
    const book = typeof window.__ruojingPredicates === 'function' ? window.__ruojingPredicates() : [];
    if (!Array.isArray(book)) return [];
    const keys = new Set();
    return book.slice(0, 16).flatMap(item => {
      if (!item || !/^[a-z][a-z0-9_]{0,39}$/.test(item.id) || keys.has(item.id) ||
          typeof item.label !== 'string' || !item.label || item.label.length > 80 ||
          !Array.isArray(item.conditions) || item.conditions.length < 1 || item.conditions.length > 12 ||
          new Set(item.conditions).size !== item.conditions.length ||
          !item.conditions.every(name => typeof name === 'string' && name.trim() && name.length <= 80)) return [];
      keys.add(item.id);
      return [{ id: item.id, label: item.label, conditions: [...item.conditions] }];
    });
  }

  window.__ruojingResolveRule = (id, conditions, source = '') => {
    const spec = editable().find(item => item.id === id);
    const entries = Object.entries(conditions);
    if (!spec || entries.length !== spec.conditions.length ||
        entries.some(([key, value]) => typeof value !== 'boolean' || !spec.conditions.includes(key))) {
      throw Error('规则声明与实际条件不一致，无法核对推演。');
    }
    const original = entries.every(([, value]) => value);
    let passed = original, changed = '';
    if (intervention && id === intervention.id) {
      const { mode, name } = intervention;
      if (JSON.stringify(spec) !== intervention.signature) throw Error('运行中规则定义已变化，请从目标关卡重新分岔。');
      if (mode === 'any') {
        passed = entries.some(([, value]) => value);
        changed = '满足任意条件';
      } else if (mode === 'omit') {
        passed = entries.every(([key, value]) => key === name || value);
        changed = '免除「' + name + '」';
      } else {
        passed = entries.every(([key, value]) => key === name ? !value : value);
        changed = '反转「' + name + '」';
      }
      evaluations++;
      if (original !== passed) {
        different++;
        firstChange ??= Math.ceil(now);
      }
    }
    window.__ruojingTraceRule(spec.label, passed, conditions, source);
    rules[rules.length - 1].id = spec.id;
    if (changed) rules[rules.length - 1].edit = changed;
    return passed;
  };

  function intervene(edit) {
    const spec = editable().find(item => item.id === edit.id);
    const { mode, name } = edit;
    if (!spec || !['any', 'omit', 'invert'].includes(mode) || (mode !== 'invert' && spec.conditions.length < 2)
        || (mode !== 'any' && !spec.conditions.includes(name))) throw Error('所选规则或条件不可用。');
    intervention = { id: spec.id, mode, name, signature: JSON.stringify(spec) };
  }

  function keyEvent(code, down) {
    if (!/^(Arrow(Up|Down|Left|Right)|Space|Enter|Escape|ShiftLeft|Key[A-Z]|Digit[0-9])$/.test(code)) throw Error('无效的录制按键');
    const key = code.startsWith('Key') ? code.slice(3).toLowerCase() : code.startsWith('Digit') ? code.slice(5)
      : ({ Space: ' ', ShiftLeft: 'Shift' })[code] ?? code;
    const target = document.activeElement || document.body;
    if (down) held.set(code, true);
    else held.delete(code);
    const event = new KeyboardEvent(down ? 'keydown' : 'keyup',
      { code, key: held.has('ShiftLeft') && code.startsWith('Key') ? key.toUpperCase() : key,
        shiftKey: held.has('ShiftLeft'), bubbles: true, cancelable: true });
    Object.defineProperty(event, 'timeStamp', { value: now });
    target.dispatchEvent(event);
  }

  function dispatch({ input, up }) {
    if (input.kind === 'key') return keyEvent(input.code, !up);
    if (input.kind !== 'click') throw Error('仅支持桌面按键和点击回放。');
    if (!up) pressed = clickTarget(input);
    if (!pressed) throw Error('未能还原鼠标按下的位置。');
    const { target, clientX, clientY } = pressed;
    for (const type of up ? ['pointerup', 'mouseup', 'click'] : ['pointerdown', 'mousedown']) {
      const options = { clientX, clientY, pointerType: 'mouse', pointerId: 1, isPrimary: true,
        buttons: type.endsWith('down') ? 1 : 0, bubbles: true, cancelable: true };
      const event = type.startsWith('pointer') ? new PointerEvent(type, options) : new MouseEvent(type, options);
      Object.defineProperty(event, 'timeStamp', { value: now });
      target.dispatchEvent(event);
      if (type === 'mousedown' && target.tabIndex >= 0) target.focus({ preventScroll: true });
    }
    if (up) pressed = undefined;
  }

  function invoke(fn, ...args) {
    if (!live && ++calls > 100000) throw Error('回放计算量过大，请缩短选段。');
    fn.apply(window, args);
  }

  // Events at the cursor itself belong to the suffix. Advance simulation
  // ticks first, then take the checkpoint, then dispatch those inputs.
  async function advance(end, includeEnd, samples) {
    if (!Number.isSafeInteger(end) || end < now || !live && end > 180000) throw Error('时间超出回放范围。');
    const sampleStep = samples ? Math.max(100, Math.ceil((end - now) / 128)) : Infinity;
    let sampleAt = now + sampleStep;
    while (true) {
      const nextFrame = frame * 1000 / 60;
      const nextInput = pending[cursor]?.at ?? Infinity;
      const markAt = marks[nextMark] ?? Infinity;
      let next = Math.min(nextFrame, nextInput, sampleAt, markAt);
      for (const timer of timers.values()) next = Math.min(next, timer.at);
      if (next > end) break;
      now = next;
      for (const [id, timer] of timers) {
        if (timer.at !== next) continue;
        if (timer.interval) timer.at += timer.interval;
        else timers.delete(id);
        invoke(timer.fn, ...timer.args);
        await Promise.resolve();
      }
      if (nextFrame === next) {
        frame++;
        for (const id of [...frames.keys()]) {
          const fn = frames.get(id);
          if (frames.delete(id)) invoke(fn, now);
          await Promise.resolve();
        }
        if (recordMark && (now === 250 || now % 1000 === 0) && now <= 180000) {
          recordMark(now, observe().state);
        }
        if (!live && frame % 180 === 0) await wait(0);
      }
      // Sample after this frame but before dispatching inputs at the same time.
      if (markAt === next) {
        nextMark++;
        if (samples) samples.push({ at: next, clock: true, ...observe() });
      }
      if (sampleAt === next) {
        if (next < end && markAt !== next) samples.push({ at: next, ...observe() });
        sampleAt += sampleStep;
      }
      if (nextInput === next) {
        if (next === end && !includeEnd) break;
        const event = pending[cursor++];
        dispatch(event);
        await Promise.resolve();
        if (samples) samples.push({ at: next, index: event.index, up: event.up, ...observe() });
      }
    }
    now = end;
    if (fault && !live) throw Error(fault);
  }

  function play() {
    live = true;
    pending.length = cursor;
    marks = [];
    for (const code of [...held.keys()]) keyEvent(code, false);
    if (pressed) dispatch({ input: { kind: 'click' }, up: true });
    let last;
    const tick = async stamp => {
      if (last !== undefined) await advance(now + Math.min(100, Math.round(stamp - last)), true);
      last = stamp;
      realRaf(tick);
    };
    realRaf(tick);
  }

  async function waitReady() {
    for (let i = 0; i < 160 && window.__ruojingReady === false; i++) await wait(25);
    if (window.__ruojingReady === false) throw Error('加载超时，请检查游戏资源。准备阶段不能依赖虚拟时钟。');
    if (fault) throw Error(fault);
  }

  // From-start recordings and replay now share the timer queue, RAF ticks,
  // epoch and random stream. Native input arrives at the last completed tick.
  if (recording) return {
    waitReady,
    start(mark) { if (!live) { recordMark = mark; play(); } },
    stop() { recordMark = undefined; },
  };

  async function measure(data) {
    const { values, start, length, axes } = data;
    if (!Number.isSafeInteger(start) || start < 0 || start > 3000 ||
        !Number.isSafeInteger(length) || length < 100 || length > 20000 ||
        !Array.isArray(axes) || axes.length !== 2 || axes[0] === axes[1] ||
        !axes.every(name => typeof name === 'string' && name.length <= 120 && name.split('.').length <= 4) ||
        !values || Object.keys(values).length > 5) throw Error('无效的轨迹测量参数。');
    for (const [id, value] of Object.entries(values)) {
      if (!/^[a-z][a-z0-9_]{0,39}$/.test(id) || !Number.isFinite(value)
          || window.__ruojingSetTuning?.(id, value) !== value) throw Error('游戏未确认参数 ' + id + '，无法测量。');
    }
    await advance(start, false);
    const points = [];
    for (let frame = 0; frame <= Math.ceil(length * 60 / 1000); frame++) {
      const t = Math.min(length, Math.ceil(frame * 1000 / 60));
      if (frame) await advance(start + t, true);
      const state = observe().state;
      const [x, y] = axes.map(name => {
        const value = name.split('.').reduce((v, key) => v && Object.hasOwn(v, key) ? v[key] : undefined, state);
        if (!Number.isFinite(value)) throw Error('游戏未持续报告数值字段「' + name + '」，请检查坐标路径或开局按键。');
        return value;
      });
      points.push({ x, y, t });
    }
    return { points };
  }

  let context;
  async function run(data) {
    if (!data.context || ready && data.context !== context) throw Error('副本已被替换，请重新恢复。');
    if (running || live) throw Error('该副本已在运行。');
    running = true;
    try {
      const samples = [];
      if (data.action === 'seek' && !ready) {
        await waitReady();
        if (!Array.isArray(data.events) || data.events.length > 512) throw Error('无效的输入记录。');
        for (const [index, input] of data.events.entries()) {
          if (!Number.isSafeInteger(input.t) || input.t < 0 || !Number.isSafeInteger(input.duration_ms)
              || input.duration_ms < 0 || input.duration_ms > 180000) throw Error('无效的时间。');
          // Inputs are posted on release, so a chord can arrive in reverse order.
          const order = input.order ?? [index * 2, index * 2 + 1];
          if (!Array.isArray(order) || order.length !== 2 || !order.every(Number.isSafeInteger)
              || order[0] < 0 || order[0] >= order[1]) throw Error('无效的输入顺序。');
          pending.push({ at: input.t, order: order[0], index, input, up: false });
          pending.push({ at: input.t + input.duration_ms, order: order[1], index, input, up: true });
        }
        marks = data.marks ?? [];
        if (!Array.isArray(marks) || marks.length > 182 || marks.some((at, i) =>
          !Number.isSafeInteger(at) || at <= 0 || at > 180000 || (i && at <= marks[i - 1]))) {
          throw Error('录制时间标记无效，请重新录制。');
        }
        pending.sort((a, b) => a.at - b.at || a.order - b.order);
        samples.push({ at: 0, ...observe() });
        await advance(data.at, false, samples);
        ready = true;
        context = data.context;
      } else if (data.action === 'measure' && ready && now === 0) {
        return await measure(data);
      } else if (data.action === 'forward' && ready) {
        if (data.edit?.rule) intervene(data.edit.rule);
        else if (data.edit) {
          const { id, value } = data.edit;
          if (!/^[a-z][a-z0-9_]{0,39}$/.test(id) || !Number.isFinite(value)
              || window.__ruojingSetTuning?.(id, value) !== value) throw Error('游戏未确认这次规则修改，无法可靠推演。');
        }
        samples.push({ at: now, ...observe() });
        await advance(data.at, true, samples);
      } else if (data.action === 'live' && ready) {
        play();
        return {};
      } else throw Error('请重新恢复现场。');
      return { at: now, samples, held: [...held.keys(), ...(pressed ? ['鼠标左键'] : [])], rules: rules.slice(), limited, editable: editable(),
        applied: intervention && { evaluations, different, firstChange }, ...observe() };
    } finally { running = false; }
  }
  return { wait, run };
};
