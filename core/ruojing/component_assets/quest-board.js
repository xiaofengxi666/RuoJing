export function mountQuestBoard(root, options = {}) {
  const { opts, replace, controller, alive } = createPanel(root, "quests", options);
  let filter = 0, tracked = opts.trackedId;
  let claimed = new Set(Array.isArray(opts.claimedIds) ? opts.claimedIds : []);
  const labels = ["全部", "进行中", "待领取", "已领取"];

  function render(patch = {}) {
    if ("claimedIds" in patch) claimed = new Set(Array.isArray(opts.claimedIds) ? opts.claimedIds : []);
    if ("trackedId" in patch) tracked = opts.trackedId;
    const quests = records(opts.quests).map(q => {
      const goal = limit(q.goal, 1, 1e9), value = limit(q.value, 0, goal);
      const state = claimed.has(q.id) ? 3 : value >= goal ? 2 : 1;
      return { ...q, goal, value, state };
    });
    const pending = quests.filter(q => q.state === 2).length;
    const head = heading(opts.title, "compass", pending ? pending + " 项可领取" : "共 " + quests.length + " 项");
    const journal = node("div", "rjh-journal");
    const figure = node("aside", "rjh-courier");
    figure.append(node("small", "", "委托进度"), node("b", "", quests.filter(q => q.state === 3).length + " / " + quests.length));
    const tabs = node("div", "rjh-tabs"), list = node("div", "rjh-tasks");
    labels.forEach((label, index) => {
      const el = button("filter-" + index, label, () => { filter = index; render(); });
      el.setAttribute("aria-pressed", index === filter);
      tabs.append(el);
    });
    for (const q of quests.filter(q => !filter || filter === q.state)) {
      const row = node("article", "rjh-task");
      const copy = node("div");
      const name = q.name || q.id;
      copy.append(node("strong", "", name));
      const track = node("progress");
      track.setAttribute("aria-label", name);
      track.max = q.goal;
      track.value = q.value;
      const info = node("div", "rjh-progress");
      info.append(track, node("span", "", q.value + " / " + q.goal));
      copy.append(info);
      if (q.reward) copy.append(node("small", "", q.reward));
      const action = button("task-" + q.id, q.state === 3 ? "已领取" : q.state === 2 ? "领取" : tracked === q.id ? "追踪中" : "追踪", () => {
        if (!alive() || claimed.has(q.id) || !row.isConnected) return;
        if (q.state === 2) {
          claimed.add(q.id);
          if (opts.onClaim?.(q.id) === false) claimed.delete(q.id);
          else if (tracked === q.id) tracked = "";
        } else {
          tracked = tracked === q.id ? "" : q.id;
          opts.onTrack?.(tracked);
        }
        if (alive()) render();
      }, q.state === 2 ? "rjh-primary" : "");
      if (q.state === 1) action.setAttribute("aria-pressed", tracked === q.id);
      action.disabled = q.state === 3;
      row.dataset.state = q.state;
      row.append(artwork(q.icon, q.image), copy, action);
      list.append(row);
    }
    if (!list.childElementCount) list.append(node("p", "rjh-empty", "暂无符合条件的委托"));
    journal.append(head, tabs, list);
    replace(figure, journal);
  }
  return controller(render, null, { claimed: () => [...claimed] });
}
