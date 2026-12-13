(() => {
  const audio = new Map(), mesh = new Map(), paints = new Map();
  let active = null, frame = 0;
  const sourcePath = value => {
    if (!value || typeof value !== "string") return null;
    const url = new URL(value, location.href);
    return url.origin === location.origin ? decodeURIComponent(url.pathname.slice(1)) : null;
  };
  const levels = () => Object.fromEntries([...audio].map(([id, {node, data}]) => {
    node.getFloatTimeDomainData(data);
    const rms = Math.sqrt(data.reduce((sum, value) => sum + value * value, 0) / data.length);
    return [id, Number(rms.toFixed(6))];
  }));
  const coversPoint = (element, centerX, centerY) => {
    const hit = () => element.contains(document.elementFromPoint(centerX, centerY));
    if (hit()) return true;
    if (getComputedStyle(element).pointerEvents !== "none") return false;
    const original = element.getAttribute("style");
    try {
      element.setAttribute("style", `${original ?? ""};pointer-events:auto!important`);
      return hit();
    } finally {
      if (original === null) element.removeAttribute("style");
      else element.setAttribute("style", original);
    }
  };
  const visibleRect = (element, left, top, width, height) => {
    const x = Math.max(0, left), y = Math.max(0, top);
    const right = Math.min(innerWidth, left + width), bottom = Math.min(innerHeight, top + height);
    if (right - x < 2 || bottom - y < 2) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (+style.opacity <= 0.05 || style.visibility !== "visible") return false;
    }
    return coversPoint(element, (x + right) / 2, (y + bottom) / 2);
  };
  const wrap = (prototype, method, observe) => {
    const original = prototype[method];
    prototype[method] = function (...args) {
      const result = original.apply(this, args);
      observe(this, args);
      return result;
    };
  };
  wrap(CanvasRenderingContext2D.prototype, "clearRect", (ctx, args) => {
    if (args[0] <= 0 && args[1] <= 0 && args[2] >= ctx.canvas.width && args[3] >= ctx.canvas.height)
      paints.delete(ctx.canvas);
  });
  wrap(CanvasRenderingContext2D.prototype, "drawImage", (ctx, [image, ...args]) => {
    const path = sourcePath(image.currentSrc);
    if (!path || ctx.globalAlpha <= 0.05 || paints.size >= 16 && !paints.has(ctx.canvas)) return;
    const [x, y, width = image.naturalWidth, height = image.naturalHeight] = args.length === 8 ? args.slice(4) : args;
    const transform = ctx.getTransform();
    const a = transform.transformPoint({x, y}), b = transform.transformPoint({x: x + width, y});
    const c = transform.transformPoint({x, y: y + height}), d = transform.transformPoint({x: x + width, y: y + height});
    const minX = Math.min(a.x, b.x, c.x, d.x), maxX = Math.max(a.x, b.x, c.x, d.x);
    const minY = Math.min(a.y, b.y, c.y, d.y), maxY = Math.max(a.y, b.y, c.y, d.y);
    const list = paints.get(ctx.canvas) || new Map();
    if (list.size < 64 || list.has(path)) list.set(path, {minX, maxX, minY, maxY});
    paints.set(ctx.canvas, list);
  });
  const sceneRegion = () => {
    const marked = document.querySelector('[data-rj-scene]');
    const candidates = marked ? [marked] : document.querySelectorAll('canvas,svg,[role="grid"],#board,#grid');
    let largest = innerWidth * innerHeight * .12, region = null;
    for (const element of Array.from(candidates).slice(0, 24)) {
      const rect = element.getBoundingClientRect();
      const area = rect.width * rect.height;
      if (area < largest || rect.left < 0 || rect.top < 0 || rect.right > innerWidth || rect.bottom > innerHeight
          || element.closest('[data-rj-hud],button') || !visibleRect(element, rect.left, rect.top, rect.width, rect.height)) continue;
      largest = area;
      region = [Math.ceil(rect.left), Math.ceil(rect.top), Math.floor(rect.right), Math.floor(rect.bottom)];
    }
    return region;
  };
  const snapshot = () => {
    const paths = new Set();
    for (const image of [...document.images].slice(0, 100)) {
      if (!image.complete || !image.naturalWidth) continue;
      const r = image.getBoundingClientRect();
      if (visibleRect(image, r.x, r.y, r.width, r.height)) paths.add(sourcePath(image.currentSrc));
    }
    for (const [canvas, draws] of paints) {
      const r = canvas.getBoundingClientRect(), sx = r.width / canvas.width, sy = r.height / canvas.height;
      for (const [path, box] of draws) {
        const left = Math.max(0, box.minX), top = Math.max(0, box.minY);
        const width = Math.min(canvas.width, box.maxX) - left, height = Math.min(canvas.height, box.maxY) - top;
        if (visibleRect(canvas, r.x + left * sx, r.y + top * sy, width * sx, height * sy)) paths.add(path);
      }
    }
    for (const [path, sample] of mesh) {
      const r = sample.canvas.getBoundingClientRect();
      if (performance.now() - sample.at <= 500 && visibleRect(sample.canvas, r.x, r.y, r.width, r.height))
        paths.add(path);
    }
    return {assets: [...paths].filter(Boolean).slice(0, 64), audio: levels(), scene_region: sceneRegion()};
  };
  const value = spec => {
    if (spec.source === "text") return document.body?.innerText;
    try {
      const state = window.__ruojingInspect?.();
      if (spec.source === "event") {
        return state?.events?.findLast(item => item.event === spec.path)?.seq ?? 0;
      }
      return spec.path.split(".").reduce((item, key) => item?.[key], state);
    } catch { return undefined; }
  };
  const tick = () => {
    if (!active) return;
    if (active.started !== null && active.response_ms === null && active.spec) {
      const after = value(active.spec);
      if (active.before !== undefined && after !== undefined && JSON.stringify(after) !== active.before)
        active.response_ms = Math.max(0, Math.round(performance.now() - active.started));
    }
    for (const [id, level] of Object.entries(levels())) active.audio_peak[id] = Math.max(active.audio_peak[id] || 0, level);
    frame = requestAnimationFrame(tick);
  };
  const control = event => event.target instanceof Element ?
    event.target.closest("[data-rj-touch],button,[role=button],input,canvas") : null;
  for (const type of ["keydown", "pointerdown", "touchstart"]) {
    addEventListener(type, event => {
      if (event.isTrusted && active && active.started === null) {
        active.started = performance.now();
        const target = control(event);
        if (event.pointerType === "touch") active.touchPointer = event.pointerId;
        if (target) {
          const {x, y, width, height} = target.getBoundingClientRect();
          active.target = {id: target.id, x, y, width, height};
        }
      }
    }, {capture: true, passive: true});
  }
  addEventListener("click", event => {
    if (!event.isTrusted || !active?.target?.id || event.pointerType !== "touch" ||
        event.pointerId !== active.touchPointer) return;
    const clicked = control(event)?.id;
    if (clicked && clicked !== active.target.id) active.touchClick = clicked.slice(0, 64);
  }, {capture: true, passive: true});
  Object.defineProperty(window, "__rjProductionProbe", {value: Object.freeze({
    audio(id, node) {
      if ((id === "music" || id === "sfx") && node instanceof AnalyserNode)
        audio.set(id, {node, data: new Float32Array(node.fftSize)});
    },
    mesh(renderer, material, resource) {
      const path = sourcePath(resource);
      const image = material?.map?.image;
      if (path && (sourcePath(image?.currentSrc || image?.src) === path || /\.glb$/i.test(path)) &&
          renderer?.domElement instanceof HTMLCanvasElement && (mesh.size < 64 || mesh.has(path)))
        mesh.set(path, {canvas: renderer.domElement, at: performance.now()});
    },
    arm(spec) {
      cancelAnimationFrame(frame);
      active = {spec, before: spec ? JSON.stringify(value(spec)) : undefined, started: null,
        response_ms: null, target: null, audio_peak: {}};
      frame = requestAnimationFrame(tick);
    },
    result() {
      cancelAnimationFrame(frame);
      const result = active && {response_ms: active.response_ms, target: active.target, audio_peak: active.audio_peak};
      if (active?.touchClick) result.touch_click = active.touchClick;
      active = null;
      return result;
    },
    snapshot
  })});
})();
