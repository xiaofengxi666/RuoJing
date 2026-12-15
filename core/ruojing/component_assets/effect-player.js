// 无项目资源时播放本地生成的示例图集，示例与导入图集使用相同的裁帧逻辑。
function sampleAtlas() {
  const image = node("canvas");
  image.width = 960;
  image.height = 800;
  const ctx = image.getContext("2d");
  for (let i = 0; i < 30; i++) {
    const phase = i / 30 * Math.PI * 2;
    ctx.save();
    ctx.translate(i % 6 * 160 + 80, Math.floor(i / 6) * 160 + 80);
    const light = ctx.createRadialGradient(0, 0, 1, 0, 0, 79);
    light.addColorStop(0, "#bfffff");
    light.addColorStop(.2, "#32dee298");
    light.addColorStop(1, "#1374ff00");
    ctx.fillStyle = light;
    ctx.fillRect(-80, -80, 160, 160);
    for (let j = 0; j < 3; j++) {
      ctx.save();
      ctx.rotate(Math.PI / 3 * j + .17 * Math.sin(phase));
      ctx.strokeStyle = ["#86edce99", "#ffdf9199", "#87c7ff99"][j];
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.ellipse(0, 0, 66, 28, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#fff7d6";
      ctx.beginPath();
      ctx.arc(66 * Math.cos(phase + j * 2), 28 * Math.sin(phase + j * 2), 3.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
    ctx.fillStyle = "#eeffff";
    ctx.rotate(phase / 4);
    ctx.beginPath();
    for (let k = 0; k < 8; k++) {
      const radius = k % 2 ? 8 : 32 + 4 * Math.sin(phase);
      ctx.lineTo(radius * Math.cos(k * Math.PI / 4), radius * Math.sin(k * Math.PI / 4));
    }
    ctx.fill();
    ctx.restore();
  }
  return { image, sheet: { frame_width: 160, frame_height: 160, origin: [80, 80], frames: 30, columns: 6,
    fps: 20, loop: true, style: "smooth", name: "示例 · 星环" } };
}

function validSheet(image, sheet) {
  if (!sheet) return false;
  const { frame_width: w, frame_height: h, origin, columns, frames, fps } = sheet;
  return [w, h, columns, frames, fps].every(n => Number.isInteger(n) && n > 0)
    && Array.isArray(origin) && origin.length === 2 && origin.every((n, i) => Number.isFinite(n) && n >= 0 && n <= (i ? h : w))
    && typeof sheet.loop === "boolean" && columns <= frames && fps <= 240
    && image.width === w * columns && image.height === h * Math.ceil(frames / columns);
}

export function mountEffectPlayer(root, options = {}) {
  const { panel, opts, controller, replace, alive } = createPanel(root, "player", options);
  const prefersQuiet = window.matchMedia("(prefers-reduced-motion: reduce)");
  const stage = node("div", "rjh-stage"), canvas = node("canvas"), ctx = canvas.getContext("2d");
  const status = node("p", "rjh-status"), bar = node("div", "rjh-row");
  const toggle = button("play", "播放", () => running ? pause() : play(), "rjh-primary");
  const restart = button("replay", "重播", () => replay());
  const scrub = node("input");
  scrub.type = "range";
  scrub.setAttribute("aria-label", "动画帧");
  scrub.addEventListener("input", () => seek(Number(scrub.value)));
  const output = node("output");
  bar.append(toggle, restart, scrub, output);
  stage.append(canvas, status);
  replace(stage, bar);
  let image, sheet, pending, source, running = false, idle = true, frame = 0, task = 0, epoch = 0;

  function draw() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!image || !sheet || frame >= sheet.frames || (idle && !opts.controls)) return;
    const { frame_width: w, frame_height: h, columns, origin: [ox, oy] } = sheet;
    const { width, height } = canvas;
    const x = width * limit(opts.anchorX, 0, 100) / 100, y = height * limit(opts.anchorY, 0, 100) / 100;
    const ratio = canvas.width / Math.max(1, stage.clientWidth);
    const fit = opts.controls ? Math.min(width / (2 * Math.max(ox, w - ox)), height / (2 * Math.max(oy, h - oy))) : ratio;
    const scale = fit * limit(opts.scale, .1, 8);
    ctx.imageSmoothingEnabled = sheet.style === "smooth";
    ctx.drawImage(image, frame % columns * w, Math.floor(frame / columns) * h, w, h,
      Math.round(x - ox * scale), Math.round(y - oy * scale), Math.round(w * scale), Math.round(h * scale));
  }

  function resize() {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.max(1, Math.round(stage.clientWidth * ratio));
    canvas.height = Math.max(1, Math.round(stage.clientHeight * ratio));
    draw();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(stage);

  function sync() {
    toggle.disabled = restart.disabled = scrub.disabled = !sheet;
    toggle.textContent = running ? "暂停" : "播放";
    if (!sheet) { output.textContent = ""; return; }
    const current = Math.min(sheet.frames - 1, frame);
    scrub.max = String(sheet.frames - 1);
    scrub.value = String(current);
    output.textContent = (current + 1) + " / " + sheet.frames;
  }
  function tick(time) {
    if (!alive() || !sheet || !running) return;
    const next = Math.max(0, Math.floor((time - epoch) * sheet.fps / 1000));
    if ((!sheet.loop || opts.once) && next >= sheet.frames) {
      frame = sheet.frames;
      pause();
      draw();
      opts.onFinish?.();
      return;
    }
    const index = next % sheet.frames;
    if (frame !== index) { frame = index; draw(); sync(); }
    task = requestAnimationFrame(tick);
  }
  function pause() {
    cancelAnimationFrame(task);
    if (pending) pending.start = false;
    running = false;
    sync();
  }
  function play() {
    if (!alive()) return;
    if (pending) { pending.start = true; return; }
    if (!sheet || running) return;
    if (frame >= sheet.frames || idle) frame = 0;
    idle = false;
    running = true;
    epoch = performance.now() - frame * 1000 / sheet.fps;
    draw(); sync();
    task = requestAnimationFrame(tick);
  }
  function replay() {
    pause();
    frame = 0;
    play();
  }
  function seek(index) {
    if (!alive() || !sheet) return;
    pause();
    idle = false;
    frame = Math.floor(limit(index, 0, sheet.frames - 1));
    draw(); sync();
  }
  function loaded(atlas, meta, start) {
    if (!alive()) return;
    if (!validSheet(atlas, meta)) {
      status.textContent = "图集尺寸或帧信息不匹配";
      sync();
      return;
    }
    image = atlas;
    sheet = meta;
    idle = true;
    status.textContent = meta.name || "特效";
    frame = start ? 0 : Math.floor(limit(meta.preview_frame ?? 0, 0, sheet.frames - 1));
    resize(); sync();
    if (start) play();
  }
  function render(patch) {
    panel.classList.toggle("rjh-bare", !opts.controls);
    const key = JSON.stringify([opts.image, opts.sheet]);
    if (source === key) {
      if ("autoplay" in patch) opts.autoplay && !prefersQuiet.matches ? play() : pause();
      resize();
      return;
    }
    source = key;
    image = sheet = pending = null;
    pause(); draw();
    const start = opts.autoplay && !prefersQuiet.matches;
    if (!opts.image) {
      const sample = sampleAtlas();
      loaded(sample.image, sample.sheet, start);
      return;
    }
    status.textContent = "正在读取图集…";
    const atlas = new Image();
    const request = { start };
    pending = request;
    atlas.onload = () => {
      if (pending !== request) return;
      pending = null;
      loaded(atlas, opts.sheet, request.start);
    };
    atlas.onerror = () => {
      if (pending !== request) return;
      pending = null;
      status.textContent = "无法读取特效精灵图";
    };
    atlas.src = opts.image;
  }
  function motionChanged(event) {
    if (!event.matches) return;
    pause();
    // Leave the preview frame visible, but clear a passive overlay above the game.
    if (!opts.controls) { idle = true; draw(); }
  }
  prefersQuiet.addEventListener("change", motionChanged);
  return controller(render, () => {
    prefersQuiet.removeEventListener("change", motionChanged);
    observer.disconnect();
    pending = null;
    pause();
    image = sheet = null;
  }, { play, pause, replay, seek });
}
