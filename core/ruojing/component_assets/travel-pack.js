export function mountTravelPack(root, options = {}) {
  const { opts, replace, controller, alive } = createPanel(root, "pack", options);
  let group = "", selected = "", shownId = "";
  function render() {
    const items = records(opts.items);
    const groups = [...new Set(items.map(item => item.group).filter(Boolean))];
    if (!groups.includes(group)) group = "";
    const shown = items.filter(item => !group || group === item.group);
    const current = shown.find(item => item.id === selected) || shown[0];
    selected = current?.id || "";
    const head = heading(opts.title, "gem", items.length + " 种物品");
    const tabs = node("div", "rjh-tabs"), grid = node("div", "rjh-grid");
    for (const key of ["", ...groups]) {
      const btn = button("group-" + key, key || "全部", () => { group = key; render(); });
      btn.setAttribute("aria-pressed", group === key);
      tabs.append(btn);
    }
    for (const item of shown) {
      const btn = button("show-" + item.id, "", () => {
        selected = item.id;
        render();
        opts.onSelect?.(selected);
      }, "rjh-item");
      btn.dataset.rank = limit(item.rank || 3, 1, 5);
      btn.title = item.name || item.id;
      btn.append(artwork(item.icon, item.image), node("small", "", Math.floor(limit(item.count, 0, 1e9))));
      btn.setAttribute("aria-label", (item.name || item.id) + " × " + btn.textContent);
      btn.setAttribute("aria-pressed", selected === item.id);
      grid.append(btn);
    }
    if (!current) { replace(head, tabs, node("p", "rjh-empty", "背包里还没有物品")); return; }
    const info = node("aside", "rjh-detail");
    if (shownId !== selected) info.classList.add("rjh-enter");
    shownId = selected;
    const label = node("div");
    const desc = node("p");
    desc.append(gild(current.desc));
    label.append(node("small", "", current.group), node("strong", "", current.name || selected),
      diamonds(current.rank || 3), desc);
    const available = current.usable === true && current.count >= 1;
    const status = node("div", "rjh-status");
    status.setAttribute("role", "status");
    const use = button("use", !current.usable ? "不可使用" : available ? "使用一个" : "数量不足", () => {
      if (!alive() || !available || !use.isConnected) return;
      const ok = opts.onUse?.(current.id);
      status.textContent = ok === false ? "当前无法使用" : "请求使用 · " + (current.name || current.id);
    }, available ? "rjh-primary" : "");
    use.disabled = !available;
    info.dataset.rank = limit(current.rank || 3, 1, 5);
    info.append(artwork(current.icon, current.image), label, use, status);
    const main = node("div", "rjh-inventory");
    main.append(grid, info);
    replace(head, tabs, main);
  }
  return controller(render);
}
