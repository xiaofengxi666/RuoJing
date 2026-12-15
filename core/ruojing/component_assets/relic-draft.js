export function mountRelicDraft(root, options = {}) {
  const { opts, replace, controller, alive, panel } = createPanel(root, "draft", options);
  let round = opts.round, selected = "", confirmed = opts.chosenId, compact = !!opts.compact;
  let rejected = false;
  function render(patch = {}) {
    if (opts.round !== round) {
      round = opts.round;
      selected = "";
      confirmed = patch.chosenId || "";
      rejected = false;
    } else if ("chosenId" in patch) {
      confirmed = patch.chosenId || "";
      selected = "";
      rejected = false;
    }
    if ("compact" in patch) compact = !!patch.compact;
    const choices = records(opts.choices);
    const chosen = choices.find(item => item.id === confirmed);
    if (!choices.some(item => item.id === selected && !item.disabled)) selected = "";
    const cards = node("div", "rjh-relics");
    const head = heading("星海航行", "spark", "第 " + round + " 轮");
    const toggle = button("compact", "简略描述", () => { compact = !compact; render(); }, "rjh-brief");
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-checked", compact);
    toggle.append(node("i"));
    head.append(toggle);
    const title = node("h2", "rjh-draft-title", opts.title);
    for (const item of choices) {
      const active = (confirmed || selected) === item.id;
      const pick = button("item-" + item.id, "", () => {
        selected = item.id;
        rejected = false;
        render();
      }, "rjh-relic");
      pick.disabled = !!confirmed || !!item.disabled;
      pick.setAttribute("aria-pressed", active);
      pick.dataset.rank = limit(item.rank || 3, 1, 5);
      const emblem = node("span", "rjh-emblem");
      emblem.append(node("small", "", item.disabled ? "不可选" : item.rarity || "遗物"), artwork(item.icon, item.image),
        node("strong", "", item.name || item.id), diamonds(item.rank || 3));
      const desc = node("span", "rjh-relic-desc");
      desc.append(gild(compact ? item.desc || item.detail : item.detail || item.desc));
      pick.append(emblem, desc, node("span", "rjh-relic-path", item.path || item.rarity || "祝福"));
      if (active) pick.append(node("span", "rjh-chosen", confirmed ? "✓" : "✦"));
      cards.append(pick);
    }
    if (!choices.length) {
      replace(head, title, node("p", "rjh-empty", "尚未配置遗物"));
      return;
    }
    const current = choices.find(item => item.id === selected);
    const foot = node("footer", "rjh-draft-foot");
    const confirm = button("confirm", confirmed ? "已选择" : "确认选择", () => {
      if (confirmed || !current || current.disabled || !alive() || !confirm.isConnected) return;
      confirmed = current.id;
      const result = opts.onChoose?.(confirmed, round);
      if (!alive() || !confirm.isConnected) return;
      rejected = result === false;
      if (rejected) confirmed = "";
      render();
      const active = panel.querySelector(".rjh-relic[aria-pressed=true]");
      if (active && !rejected) celebrate(active);
    }, "rjh-primary");
    confirm.disabled = !!confirmed || !current;
    const helper = rejected ? "本次选择未生效，请重试" : confirmed ? "已获得 · " + (chosen?.name || confirmed) :
      current ? "已选 · " + (current.name || current.id) : "选择一张卡牌";
    foot.append(crew(opts.party), notice(helper), confirm);
    replace(head, title, cards, foot);
  }
  return controller(render, null, { choice: () => confirmed });
}
