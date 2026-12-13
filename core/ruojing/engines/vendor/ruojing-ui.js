const directions = {
  left: {label: "←", x: -1, y: 0}, right: {label: "→", x: 1, y: 0},
  up: {label: "↑", x: 0, y: -1}, down: {label: "↓", x: 0, y: 1},
};

function element(tag, cls, label = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = label;
  return node;
}

export function createGameUI({root = document.body, title = "", subtitle = "", theme = {}, hud = [], controls = null,
    actions = [], hint = "", onStart, onRestart, onPause, onMuteToggle, onControlChange} = {}) {
  const shell = element("div", "rj-game-ui");
  if (navigator.maxTouchPoints) shell.dataset.touch = "";
  for (const key of ["bg", "surface", "primary", "danger", "text", "accent"]) {
    if (theme[key]) shell.style.setProperty("--rj-" + key, theme[key]);
  }
  const listeners = new AbortController();
  const listen = (target, type, fn) => target.addEventListener(type, fn, {signal: listeners.signal});
  const bar = element("div", "rj-bar"), meters = element("div", "rj-meters");
  const options = element("div", "rj-options"), hudValues = new Map(), held = new Map();
  const panel = element("section", "rj-panel"), heading = element("h2", "rj-heading");
  const description = element("p", "rj-description"), stats = element("dl", "rj-stats");
  const progress = element("progress", "rj-progress");
  progress.max = 1;
  const pad = element("div", "rj-pad"), left = element("div", "rj-directions"), right = element("div", "rj-actions");
  const guide = element("p", "rj-hint", hint);
  guide.dataset.rjAux = "";
  let phase, muted = false, result = {}, hinted = false;

  function button(id, label, action, cls = "rj-button") {
    const node = element("button", cls, label);
    node.type = "button"; node.id = id;
    if (action) listen(node, "click", action);
    return node;
  }
  const mute = button("mute", "静音", () => {
    const next = !muted;
    const actual = onMuteToggle?.(next);
    setMuted(typeof actual === "boolean" ? actual : next);
  });
  mute.dataset.rjMute = "";
  mute.hidden = !onMuteToggle;
  function setMuted(value) {
    muted = Boolean(value);
    mute.setAttribute("aria-pressed", String(muted));
    mute.textContent = muted ? "恢复声音" : "静音";
  }
  const pause = button("pause", "暂停", () => { setPhase("paused"); onPause?.(true); });
  const primary = button("start", "开始", () => {
    const previous = phase;
    setPhase("playing");
    if (previous === "paused") onPause?.(false);
    else if (previous === "won" || previous === "lost") onRestart?.();
    else onStart?.();
  });
  for (const {id, label, value} of hud) {
    const item = element("span", "rj-meter");
    item.dataset.rjHud = "";
    const number = element("strong", "rj-value", String(value ?? ""));
    const caption = element("span", "rj-label", label);
    caption.dataset.rjAux = "";
    item.append(caption, number);
    hudValues.set(id, number);
    meters.append(item);
  }
  options.append(pause, mute); bar.append(meters, options);
  panel.append(heading, description, stats, progress, primary);
  pad.append(left, right); shell.append(bar, guide, pad, panel); root.append(shell);
  pad.addEventListener("touchstart", event => {
    if (event.cancelable) event.preventDefault();
  }, {passive: false, signal: listeners.signal});

  function getInput() {
    let x = 0, y = 0;
    const buttons = Object.create(null);
    for (const entry of held.values()) {
      x += entry.x; y += entry.y;
      buttons[entry.id] = true;
    }
    const length = Math.max(1, Math.hypot(x, y));
    return {x: x / length, y: y / length, buttons};
  }
  function dismissHint() {
    hinted = true;
    guide.classList.add("rj-hint-dismissed");
  }
  function change(token, entry) {
    const prior = held.get(token);
    if (prior && entry && prior.id === entry.id && prior.x === entry.x && prior.y === entry.y) return;
    if (entry) { held.set(token, entry); dismissHint(); }
    else if (!held.delete(token)) return;
    const input = getInput(), id = (entry ?? prior).id;
    controlNodes.get(id)?.node.toggleAttribute("data-rj-held", Boolean(input.buttons[id]));
    onControlChange?.(input, id);
  }
  function releaseAll() {
    for (const token of [...held.keys()]) change(token, null);
  }
  const keys = new Map(), controlNodes = new Map();
  function addControl(container, def) {
    const node = button(def.id, def.label, null, "rj-button rj-control");
    node.dataset.rjTouch = "";
    node.setAttribute("aria-label", def.name ?? def.label);
    const direction = directions[def.id];
    const entry = {id: def.action ?? def.id, x: direction?.x ?? 0, y: direction?.y ?? 0};
    controlNodes.set(entry.id, {node, label: def.label});
    if (def.key) keys.set(def.key, entry);
    listen(node, "pointerdown", event => {
      if (phase !== "playing" || event.button !== 0) return;
      event.preventDefault();
      node.setPointerCapture(event.pointerId);
      change(event.pointerId, entry);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      listen(node, type, event => change(event.pointerId, null));
    }
    listen(node, "click", event => {
      if (phase === "playing" && !node.disabled && event.detail === 0) {
        change(node, entry); change(node, null);
      }
    });
    container.append(node);
  }
  if (controls === "joystick") {
    const stick = element("div", "rj-stick");
    stick.dataset.rjTouch = ""; stick.id = "joystick";
    const thumb = element("span", "rj-thumb");
    let owner = null;
    function move(event) {
      if (event.pointerId !== owner || phase !== "playing") return;
      const rect = stick.getBoundingClientRect();
      const dx = (event.clientX - rect.left) * 2 / rect.width - 1;
      const dy = (event.clientY - rect.top) * 2 / rect.height - 1;
      const length = Math.max(1, Math.hypot(dx, dy));
      thumb.style.transform = "translate(" + dx / length * 75 + "%," + dy / length * 75 + "%)";
      change(owner, {id: "joystick", x: dx / length, y: dy / length});
    }
    listen(stick, "pointerdown", event => {
      if (owner !== null || phase !== "playing") return;
      event.preventDefault();
      owner = event.pointerId; stick.setPointerCapture(owner); move(event);
    });
    listen(stick, "pointermove", move);
    function resetStick() {
      if (owner !== null) change(owner, null);
      owner = null; thumb.style.transform = "";
    }
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      listen(stick, type, event => { if (owner === event.pointerId) resetStick(); });
    }
    listen(shell, "rj-release", resetStick);
    stick.append(thumb); left.append(stick);
  } else {
    const defs = Array.isArray(controls) ? controls :
      (controls === "dpad" ? ["left", "up", "down", "right"] : controls === "lr" ? ["left", "right"] : [])
        .map(id => ({id, label: directions[id].label, key: "Arrow" + id[0].toUpperCase() + id.slice(1)}));
    for (const def of defs) addControl(left, def);
  }
  for (const action of actions) addControl(right, action);
  listen(window, "keydown", event => {
    if (phase !== "playing" || event.altKey || event.ctrlKey || event.metaKey || event.target?.isContentEditable ||
        event.target?.closest?.("input, textarea, select")) return;
    if (event.code === "Space" && event.target?.closest?.("button")) return;
    const entry = keys.get(event.code);
    if (entry && !controlNodes.get(entry.id).node.disabled) {
      event.preventDefault();
      if (!event.repeat) change(event.code, entry);
    }
  });
  listen(window, "keyup", event => change(event.code, null));
  function clearInputs() { shell.dispatchEvent(new Event("rj-release")); releaseAll(); }
  listen(window, "blur", clearInputs);
  listen(document, "visibilitychange", () => { if (document.hidden) clearInputs(); });

  function setPhase(next) {
    if (!["menu", "loading", "playing", "paused", "won", "lost"].includes(next)) throw Error("Unknown phase " + next);
    if (phase === next && next !== "won" && next !== "lost") return;
    clearInputs();
    phase = next; shell.dataset.phase = next;
    const playing = phase === "playing";
    panel.hidden = playing; pad.hidden = !playing; meters.hidden = !playing;
    pause.hidden = !playing || !onPause; guide.hidden = !playing || hinted || !hint;
    const ended = phase === "won" || phase === "lost";
    heading.textContent = ended ? result.title || (phase === "won" ? "通关" : "本局结束") :
      phase === "paused" ? "已暂停" : title;
    description.textContent = ended ? result.summary ?? "" : phase === "menu" ? subtitle : "";
    description.hidden = !description.textContent;
    stats.hidden = !ended || !stats.children.length;
    progress.hidden = phase !== "loading"; primary.hidden = phase === "loading";
    primary.id = ended ? "restart" : phase === "paused" ? "resume" : "start";
    primary.textContent = ended ? "再玩一次" : phase === "paused" ? "继续" : "开始";
    if (!playing && !primary.hidden) primary.focus({preventScroll: true});
    if (playing) shell.focus({preventScroll: true});
  }
  shell.tabIndex = -1;
  setMuted(false); setPhase("menu");
  return {
    setPhase, setMuted, dismissHint, getInput,
    setProgress(value) { progress.value = Math.max(0, Math.min(1, value)); },
    setCooldown(id, seconds) {
      const control = controlNodes.get(id);
      if (!control) return;
      control.node.disabled = seconds > 0;
      control.node.textContent = seconds > 0 ? control.label + " " + Math.ceil(seconds) : control.label;
      if (seconds > 0) for (const [token, entry] of held) {
        if (entry.id === id) change(token, null);
      }
    },
    setHud(patch) {
      for (const [id, value] of Object.entries(patch)) {
        const node = hudValues.get(id);
        if (!node || node.textContent === String(value)) continue;
        node.textContent = String(value);
        if (!matchMedia("(prefers-reduced-motion: reduce)").matches)
          node.animate?.([{transform: "translateY(-2px)"}, {transform: "translateY(0)"}], {duration: 150});
      }
    },
    showResult(data) {
      result = data;
      stats.replaceChildren();
      for (const {label, value} of data.stats ?? []) {
        stats.append(element("dt", "", label), element("dd", "", String(value)));
      }
      setPhase(data.won ? "won" : "lost");
    },
    destroy() { clearInputs(); listeners.abort(); shell.remove(); },
  };
}
