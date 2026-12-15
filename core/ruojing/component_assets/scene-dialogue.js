export function mountSceneDialogue(root, options = {}) {
  const { opts, controller, replace, alive, illustration } = createPanel(root, "dialogue", options);
  let id = opts.startId, ended = false, frame, finish;
  const prefersQuiet = window.matchMedia("(prefers-reduced-motion: reduce)");

  function show(next) {
    if (!alive() || !records(opts.lines).some(line => line.id === next)) return false;
    id = next;
    ended = false;
    render();
    opts.onLine?.(id);
    return true;
  }

  function render(patch = {}) {
    cancelAnimationFrame(frame);
    finish = null;
    if ("startId" in patch) { id = opts.startId; ended = false; }
    const lines = records(opts.lines);
    const line = lines.find(entry => entry.id === id) || lines[0];
    if (!line) {
      replace(node("p", "rjh-empty", "尚未配置对白"));
      return;
    }
    id = line.id;
    const backdrop = node("div", "rjh-bay");
    if (opts.background) {
      const scene = node("img", "rjh-landscape");
      scene.alt = "";
      scene.addEventListener("error", () => scene.remove(), { once:true });
      scene.src = opts.background;
      backdrop.append(scene);
    }
    const figure = illustration(line.figure, line.portrait || opts.portrait);
    if (line.figure === "whale") figure.classList.add("is-whale");
    backdrop.append(figure);
    const copy = node("div", "rjh-copy");
    const text = node("p", "rjh-speech"), actions = node("div", "rjh-row");
    const scene = node("div", "rjh-story");
    const words = Array.from(String(line.text ?? ""));
    const choose = records(line.choices);
    const speed = limit(opts.speed, 0, 250);
    const skip = button("skip", "显示全文", () => finish?.());
    const advance = () => {
      if (!alive() || ended || !actions.isConnected) return;
      if (line.next) {
        if (!show(line.next)) actions.replaceChildren(node("span", "rjh-muted", "未找到下一段对白"));
        return;
      }
      ended = true;
      actions.replaceChildren(node("span", "rjh-muted", "对话结束"));
      opts.onEnd?.(line.id);
    };

    function reveal() {
      cancelAnimationFrame(frame);
      finish = null;
      const focused = document.activeElement === skip;
      text.textContent = words.join("");
      actions.replaceChildren();
      if (ended) actions.append(node("span", "rjh-muted", "对话结束"));
      else if (choose.length) {
        for (const choice of choose) {
          const pick = button("choice-" + choice.id, choice.label || choice.id, () => {
            if (!pick.isConnected || !alive()) return;
            opts.onChoice?.(choice.id, line.id);
            if (!pick.isConnected) return;
            if (choice.next) show(choice.next);
            else advance();
          });
          pick.disabled = !!choice.disabled || (!!choice.next && !lines.some(entry => entry.id === choice.next));
          actions.append(pick);
        }
      } else actions.append(button("advance", line.next ? "继续" : "结束对话", advance, "rjh-primary"));
      if (focused) actions.querySelector("button:enabled")?.focus();
    }

    actions.append(skip);
    text.addEventListener("click", () => finish?.());
    copy.append(node("strong", "rjh-speaker", line.speaker || "旁白"), text, actions);
    scene.append(backdrop, copy);
    replace(scene);
    if (ended || !speed || prefersQuiet.matches || !words.length) { reveal(); return; }
    finish = reveal;
    // Cross-origin previews may throttle repeated timers to one callback per second.
    // Derive the number of revealed characters from elapsed time on each paint.
    const start = performance.now();
    let shown = 0;
    function type(now) {
      const index = 1 + Math.floor(Math.max(0, now - start) / speed);
      if (index >= words.length) { reveal(); return; }
      if (shown !== index) {
        shown = index;
        text.textContent = words.slice(0, index).join("");
      }
      frame = requestAnimationFrame(type);
    }
    type(start);
  }

  function motionChanged(event) {
    if (event.matches) finish?.();
  }
  prefersQuiet.addEventListener("change", motionChanged);
  return controller(render, () => {
    prefersQuiet.removeEventListener("change", motionChanged);
    cancelAnimationFrame(frame);
    finish = null;
  }, { show, finishTyping: () => finish?.() });
}
