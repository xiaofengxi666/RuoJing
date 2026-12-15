export function mountRelicGallery(root, options = {}) {
  const { opts, panel, controller, replace, alive } = createPanel(root, "gallery", options);
  let favorites = new Set(Array.isArray(opts.favoriteIds) ? opts.favoriteIds : []);
  let filter = "", page = 0, inspected = "", message = "";
  const updateFilter = value => { filter = value; page = 0; inspected = ""; render(); };
  const changePage = value => { page = value; inspected = ""; render(); };

  function render(patch = {}) {
    if ("favoriteIds" in patch) favorites = new Set(Array.isArray(opts.favoriteIds) ? opts.favoriteIds : []);
    const items = records(opts.items);
    const groups = [...new Set(items.map(it => it.group).filter(Boolean))];
    if (filter && filter !== null && !groups.includes(filter)) filter = "";
    const collected = item => !item.locked && favorites.has(item.id);
    const filtered = filter === null ? items.filter(collected) : filter ? items.filter(it => it.group === filter) : items;
    const pages = Math.ceil(filtered.length / 4);
    page = Math.max(0, Math.min(page, pages - 1));
    const visible = filtered.slice(page * 4, page * 4 + 4);
    const head = heading(opts.title, "compass", "已发现  " + items.filter(it => !it.locked).length + "  /  " + items.length);
    const tabs = node("div", "rjh-tabs");
    for (const value of ["", ...groups, null]) {
      const list = value === null ? items.filter(collected) : value ? items.filter(it => it.group === value) : items;
      const tab = button("group-" + (value === null ? "favorite" : value), value ?? "已收藏", () => updateFilter(value));
      if (value === "") tab.textContent = "全部";
      tab.append(node("em", "", list.length));
      tab.setAttribute("aria-pressed", filter === value);
      tabs.append(tab);
    }
    const stage = node("div", "rjh-gallery-body");
    const cards = node("div", "rjh-exhibits");
    const detail = visible.find(it => it.id === inspected);
    if (!detail) inspected = "";
    function inspect(item) {
      inspected = item.id;
      message = "";
      render();
      panel.querySelector('[data-key="back"]')?.focus({ preventScroll: true });
      opts.onInspect?.(item.id);
    }
    for (const item of visible) {
      const card = button("view-" + item.id, "", () => inspect(item), "rjh-exhibit");
      card.dataset.rank = limit(item.rank || 4, 1, 5);
      if (item.locked) card.classList.add("locked");
      const top = node("span", "rjh-specimen");
      top.append(artwork(item.icon, item.image));
      const tag = node("small", "", item.locked ? "未解锁" : item.group);
      if (collected(item)) tag.append(node("b", "", "  ★"));
      const summary = node("span", "rjh-lore");
      summary.append(gild(item.locked ? item.unlock || "尚未发现" : item.desc));
      card.append(tag, top, node("strong", "", item.locked ? "未知奇物" : item.name || item.id), diamonds(item.rank || 4), summary);
      cards.append(card);
    }
    if (!visible.length) cards.append(node("p", "rjh-empty", filter === null ? "还没有收藏，打开奇物详情即可添加。" : "尚未配置奇物"));
    const pager = node("nav", "rjh-pagination");
    pager.setAttribute("aria-label", "图鉴翻页");
    const prev = button("prev", "‹", () => changePage(page - 1));
    const next = button("next", "›", () => changePage(page + 1));
    prev.setAttribute("aria-label", "上一页");
    next.setAttribute("aria-label", "下一页");
    prev.disabled = page === 0;
    next.disabled = page + 1 >= pages;
    pager.append(prev);
    // Keep the previous/next buttons reachable even for a large catalog on a phone.
    const firstPage = Math.max(0, Math.min(page - 2, pages - 5));
    for (let n = firstPage; n < Math.min(firstPage + 5, pages); n++) {
      const dot = button("page-" + n, "", () => changePage(n));
      dot.setAttribute("aria-label", "第 " + (n + 1) + " 页");
      dot.setAttribute("aria-pressed", n === page);
      pager.append(dot);
    }
    pager.append(next);
    if (!detail) {
      stage.append(cards);
      if (pages > 1) stage.append(pager);
    } else {
      const book = node("article", "rjh-gallery-detail");
      if (!panel.querySelector(".rjh-gallery-detail")) book.classList.add("rjh-enter");
      if (detail.locked) book.classList.add("locked");
      const copy = node("div", "rjh-entry");
      const desc = node("p");
      desc.append(gild(detail.locked ? detail.unlock || "尚未发现" : detail.desc));
      copy.append(node("small", "", detail.group || "奇物"), node("h2", "", detail.locked ? "未知奇物" : detail.name || detail.id),
        diamonds(detail.rank || 4), desc, node("p", "rjh-muted", detail.locked ? "" : detail.lore));
      const close = button("back", "返回图鉴", () => {
        inspected = "";
        render();
        const active = [...panel.querySelectorAll(".rjh-exhibit")].find(el => el.dataset.key === "view-" + detail.id);
        (active || panel.querySelector(".rjh-tabs [aria-pressed=true]"))?.focus();
      });
      const actions = node("div", "rjh-row");
      actions.append(close);
      const favorite = button("favorite", collected(detail) ? "取消收藏" : "加入收藏", () => {
        if (!alive() || !favorite.isConnected || detail.locked) return;
        const yes = !collected(detail);
        if (opts.onFavorite?.(detail.id, yes) === false) message = "收藏未能保存";
        else {
          if (yes) favorites.add(detail.id);
          else favorites.delete(detail.id);
          message = "";
        }
        if (alive()) render();
      }, "rjh-primary");
      if (!detail.locked) actions.append(favorite);
      copy.append(actions, notice(message));
      book.append(artwork(detail.icon, detail.image), copy);
      stage.append(book);
    }
    replace(head, tabs, stage);
  }
  return controller(render, null, { favorites: () => [...favorites] });
}
