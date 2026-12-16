// Only bootstrapGame opts into this clock, only inside the live editor.
// No virtual epoch, random stream, storage changes or automatic actions.
window.__ruojingEditClock = (signal, audio) => {
  const nativeNow = performance.now.bind(performance);
  const raf = requestAnimationFrame.bind(window), cancel = cancelAnimationFrame.bind(window);
  const timeout = setTimeout.bind(window), clear = clearTimeout.bind(window);
  const jobs = new Map(), restore = [];
  let offset = 0, frozenAt, serial = 0, stopAnimations, resumeAudio;
  const leases = new Set();
  const now = () => (frozenAt ?? nativeNow()) - offset;

  function override(object, key, fn) {
    const property = Object.getOwnPropertyDescriptor(object, key);
    Object.defineProperty(object, key, {value: fn, writable: true, configurable: true});
    restore.push(() => {
      if (object[key] !== fn) return;
      if (property) Object.defineProperty(object, key, property);
      else delete object[key];
    });
  }

  function arm(id, job) {
    if (leases.size) return;
    const fire = stamp => {
      if (leases.size || !jobs.has(id)) return;
      if (job.repeat) {
        job.due = now() + job.delay;
        arm(id, job);
      } else jobs.delete(id);
      if (job.frame) job.fn.call(window, stamp - offset);
      else job.fn.apply(window, job.args);
    };
    job.handle = job.frame ? raf(fire) : timeout(fire, Math.max(0, job.due - now()));
  }

  function schedule(frame, repeat) {
    return (fn, ms = 0, ...args) => {
      if (typeof fn !== 'function') throw TypeError('编辑预览只支持函数回调。');
      const delay = Math.max(0, Number(ms) || 0);
      const job = { frame, repeat, fn, args, delay, due: now() + delay };
      // Negative IDs do not collide with requests made before game startup.
      const id = --serial;
      jobs.set(id, job);
      arm(id, job);
      return id;
    };
  }

  function disarm(job) {
    if (job.handle !== undefined) (job.frame ? cancel : clear)(job.handle);
    job.handle = undefined;
  }

  function remove(frame) {
    return id => {
      const job = jobs.get(id);
      if (!job) return (frame ? cancel : clear)(id);
      if (job.frame === frame) { disarm(job); jobs.delete(id); }
    };
  }

  function resume() {
    offset += nativeNow() - frozenAt;
    frozenAt = undefined;
    for (const animation of stopAnimations) {
      if (animation.playState === 'paused') animation.play();
    }
    stopAnimations = [];
    resumeAudio?.();
    resumeAudio = undefined;
    if (!signal.aborted) for (const [id, job] of jobs) arm(id, job);
  }

  signal.addEventListener('abort', () => {
    if (leases.size) { leases.clear(); resume(); }
    for (const job of jobs.values()) disarm(job);
    jobs.clear();
    for (const undo of restore.reverse()) undo();
  }, { once: true });
  override(performance, 'now', now);
  override(window, 'requestAnimationFrame', schedule(true, false));
  override(window, 'cancelAnimationFrame', remove(true));
  override(window, 'setTimeout', schedule(false, false));
  override(window, 'setInterval', schedule(false, true));
  override(window, 'clearTimeout', remove(false));
  override(window, 'clearInterval', remove(false));
  for (const type of ['keydown', 'keyup', 'pointerdown', 'pointermove', 'pointerup', 'mousedown', 'mouseup',
    'touchstart', 'touchmove', 'touchend', 'click', 'wheel']) {
    window.addEventListener(type, event => {
      if (!leases.size) return;
      event.stopImmediatePropagation();
      if (event.cancelable) event.preventDefault();
    }, { capture: true, passive: false, signal });
  }

  return () => {
    if (signal.aborted) return;
    const lease = {};
    leases.add(lease);
    if (leases.size === 1) {
      frozenAt = nativeNow();
      for (const job of jobs.values()) disarm(job);
      stopAnimations = document.getAnimations().filter(item => item.playState === 'running');
      for (const animation of stopAnimations) animation.pause();
      resumeAudio = audio.suspendForEdit?.();
    }
    return () => { if (leases.delete(lease) && !leases.size) resume(); };
  };
};
