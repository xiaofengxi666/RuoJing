(() => {
  const audio = new Map(), mesh = new Map(), paints = new Map();
  let tracked = [];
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
  // A full-viewport HUD can receive pointer events even where it paints nothing.
  // Only look through plain layout boxes. Never skip a control, text, artwork,
  // a backdrop or a generated overlay just because its background is clear.
  const bareLayer = (node, x, y) => {
    if (!node.matches("div,section,main,article,aside,header,footer,nav") || node.shadowRoot ||
        node.childNodes.length > 64 || node.matches("[role], [data-rj-touch], [contenteditable]")) return false;
    const style = getComputedStyle(node);
    if (style.backgroundColor !== "rgba(0, 0, 0, 0)" || style.backgroundImage !== "none" ||
        style.boxShadow !== "none" || style.filter !== "none" || style.backdropFilter !== "none" ||
        style.maskImage !== "none" || style.outlineStyle !== "none" || style.borderImageSource !== "none" ||
        style.borderWidth !== "0px" || style.mixBlendMode !== "normal") return false;
    for (const pseudo of ["::before", "::after"]) {
      if (getComputedStyle(node, pseudo).content !== "none") return false;
    }
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE && child.textContent.trim()) return false;
      if (child.nodeType !== Node.ELEMENT_NODE) continue;
      const rect = child.getBoundingClientRect();
      if (rect.left <= x && rect.right > x && rect.top <= y && rect.bottom > y) return false;
    }
    return true;
  };
  const withPointerEvents = (element, hit) => {
    if (getComputedStyle(element).pointerEvents !== "none") return hit();
    const original = element.getAttribute("style");
    try {
      element.setAttribute("style", `${original ?? ""};pointer-events:auto!important`);
      return hit();
    } finally {
      if (original === null) element.removeAttribute("style");
      else element.setAttribute("style", original);
    }
  };
  const coversPoint = (element, centerX, centerY) => {
    const hit = () => {
      const top = document.elementFromPoint(centerX, centerY);
      if (element.contains(top)) return true;
      if (!(element instanceof HTMLCanvasElement) || !top) return false;
      const stack = document.elementsFromPoint(centerX, centerY);
      const depth = stack.indexOf(element);
      return depth > 0 && depth <= 4 && stack.slice(0, depth).every(node => bareLayer(node, centerX, centerY));
    };
    return withPointerEvents(element, hit);
  };
  // Images and canvas bitmaps share the same CSS object-fit projection. Clip to the content box even
  // when object-fit:cover projects the bitmap beyond either of its edges.
  const bitmapProjection = (element, width, height, background = false) => {
    const style = getComputedStyle(element), r = element.getBoundingClientRect();
    const px = name => parseFloat(style[name]) || 0;
    const w = element.clientWidth - px("paddingLeft") - px("paddingRight");
    const h = element.clientHeight - px("paddingTop") - px("paddingBottom");
    if (!(w > 0 && h > 0 && width && height && element.offsetWidth && element.offsetHeight)) return;
    const rx = r.width / element.offsetWidth, ry = r.height / element.offsetHeight;
    const left = r.left + (element.clientLeft + px("paddingLeft")) * rx;
    const top = r.top + (element.clientTop + px("paddingTop")) * ry;
    let sx = w / width, sy = h / height;
    switch (background ? style.backgroundSize : style.objectFit) {
      case "cover": sx = sy = Math.max(sx, sy); break;
      case "contain": sx = sy = Math.min(sx, sy); break;
      case "none": sx = sy = 1; break;
      case "scale-down": sx = sy = Math.min(1, sx, sy); break;
    }
    const position = background ? style.backgroundPosition : style.objectPosition;
    const pos = position.match(/calc\([^)]+\)|\S+/g);
    const offset = (length, space) => {
      const parts = length.replace(/\s/g, "").match(/[+-]?[\d.]+(?:px|%)/g);
      return parts?.reduce((n, v) => n + parseFloat(v) * (v.endsWith("%") ? space / 100 : 1), 0);
    };
    if (pos.length !== 2) return;
    const x0 = left + rx * offset(pos[0], w - width * sx);
    const y0 = top + ry * offset(pos[1], h - height * sy);
    if (!Number.isFinite(x0 + y0)) return;
    return {left, top, right: left + w * rx, bottom: top + h * ry,
            x: u => x0 + u * sx * rx, y: v => y0 + v * sy * ry};
  };
  // Exclude solid HUD surfaces independently of the sampled colors. Transparent
  // panels, rain canvases and unclassified layers still need pixel confirmation.
  const covered = (element, x, y) => {
    for (const node of document.elementsFromPoint(x, y)) {
      if (node === element) return false;
      const css = getComputedStyle(node);
      if (css.opacity === "1" && (css.backgroundColor.startsWith("rgb(") ||
          node instanceof SVGGeometryElement && css.fill.startsWith("rgb(") && css.fillOpacity === "1"))
        return true;
    }
    return false;
  };
  const visibleRect = (element, left, top, width, height, behindLayer) => {
    const x = Math.max(0, left), y = Math.max(0, top);
    const right = Math.min(innerWidth, left + width), bottom = Math.min(innerHeight, top + height);
    if (right - x < 2 || bottom - y < 2) return false;
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (+style.opacity <= 0.05 || style.visibility !== "visible") return false;
    }
    if (coversPoint(element, (x + right) / 2, (y + bottom) / 2)) return true;
    behindLayer?.();
    return false;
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
    if (ctx.globalAlpha <= 0.05 || paints.size >= 16 && !paints.has(ctx.canvas)) return;
    if (!path) {
      // A pre-rendered sprite sheet may be an ordinary detached canvas. Follow
      // one uncut copy only. The screenshot must confirm the original image.
      const source = paints.get(image);
      if (!source || image === ctx.canvas || args.length === 8 || !image.width || !image.height) return;
      const [x,y,w=image.width,h=image.height] = args;
      if (!(w > 0 && h > 0)) return;
      const m = ctx.getTransform();
      const project = p => m.transformPoint({x:x + p.x*w/image.width, y:y + p.y*h/image.height});
      const list = paints.get(ctx.canvas) || new Map();
      for (const [src, draw] of source) {
        if (draw.cached || draw.minX < 0 || draw.minY < 0 || draw.maxX > image.width || draw.maxY > image.height
            || list.size >= 64 && !list.has(src)) continue;
        const a = project(draw.a), b = project(draw.b), c = project(draw.c);
        const dx = b.x+c.x-a.x, dy = b.y+c.y-a.y;
        list.set(src, {a,b,c, image:draw.image, crop:draw.crop, cached:true,
          minX:Math.min(a.x,b.x,c.x,dx), maxX:Math.max(a.x,b.x,c.x,dx),
          minY:Math.min(a.y,b.y,c.y,dy), maxY:Math.max(a.y,b.y,c.y,dy)});
      }
      if (list.size) paints.set(ctx.canvas,list);
      return;
    }
    const [x, y, width = image.naturalWidth, height = image.naturalHeight] = args.length === 8 ? args.slice(4) : args;
    const transform = ctx.getTransform();
    const a = transform.transformPoint({x, y}), b = transform.transformPoint({x: x + width, y});
    const c = transform.transformPoint({x, y: y + height}), d = transform.transformPoint({x: x + width, y: y + height});
    const minX = Math.min(a.x, b.x, c.x, d.x), maxX = Math.max(a.x, b.x, c.x, d.x);
    const minY = Math.min(a.y, b.y, c.y, d.y), maxY = Math.max(a.y, b.y, c.y, d.y);
    const list = paints.get(ctx.canvas) || new Map();
    if (list.size < 64 || list.has(path)) list.set(path, {minX, maxX, minY, maxY,
      image: new WeakRef(image), crop: args.length === 8 ? args.slice(0, 4) : [], a, b, c});
    paints.set(ctx.canvas, list);
    for (const sample of tracked) {
      if (ctx.canvas === sample?.canvas && path === sample.path) sample.observe(list.get(path));
    }
  });
  // A screenshot may land after the next draw. Keep the actual canvas
  // transforms during capture for the same sprite and crop. Never scan the
  // screenshot for likely positions or pause the animation.
  const trackPaint = (canvas, path, box, view) => {
    const poses = [];
    const projection = ({a,b,c}) => new DOMMatrix([view.x(b.x) - view.x(a.x), view.y(b.y) - view.y(a.y),
        view.x(c.x) - view.x(a.x), view.y(c.y) - view.y(a.y), view.x(a.x), view.y(a.y)]);
    const initial = projection(box).inverse();
    return {canvas, path, poses, observe(draw) {
      if (!draw || poses.length >= 8 || draw.image.deref() !== box.image.deref() ||
          draw.crop.length !== box.crop.length || draw.crop.some((v, i) => v !== box.crop[i])) return;
      const {a,b,c,d,e,f} = projection(draw).multiply(initial);
      if ([a,b,c,d,e,f].every(Number.isFinite)) poses.push([a,b,c,d,e,f]);
    }};
  };
  // Reproduce the compositor's color changes, innermost first. Blur and
  // shadows use screen-space distances that don't apply to the source sample.
  const colorFilters = element => {
    const chain = [];
    for (let node = element; node && chain.length < 8; node = node.parentElement) {
      const value = getComputedStyle(node).filter;
      if (value && value !== "none" && !/\b(?:url|blur|drop-shadow)\(/.test(value)) chain.push(value);
    }
    return chain.join(" ");
  };
  // Downsampling a sprite mixes colors along thin outlines. Choose a
  // stable point inside each original cell using only the source RGBA values.
  // Keep the center on ties and never fill a transparent sampling cell.
  const spriteSide = 240, stride = spriteSide * 4;
  const offsets = [0, -1, 1, -spriteSide, spriteSide,
                   -spriteSide - 1, -spriteSide + 1, spriteSide - 1, spriteSide + 1];
  const interiorPixel = (bytes, center) => {
    let best = center, lowest = Infinity;
    for (const offset of offsets) {
      const i = center + offset * 12;
      if (bytes[i + 3] < 250) continue;
      let variation = 0;
      for (let c = i; c < i + 4; c++) {
        variation = Math.max(variation, Math.abs(bytes[c] - bytes[c - 12]), Math.abs(bytes[c] - bytes[c + 12]),
                             Math.abs(bytes[c] - bytes[c - 3 * stride]), Math.abs(bytes[c] - bytes[c + 3 * stride]));
      }
      if (variation < lowest) {
        best = i;
        lowest = variation;
        if (!variation) break;
      }
    }
    return best;
  };
  // A separate canvas for rain or particles can own every hit test. Sample the
  // original sprite, never the game's rendered canvas. Only the saved browser
  // screenshot can confirm that these colors reached the projected positions.
  const sampleSprite = (pending, path, element, image, crop, project, destination = [0, 0, 80, 80]) => {
    if (!path || pending.length >= 6 || !image?.naturalWidth || sourcePath(image.currentSrc) !== path) return;
    try {
      const ctx = new OffscreenCanvas(spriteSide, spriteSide).getContext("2d");
      ctx.scale(3, 3);
      const filter = colorFilters(element);
      if (filter) ctx.filter = filter;
      ctx.drawImage(image, ...crop, ...destination);
      const bytes = ctx.getImageData(0, 0, spriteSide, spriteSide).data, points = [];
      for (let y = 7; y < spriteSide; y += 15) for (let x = 7; x < spriteSide; x += 15) {
        const center = y * stride + x * 4;
        if (bytes[center + 3] < 250) continue;
        const i = interiorPixel(bytes, center);
        const p = project((i / 4 % spriteSide + .5) / spriteSide, (Math.floor(i / stride) + .5) / spriteSide);
        if (p && p.x >= 0 && p.x < innerWidth && p.y >= 0 && p.y < innerHeight)
          points.push([Math.floor(p.x), Math.floor(p.y), bytes[i], bytes[i+1], bytes[i+2]]);
      }
      if (points.length >= 12) pending.push({path, points});
    } catch { /* No readable, same-origin pixels. Leave the asset unconfirmed. */ }
  };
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
  // Sample only the part of a cover image projected into the viewport. On a
  // tall phone, most of a landscape source can lie outside the visible crop.
  const sampleCover = (pending, element, path, image) => {
    const {naturalWidth: w, naturalHeight: h} = image;
    const view = bitmapProjection(element, w, h, element !== image);
    if (!view || pending.length >= 6) return;
    const left = Math.max(0, view.left), top = Math.max(0, view.top);
    const width = Math.min(innerWidth, view.right) - left, height = Math.min(innerHeight, view.bottom) - top;
    if (width < 8 || height < 8) return;
    // Draw the whole source into the cropped destination. A viewBox-only SVG
    // can rasterize at a different size from its reported intrinsic dimensions.
    const sx = 80 / width, sy = 80 / height;
    const destination = [(view.x(0) - left) * sx, (view.y(0) - top) * sy,
                         (view.x(w) - view.x(0)) * sx, (view.y(h) - view.y(0)) * sy];
    withPointerEvents(element, () => sampleSprite(pending, path, element, image, [], (u, v) => {
      const x = left + u * width, y = top + v * height;
      if (!covered(element, x, y)) return {x, y};
    }, destination));
  };
  const backgrounds = new Map();
  const sampleBackgrounds = pending => {
    // Only sample simple, already loaded local CSS artwork. A URL or a load
    // record alone never counts as proof of visible pixels.
    const elements = document.querySelectorAll("body > *, main > *, #game > *");
    for (let i = 0; i < Math.min(elements.length, 64) && pending.length < 6; i++) {
      const element = elements[i], style = getComputedStyle(element);
      if (style.backgroundSize !== "cover" || style.transform !== "none" ||
          style.backgroundOrigin !== "padding-box" || style.backgroundAttachment !== "scroll" ||
          style.padding !== "0px") continue;
      const url = /^url\("([^"]+)"\)$/.exec(style.backgroundImage)?.[1];
      if (!url || !url.startsWith(location.origin + "/")) continue;
      const r = element.getBoundingClientRect();
      if (r.width < 8 || r.height < 8 || !element.checkVisibility({opacityProperty:true, visibilityProperty:true})) continue;
      let image = backgrounds.get(url);
      if (!image) {
        if (backgrounds.size >= 8 || !performance.getEntriesByName(url, "resource")
            .some(entry => entry.initiatorType === "css" && entry.decodedBodySize > 0)) continue;
        image = new Image();
        image.src = url;
        backgrounds.set(url, image);
      }
      if (image.complete && image.naturalWidth) sampleCover(pending, element, sourcePath(url), image);
    }
  };
  const snapshot = (measureCrop = false, followPaints = false) => {
    tracked = [];
    const paths = new Set(), pending = [];
    // A landscape layer can be centred correctly yet leave very little of
    // its width on a phone. Only report geometry, never infer the subject.
    const wide = [];
    const measure = (path, element, left, top, right, bottom) => {
      const viewport = window.visualViewport;
      if (!path || wide.length >= 4 || !viewport || viewport.scale !== 1) return;
      const w = viewport.width, h = viewport.height;
      if (left > -w / 4 || right < w * 1.25 || right - left < w * 2 ||
          Math.min(bottom, h) - Math.max(top, 0) < h / 3 || viewport.offsetLeft || viewport.offsetTop ||
          !element.checkVisibility({opacityProperty:true, visibilityProperty:true})) return;
      wide.push({path, kind:element.localName, rect:[left, top, right, bottom].map(Math.round)});
    };
    for (const image of [...document.images].slice(0, 100)) {
      if (!image.complete || !image.naturalWidth) continue;
      const r = image.getBoundingClientRect();
      const path = sourcePath(image.currentSrc);
      if (measureCrop && r.width >= 2 * window.visualViewport?.width && r.height > 0) {
        const view = bitmapProjection(image, image.naturalWidth, image.naturalHeight);
        if (view) measure(path, image, Math.max(view.left, view.x(0)), Math.max(view.top, view.y(0)),
                          Math.min(view.right, view.x(image.naturalWidth)), Math.min(view.bottom, view.y(image.naturalHeight)));
      }
      if (visibleRect(image, r.x, r.y, r.width, r.height, () => {
        const style = getComputedStyle(image);
        if (style.objectFit === "cover" && style.transform === "none") {
          return sampleCover(pending, image, path, image);
        }
        if (style.objectFit !== "fill" || style.transform === "none" && r.width < 8) return;
        const matrix = new DOMMatrix(style.transform === "none" ? undefined : style.transform);
        if (!matrix.is2D) return;
        sampleSprite(pending, path, image, image, [], (u, v) => {
          const x = (u - .5) * image.clientWidth, y = (v - .5) * image.clientHeight;
          return {x: r.x + r.width / 2 + matrix.a * x + matrix.c * y,
                  y: r.y + r.height / 2 + matrix.b * x + matrix.d * y};
        });
      })) paths.add(path);
    }
    for (const [canvas, draws] of paints) {
      const view = bitmapProjection(canvas, canvas.width, canvas.height);
      if (!view) continue;
      for (const [path, box] of draws) {
        const left = Math.max(view.left, view.x(Math.max(0, box.minX)));
        const top = Math.max(view.top, view.y(Math.max(0, box.minY)));
        const right = Math.min(view.right, view.x(Math.min(canvas.width, box.maxX)));
        const bottom = Math.min(view.bottom, view.y(Math.min(canvas.height, box.maxY)));
        if (measureCrop) measure(path, canvas, left, top, right, bottom);
        const sample = () => withPointerEvents(canvas, () => {
          const {a,b,c} = box;
          const index = pending.length;
          sampleSprite(pending, path, canvas, box.image.deref(), box.crop, (u, v) => {
            const x = view.x(a.x + u * (b.x - a.x) + v * (c.x - a.x));
            const y = view.y(a.y + u * (b.y - a.y) + v * (c.y - a.y));
            if (x >= left && x < right && y >= top && y < bottom && !covered(canvas, x, y))
              return {x, y};
          });
          if (followPaints && !box.cached && pending.length > index)
            tracked[index] = trackPaint(canvas, path, box, view);
        });
        if (visibleRect(canvas, left, top, right - left, bottom - top, sample)) {
          if (box.cached) sample();
          else paths.add(path);
        }
      }
    }
    sampleBackgrounds(pending);
    for (const [path, sample] of mesh) {
      const r = sample.canvas.getBoundingClientRect();
      if (performance.now() - sample.at <= 500 && visibleRect(sample.canvas, r.x, r.y, r.width, r.height))
        paths.add(path);
    }
    const panels = new Set();
    for (const panel of [...document.querySelectorAll('.rjh-panel[data-kit],.rjt-panel[data-kit]')].slice(0, 24)) {
      const r = panel.getBoundingClientRect();
      if (/^[a-z0-9-]{1,64}$/.test(panel.dataset.kit) && r.width >= 32 && r.height >= 32
          && panel.childElementCount && visibleRect(panel, r.x, r.y, r.width, r.height)) panels.add(panel.dataset.kit);
    }
    return {assets: [...paths].filter(Boolean).slice(0, 64), pending, audio: levels(), scene_region: sceneRegion(),
            ...(tracked.length ? {tracking_paints: true} : {}),
      ...(wide.length ? {wide_layers:wide} : {}),
      ...(panels.size ? {visible_components: [...panels]} : {})};
  };
  const value = (spec, baseline) => {
    if (spec.source === "text") {
      if (baseline) return baseline.text;
      const text = document.body?.innerText;
      return spec.at_input ? text?.slice(0, 4000) : text;
    }
    try {
      const state = baseline ? baseline.state : window.__ruojingInspect?.();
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
        if (active.spec?.at_input) {
          const baseline = {text: (document.body?.innerText || "").slice(0, 4000), state: null};
          if (active.spec.source !== "text") {
            try {
              const raw = JSON.stringify(window.__ruojingInspect?.());
              if (raw && raw.length <= 8000) baseline.state = JSON.parse(raw);
            } catch { /* Missing evidence must not be interpreted as a change. */ }
          }
          active.at_input = baseline;
          active.before = JSON.stringify(value(active.spec, baseline));
        }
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
  // A small comparison next to a cluster of actions can disappear with the controls.
  // Record only bounded numeric evidence, never page text or a verdict about canvas art.
  const choiceStrip = () => {
    const buttons = "button,[role=button],[data-rj-touch],input";
    const seen = new Set();
    for (const button of [...document.querySelectorAll(buttons)].slice(0, 24)) {
      const b = button.getBoundingClientRect();
      if (b.y < innerHeight * .55 || !visibleRect(button, b.x, b.y, b.width, b.height)) continue;
      let group = button.parentElement;
      for (let i = 0; i < 4 && group && group !== document.body; ++i, group = group.parentElement) {
        if (seen.has(group)) continue;
        seen.add(group);
        const rect = group.getBoundingClientRect();
        if (rect.top < innerHeight * .52 || rect.height > innerHeight * .48) break;
        const actions = [...group.querySelectorAll(buttons)].slice(0, 12).filter(el => {
          const r = el.getBoundingClientRect();
          return visibleRect(el, r.x, r.y, r.width, r.height);
        });
        if (actions.length < 2) continue;
        for (const el of [...group.children].slice(0, 16)) {
          if (el.matches(buttons) || el.querySelector(buttons) || !(el instanceof HTMLElement)) continue;
          const r = el.getBoundingClientRect();
          if (r.width < 12 || r.height < 8 || !visibleRect(el, r.x, r.y, r.width, r.height)) continue;
          const text = el.innerText.trim();
          const pair = text.length <= 80 && text.match(/\d+(?:\.\d+)?/g);
          if (!pair || pair.length !== 2 || pair.some(n => n.length > 7) || /\d\s*[:/：]\s*\d/.test(text)) continue;
          return {values: pair.map(Number), top_percent: Math.round(100 * r.top / innerHeight),
            controls: actions.length};
        }
      }
    }
    return null;
  };
  // Two small, separately positioned sibling labels. Keep only coordinates and
  // numbers. These are label centres, never a claim about the artwork beneath.
  const sceneLabels = () => {
    const candidates = [], buttons = "button,input,[role=button],[data-rj-touch],[data-rj-hud]";
    const nodes = document.getElementsByTagName("*");
    for (let i=0; i<Math.min(nodes.length,192) && candidates.length<12; i++) {
      const el = nodes[i];
      if (!(el instanceof HTMLElement) || !el.className || el.childElementCount>4 ||
          el.closest(buttons) || el.querySelector(buttons)) continue;
      const text = el.textContent.trim();
      if (!text || text.length>40) continue;
      const numbers = text.match(/\d+(?:\.\d+)?/g);
      if (numbers?.length!==1 || numbers[0].length>7) continue;
      const r = el.getBoundingClientRect();
      const x=(r.x+r.width/2)/innerWidth, y=(r.y+r.height/2)/innerHeight;
      if (x<0 || x>1 || y<.12 || y>.82 || r.width<14 || r.width>innerWidth*.45 ||
          r.height<8 || r.height>innerHeight*.18 || !visibleRect(el,r.x,r.y,r.width,r.height)) continue;
      candidates.push({el, value:Number(numbers[0]), at:[Math.round(x*100), Math.round(y*100)]});
    }
    for (const a of candidates) {
      const group = candidates.filter(b=>a.el.parentElement===b.el.parentElement && a.el.className===b.el.className);
      if (group.length!==2) continue;
      const b = group[1];
      if (Math.hypot(a.at[0]-b.at[0],a.at[1]-b.at[1])<14) continue;
      return {values:group.map(v=>v.value), centres:group.map(v=>v.at)};
    }
    return null;
  };
  // Advisory only. No rule names, authored strings or game side effects in
  // the report. This counter never supplies an assertion or a quality gate.
  // Games can dispose a bootstrap and start another one in the same page.
  // Keep evidence attached to the actual hooks without keeping them alive.
  const decisions = new WeakMap(), editorKits = new WeakSet();
  const gameHook = key => {
    const value = Object.getOwnPropertyDescriptor(window, key)?.value;
    return typeof value === "function" ? value : undefined;
  };
  Object.defineProperty(window, "__rjProductionProbe", {value: Object.freeze({
    coPlayReady() {
      const snapshot = gameHook("__ruojingInspect");
      if (snapshot) editorKits.add(snapshot);
    },
    decision(id, passed) {
      if (typeof id !== "string" || !/^[a-z][a-z0-9_]{0,39}$/.test(id)) return;
      const registry = gameHook("__ruojingPredicates");
      if (!registry) return;
      let book = decisions.get(registry);
      if (passed === undefined) {
        if (!book) decisions.set(registry, book = new Map());
        if (!book.has(id) && book.size < 16) book.set(id, {evaluated: false, unmet: false});
        return;
      }
      const entry = book?.get(id);
      if (!entry || typeof passed !== "boolean") return;
      entry.evaluated = true;
      if (!passed) entry.unmet = true;
    },
    coPlay() {
      const inspect = gameHook("__ruojingInspect"), registry = gameHook("__ruojingPredicates");
      const records = Array.from(decisions.get(registry)?.values() ?? []);
      return {
        inspect: !!inspect, tuning: !!gameHook("__ruojingSetTuning"),
        pause: gameHook("__ruojingPauseForEdit") ? "custom" : editorKits.has(inspect) ? "editor" : "missing",
        predicates: !!registry, declared: records.length,
        evaluated: records.filter(item => item.evaluated).length, unmet: records.filter(item => item.unmet).length
      };
    },
    levels,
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
    result(readChoices = false, readScene = false) {
      cancelAnimationFrame(frame);
      const result = active && {response_ms: active.response_ms, target: active.target, audio_peak: active.audio_peak};
      if (active?.at_input) result.at_input = active.at_input;
      if (active?.touchClick) result.touch_click = active.touchClick;
      if (readChoices && active?.started != null) {
        const strip = choiceStrip();
        if (strip) result.choice_strip = strip;
        if (readScene && !strip) {
          const labels = sceneLabels();
          if (labels) result.scene_labels = {...labels, elapsed_ms:Math.round(performance.now()-active.started)};
        }
      }
      active = null;
      return result;
    },
    paintTransforms() {
      const result = tracked.map(item => item?.poses);
      tracked = [];
      return result;
    },
    snapshot
  })});
})();
