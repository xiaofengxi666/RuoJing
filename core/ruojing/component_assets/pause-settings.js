export function mountPauseSettings(root, options = {}) {
  const { opts, panel, controller, replace } = createPanel(root, "pause", options);
  function show(...children) {
    const menu = node("div", "rjh-pause-menu");
    menu.append(...children);
    replace(menu);
  }
  let confirming = false;
  const settings = () => ({
    music: Math.round(limit(opts.music, 0, 100)), sound: Math.round(limit(opts.sound, 0, 100)),
    reducedMotion: !!opts.reducedMotion,
  });
  function changed() {
    panel.classList.toggle("quiet", !!opts.reducedMotion);
    opts.onChange?.(settings());
  }
  function volume(key, label) {
    const row = node("label", "rjh-volume");
    const input = node("input");
    input.type = "range";
    input.min = "0"; input.max = "100"; input.step = "1";
    input.setAttribute("aria-label", label);
    input.value = String(settings()[key]);
    input.dataset.key = key;
    const value = node("output", "", input.value + "%");
    input.addEventListener("input", () => {
      opts[key] = Number(input.value);
      value.textContent = input.value + "%";
      changed();
    });
    row.append(icon(key), node("span", "", label), input, value);
    return row;
  }
  function render() {
    panel.classList.toggle("quiet", !!opts.reducedMotion);
    const head = heading(opts.title, "moon");
    if (confirming && opts.allowRestart) {
      const question = node("div", "rjh-question");
      const cancel = button("cancel", "返回", () => {
        confirming = false;
        render();
        panel.querySelector('[data-key="restart"]')?.focus();
      });
      const confirm = button("confirm", "确认重开", () => {
        confirming = false;
        render();
        opts.onRestart?.();
      }, "rjh-primary");
      question.append(node("h3", "", "重新开始本局？"), node("p", "rjh-muted", "本局未保存的进度将丢失。"), cancel, confirm);
      show(head, question);
      cancel.focus();
      return;
    }
    confirming = false;
    const toggle = button("motion", "", () => {
      opts.reducedMotion = !opts.reducedMotion;
      toggle.setAttribute("aria-checked", String(opts.reducedMotion));
      changed();
    }, "rjh-motion");
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-checked", String(!!opts.reducedMotion));
    toggle.append(icon("spark"), node("span", "", "减少动态效果"), node("i"));
    const actions = node("div", "rjh-row");
    const reset = button("reset", "恢复默认", () => {
      for (const key of ["music", "sound", "reducedMotion"]) opts[key] = defaults[key];
      render();
      changed();
    });
    actions.append(reset);
    if (opts.allowRestart) actions.append(button("restart", "重新开始", () => { confirming = true; render(); }));
    const resume = button("resume", "继续游戏", () => opts.onResume?.(), "rjh-primary");
    show(head, volume("music", "背景音乐"), volume("sound", "游戏音效"), toggle, actions, resume);
  }
  return controller(render, null, { settings });
}
