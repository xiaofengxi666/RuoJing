export function mountBattleHud(root, options = {}) {
  const { opts, panel, replace, controller, alive } = createPanel(root, "battle", options);
  const cooldowns = new Map();
  let pausedAt = opts.paused ? performance.now() : null;
  let timer, skills, status;
  const now = () => pausedAt ?? performance.now();

  function refresh() {
    clearTimeout(timer);
    if (!alive()) return;
    const time = now();
    const ready = [];
    for (const [id, cd] of cooldowns) {
      if (cd.end <= time) {
        cooldowns.delete(id);
        ready.push(id);
      }
    }
    for (const { skill, el, caption } of skills) {
      const cd = cooldowns.get(skill.id);
      const cost = limit(skill.cost, 0, 1e9);
      const low = limit(opts.energy, 0, opts.maxEnergy) < cost;
      const empty = !(opts.health > 0);
      el.disabled = opts.paused || empty || low || !!cd || !!skill.disabled;
      el.style.setProperty("--wait", cd ? Math.ceil((cd.end - time) / cd.total * 360) + "deg" : "0deg");
      const text = cd ? Math.ceil((cd.end - time) / 100) / 10 + " s" : skill.disabled ? "已禁用"
        : empty ? "已倒下" : opts.paused ? "暂停" : low ? "能量不足" : cost + " 能量";
      if (text !== caption.textContent) caption.textContent = text;
    }
    if (cooldowns.size && !opts.paused) timer = setTimeout(refresh, 80);
    for (const id of ready) if (alive()) opts.onReady?.(id);
  }

  function cast(id) {
    if (!alive()) return false;
    refresh();
    const found = skills.find(item => item.skill.id === id);
    if (!found || found.el.disabled) return false;
    const { skill } = found;
    const total = limit(skill.cooldown, 0, 3600) * 1000;
    if (opts.onCast?.(id, limit(skill.cost, 0, 1e9)) === false || !alive()) return false;
    if (total > 0) cooldowns.set(id, { total, end: now() + total });
    status.textContent = "已释放 · " + (skill.name || id);
    // A game may refresh the energy bar and replace the buttons inside onCast.
    const button = skills.find(item => item.skill.id === id);
    if (button) celebrate(button.el);
    refresh();
    return true;
  }

  function meter(title, raw, maximum, isLife) {
    const max = Math.max(1, Number(maximum) || 1), value = limit(raw, 0, max);
    const shield = isLife ? limit(opts.shield, 0, 1e9) : 0;
    const row = node("div", "rjh-meter" + (isLife ? " life" : ""));
    const track = node("div", "rjh-track"), fill = node("i"), armor = node("b");
    fill.style.width = 100 * value / max + "%";
    armor.style.width = 100 * Math.min(1, shield / max) + "%";
    track.append(fill, armor);
    const text = node("span", "", value + " / " + max);
    if (shield) text.append(node("em", "", " +" + shield));
    row.append(node("span", "", title), track, text);
    return row;
  }

  function render() {
    panel.classList.toggle("rjh-overlay", !!opts.transparent);
    if (opts.paused && pausedAt === null) pausedAt = performance.now();
    if (!opts.paused && pausedAt !== null) {
      const gap = performance.now() - pausedAt;
      for (const cd of cooldowns.values()) cd.end += gap;
      pausedAt = null;
    }
    const bar = node("div", "rjh-skills");
    status = node("span", "", "");
    status.setAttribute("role", "status");
    const head = heading(opts.name, "shield", "");
    head.firstChild.replaceWith(face(opts.heroId, opts.name, opts.avatar));
    head.lastChild.append(node("b", "", "Lv. " + opts.level));
    skills = records(opts.skills).map(skill => {
      const el = button("cast-" + skill.id, "", () => cast(skill.id));
      const caption = node("span");
      const disc = node("span", "rjh-disc");
      disc.append(artwork(skill.icon, skill.image));
      el.append(disc, node("strong", "", skill.name || skill.id), caption);
      bar.append(el);
      return { skill, el, caption };
    });
    for (const id of cooldowns.keys()) if (!skills.some(item => item.skill.id === id)) cooldowns.delete(id);
    const vitals = node("div", "rjh-vitals");
    vitals.append(head, meter("生命", opts.health, opts.maxHealth, true), meter("能量", opts.energy, opts.maxEnergy, false));
    replace(vitals, status, skills.length ? bar : node("p", "rjh-empty", "尚未配置技能"));
    refresh();
  }

  return controller(render, () => { clearTimeout(timer); cooldowns.clear(); }, {
    cast, resetCooldowns() { cooldowns.clear(); refresh(); },
  });
}
