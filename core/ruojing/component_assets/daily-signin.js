export function mountDailySignin(root, options = {}) {
  const { opts, panel, replace, controller, alive, illustration } = createPanel(root, "signin", options);
  let claimed = new Set(Array.isArray(opts.claimedIds) ? opts.claimedIds : []);
  let poster = !!opts.poster, feedback = "";
  function render(patch = {}) {
    if ("claimedIds" in patch) claimed = new Set(Array.isArray(opts.claimedIds) ? opts.claimedIds : []);
    if ("poster" in patch) poster = !!opts.poster;
    if ("days" in patch || "claimedIds" in patch || "rewards" in patch || "ended" in patch) feedback = "";
    panel.classList.toggle("poster", poster);
    const rewards = records(opts.rewards).slice(0, 7);
    const days = Math.floor(limit(opts.days, 0, rewards.length));
    const figure = illustration(poster, opts.portrait);
    const scene = node("div", "rjh-invitation");
    const theme = button("theme", poster ? "晨光版" : "绯夜版", () => { poster = !poster; render(); }, "rjh-theme");
    theme.prepend(icon(poster ? "spark" : "moon"));
    const head = node("header", "rjh-event-title");
    head.append(node("small", "", "✦   每日签到   ✦"), node("h2", "", opts.title),
      node("div", "", opts.ended ? "活动已结束" : opts.remaining));
    const calendar = node("div", "rjh-calendar");
    if (rewards.length === 7) calendar.classList.add("week");
    const board = node("div", "rjh-days");
    for (const [index, it] of rewards.entries()) {
      const day = index + 1, done = claimed.has(it.id);
      const canClaim = !opts.ended && day <= days && !done;
      const label = done ? "已领取" : opts.ended ? "已结束" : canClaim ? "领取" : "待开放";
      const reward = (it.name || it.id) + " × " + Math.floor(limit(it.count ?? 1, 1, 1e9));
      const cell = button("day-" + it.id, "", () => {
        if (!alive() || !cell.isConnected || !canClaim || claimed.has(it.id)) return;
        claimed.add(it.id);
        const accepted = opts.onClaim?.(it.id, day) !== false;
        if (!alive()) return;
        if (!accepted) claimed.delete(it.id);
        feedback = accepted ? "获得  " + reward : "领取未完成，请重试";
        render();
        const picked = panel.querySelectorAll(".rjh-day")[index];
        if (accepted && picked) celebrate(picked);
      }, "rjh-day");
      cell.disabled = !canClaim;
      cell.dataset.state = done ? "claimed" : canClaim ? "open" : "locked";
      cell.title = reward;
      cell.setAttribute("aria-label", "第 " + day + " 天 " + reward + " " + label);
      const number = node("span", "rjh-day-index");
      number.append(node("small", "", "DAY"), node("b", "", String(day).padStart(2,"0")));
      const art = artwork(it.icon, it.image);
      if (done) art.append(icon("check"));
      const prize = node("span", "rjh-prize", it.name || it.id);
      prize.append(node("b", "", " ×" + Math.floor(limit(it.count ?? 1, 1, 1e9))));
      cell.append(number, art, prize, node("span", "rjh-day-state", label));
      board.append(cell);
    }
    const foot = node("div", "rjh-calendar-foot");
    const progress = node("span", "", "累计登录  ");
    progress.append(node("b", "", days), " / " + rewards.length + " 天");
    const next = rewards.find((it, i) => !claimed.has(it.id) && i < days);
    const allClaimed = rewards.every(it => claimed.has(it.id));
    const hint = opts.ended ? "活动已结束" : allClaimed ? "本期奖励已集齐" : next ? "点击高亮奖励领取" : "今日已签到";
    foot.append(progress, notice(feedback || hint));
    if (rewards.length) calendar.append(board, foot);
    else calendar.append(node("p", "rjh-empty", "尚未配置奖励"));
    scene.append(theme, figure, head, calendar);
    replace(scene);
  }
  return controller(render, null, { claimed: () => [...claimed] });
}
