export function mountHeroProfile(root, options = {}) {
  const { opts, panel, replace, controller, alive, illustration } = createPanel(root, "profile", options);
  let active = opts.activeId, heroes = records(opts.heroes), books = Math.floor(limit(opts.books, 0, 1e9));
  let skill = 0, feedback = "";
  function select(id) {
    if (active === id) return;
    active = id;
    skill = 0;
    feedback = "";
    render();
    opts.onSelect?.(id);
  }
  function render(patch = {}) {
    if ("heroes" in patch) heroes = records(opts.heroes);
    if ("books" in patch) books = Math.floor(limit(opts.books, 0, 1e9));
    if ("activeId" in patch) active = opts.activeId;
    if ("heroes" in patch || "activeId" in patch) { skill = 0; feedback = ""; }
    const hero = heroes.find(item => item.id === active) || heroes[0];
    if (!hero) { replace(heading(opts.title, "spark"), node("p", "rjh-empty", "请添加角色")); return; }
    active = hero.id;
    const level = Math.floor(limit(hero.level, 1, 9999)), cap = Math.floor(limit(hero.cap ?? 99, 1, 9999));
    const cost = Math.floor(limit(hero.cost ?? 1, 0, 1e9));
    const full = level >= cap, insufficient = books < cost;
    const profile = node("div", "rjh-hero");
    profile.dataset.hero = hero.id;
    const header = heading(opts.title, "spark");
    header.lastChild.append(artwork("book"), "远航手记   ", node("b", "", books));
    const roster = node("nav", "rjh-roster");
    roster.setAttribute("aria-label", "角色列表");
    for (const entry of heroes) {
      const tab = button("hero-" + entry.id, "", () => select(entry.id));
      tab.append(face(entry.id, entry.name, entry.avatar), node("small", "", "Lv." + (entry.level ?? 1)));
      tab.setAttribute("aria-label", entry.name || entry.id);
      tab.setAttribute("aria-pressed", active === entry.id);
      roster.append(tab);
    }
    const portrait = hero.portrait || (hero === heroes[0] && opts.portrait);
    const fig = illustration(hero.id, portrait);
    const info = node("section", "rjh-hero-stats");
    const intro = node("div", "rjh-intro");
    intro.append(node("small", "", hero.role), node("h2", "", hero.name || active), diamonds(hero.rank ?? 5));
    const stats = node("div", "rjh-attributes");
    for (const [key,label,shape] of [["hp","生命","leaf"],["attack","攻击","bolt"],["defense","防御","shield"]]) {
      const stat = node("div");
      stat.append(icon(shape), node("small", "", label), node("b", "", Math.floor(limit(hero[key], 0, 1e9))));
      stats.append(stat);
    }
    const skills = Array.isArray(hero.skills) ? hero.skills.filter(Boolean) : [];
    const abilities = node("div", "rjh-abilities");
    if (!skills[skill]) skill = 0;
    skills.forEach((entry,i) => {
      const pick = button("skill-" + i, "", () => { skill = i; render(); });
      pick.append(artwork(entry.icon, entry.image));
      pick.setAttribute("aria-label", entry.name || "技能 " + (i + 1));
      pick.setAttribute("aria-pressed", i === skill);
      abilities.append(pick);
    });
    info.append(intro, stats);
    if (skills.length) {
      const entry = skills[skill];
      const desc = node("p");
      desc.append(node("b", "", entry.name || "技能"), document.createTextNode("   "), gild(entry.desc));
      info.append(node("h3", "", "技能"), abilities, desc);
    }
    const side = node("aside", "rjh-growth");
    const lvl = node("div", "rjh-level");
    lvl.append(node("small", "", "LV."), node("b", "", level), node("span", "", "/ " + cap));
    const line = node("progress");
    line.setAttribute("aria-label", "角色等级");
    line.max = cap;
    line.value = level;
    side.append(node("small", "rjh-role", hero.style || "角色"), lvl, line);
    if (hero.equipment) {
      const gear = node("div", "rjh-gear");
      gear.append(artwork(hero.equipment.icon, hero.equipment.image), node("h3", "", hero.equipment.name || "装备"),
        node("p", "", hero.equipment.desc || ""));
      side.append(gear);
    }
    const spend = node("div", "rjh-cost");
    if (!full) spend.append(artwork("book"), "消耗 × " + cost);
    const upgrade = button("upgrade", full ? "等级已满" : insufficient ? "手记不足" : "升  级", () => {
      if (full || insufficient || !alive() || !upgrade.isConnected) return;
      const result = opts.onLevelUp?.(active, level + 1, cost);
      if (!alive() || !upgrade.isConnected) return;
      if (result === false) { feedback = "升级未完成"; render(); return; }
      books -= cost;
      const updated = { ...hero, level: level + 1 };
      for (const [i,key] of ["hp","attack","defense"].entries()) {
        updated[key] = Math.floor(limit(hero[key], 0, 1e9) + limit(hero.growth?.[i], 0, 1e6));
      }
      heroes = heroes.map(item => item === hero ? updated : item);
      feedback = "等级提升  ·  Lv." + updated.level;
      render();
      celebrate(panel.querySelector(".rjh-level"));
    }, "rjh-upgrade");
    upgrade.disabled = full || insufficient;
    side.append(spend, upgrade, notice(feedback));
    const watermark = node("div", "rjh-codename", hero.code);
    watermark.setAttribute("aria-hidden","true");
    profile.append(watermark, fig, header, roster, info, side);
    replace(profile);
  }
  return controller(render, null, { state: () => ({ activeId: active, books, heroes: structuredClone(heroes) }) });
}
