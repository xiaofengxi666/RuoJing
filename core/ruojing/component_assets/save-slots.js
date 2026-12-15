export function mountSaveSlots(root, options = {}) {
  const { opts, panel, controller, replace, alive } = createPanel(root, "saves", options);
  let active = opts.activeId, selected = active, slots = records(opts.slots);
  let mode = "", message = "";
  function open(next = "") {
    mode = next;
    message = "";
    render();
    if (mode === "rename") panel.querySelector("input")?.select();
    if (mode === "confirm") panel.querySelector('[data-key="cancel"]')?.focus({ preventScroll: true });
  }
  function render(patch = {}) {
    if ("slots" in patch) slots = records(opts.slots);
    if ("activeId" in patch) { active = opts.activeId; selected = active; }
    if ("slots" in patch || "activeId" in patch) { message = ""; mode = ""; }
    const current = slots.find(s => s.id === selected) || slots[0];
    const headingBar = heading(opts.title, "compass", "航行记录   /   " + String(slots.length).padStart(2, "0"));
    if (!current) { replace(headingBar, node("p", "rjh-empty", "尚未保存航程")); return; }
    selected = current.id;
    const main = node("div", "rjh-archive");
    const list = node("nav", "rjh-save-list");
    list.setAttribute("aria-label", "存档列表");
    for (const [i, entry] of slots.entries()) {
      const slot = button("slot-" + entry.id, "", () => { selected = entry.id; open(); }, "rjh-save");
      const inUse = active === entry.id;
      if (inUse) slot.setAttribute("aria-current", "true");
      slot.setAttribute("aria-pressed", selected === entry.id);
      slot.append(node("small", "", "NO. " + String(i + 1).padStart(2, "0")), node("b", "", entry.name || entry.id),
        node("time", "", entry.date), node("span", "", inUse ? "使用中" : entry.location));
      list.append(slot);
    }
    const sheet = node("div", "rjh-save-sheet");
    const top = node("div", "rjh-save-top");
    const title = node("div");
    if (mode === "rename") {
      const form = node("div", "rjh-rename");
      const input = node("input");
      input.setAttribute("aria-label", "存档名称");
      input.value = current.name || current.id;
      input.maxLength = 24;
      const commit = button("rename-ok", "保存", () => {
        if (!form.isConnected || !alive()) return;
        const value = input.value.trim();
        if (!value) { input.setCustomValidity("请输入存档名称"); input.reportValidity(); return; }
        if (value !== current.name && opts.onRename?.(current.id, value) === false) {
          if (form.isConnected) { input.setCustomValidity("改名未成功"); input.reportValidity(); }
          return;
        }
        if (!alive() || !form.isConnected) return;
        slots = slots.map(s => s.id === selected ? { ...s, name: value } : s);
        open();
        panel.querySelector('[data-key="rename"]')?.focus();
      });
      input.addEventListener("input", () => input.setCustomValidity(""));
      input.addEventListener("keydown", event => {
        if (event.key !== "Enter" || event.isComposing) return;
        event.preventDefault();
        commit.click();
      });
      form.append(input, commit, button("discard", "取消", () => open()));
      top.append(form);
    } else {
      const rename = button("rename", "改名", () => open("rename"));
      title.append(node("strong", "", current.name || selected), rename,
        node("small", "", [current.date, current.time && "航行 " + current.time].filter(Boolean).join("   /   ")));
      top.append(title, crew(current.party));
    }
    const route = node("div", "rjh-save-route");
    route.append(icon("anchor"), node("b", "", current.location || "未知航点"), node("span", "", "进度  " + (current.stage || "—")),
      artwork("pearl"), node("b", "", current.coins ?? 0));
    sheet.append(top, route);
    const rows = node("div", "rjh-ledger");
    for (const [key,label] of [["relics","携带奇物"],["blessings","获得祝福"],["items","随身物品"]]) {
      const entries = Array.isArray(current[key]) ? current[key].filter(Boolean) : [];
      const expanded = mode === key;
      const row = button("list-" + key, "", () => open(expanded ? "" : key), "rjh-record rjh-" + key + "-row");
      row.disabled = !entries.length;
      row.setAttribute("aria-expanded", expanded);
      const stat = node("span", "rjh-stat", label);
      stat.append(node("b", "", entries.length));
      const content = node("span", "rjh-tokens");
      for (const item of expanded ? entries : entries.slice(0, key === "blessings" ? 4 : 6)) {
        const part = node("span", "rjh-token");
        const name = item.name || item.icon || "未知";
        part.title = name;
        part.setAttribute("aria-label", name);
        part.append(artwork(item.icon, item.image));
        if (expanded || key === "blessings") part.append(node("span", "", name));
        if (item.level != null || item.count != null) part.append(node("b", "", item.level != null ? "Lv." + item.level : item.count));
        content.append(part);
      }
      if (!entries.length) content.append(node("small", "", "暂无记录"));
      if (!expanded && entries.length > content.childElementCount) content.append(node("b", "", "…"));
      row.append(stat, content, node("span", "", entries.length ? expanded ? "−" : "›" : ""));
      rows.append(row);
    }
    const foot = node("div", "rjh-save-bottom");
    if (mode === "confirm") {
      const yes = button("load-ok", "确认切换", () => {
        if (!alive() || !yes.isConnected || selected === active) return;
        if (opts.onLoad?.(selected, active) === false) message = "读档未完成";
        else { active = current.id; message = "已切换至 " + (current.name || selected); }
        if (alive() && yes.isConnected) { mode = ""; render(); }
      }, "rjh-primary");
      foot.append(notice("切换到「" + (current.name || selected) + "」？"), button("cancel","取消", () => open()), yes);
    } else {
      const load = button("load", selected === active ? "当前存档" : "切换存档", () => open("confirm"), "rjh-primary");
      load.disabled = selected === active || mode === "rename";
      foot.append(notice(message || (selected === active ? "◆   正在使用此存档" : "◇   尚未切换")), load);
    }
    sheet.append(rows, foot);
    main.append(list, sheet);
    replace(headingBar, main);
  }
  return controller(render, null, { current: () => active, slots: () => structuredClone(slots) });
}
