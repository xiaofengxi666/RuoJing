function seaChart(ports, current, selected) {
  const svg = svgNode("svg", { viewBox: "0 0 560 224", preserveAspectRatio: "none", "aria-hidden": "true" });
  // Positions and links remain data-driven when the game supplies a different chart.
  for (const from of ports.values()) for (const id of from.next) {
    const to = ports.get(id);
    if (!to) continue;
    const x = from.x * 5.6, y = from.y * 2.24, tx = to.x * 5.6, ty = to.y * 2.24;
    const open = from.id === current, active = open && id === selected;
    svg.append(svgNode("path", {
      d: `M${x} ${y} C${(x + tx) / 2} ${y}, ${(x + tx) / 2} ${ty}, ${tx} ${ty}`,
      stroke: active ? "#fff9c7" : open ? "#ffcc6b" : "#b9d2cf", "stroke-width": active ? 3 : 2,
      fill: "none", "stroke-linecap": "round", "stroke-dasharray": "4 7", "vector-effect": "non-scaling-stroke",
      class: active ? "rjh-course" : "",
    }));
  }
  return svg;
}

export function mountVoyageMap(root, options = {}) {
  const { opts, replace, controller, alive } = createPanel(root, "voyage", options);
  let current = opts.currentId, selected = "";
  function render(patch = {}) {
    if ("currentId" in patch && patch.currentId !== current) { current = opts.currentId; selected = ""; }
    const ports = new Map(records(opts.ports).map(p => [p.id, {
      ...p, x: limit(p.x, 9, 91), y: limit(p.y, 13, 77), name: p.name || p.id,
      next: Array.isArray(p.next) ? [...new Set(p.next)].filter(id => id !== p.id) : [],
    }]));
    if (!ports.size) {
      replace(heading(opts.title, "compass"), node("p", "rjh-empty", "尚未配置航线"));
      return;
    }
    if (!ports.has(current)) current = ports.keys().next().value;
    const here = ports.get(current), next = here.next.filter(id => ports.has(id));
    if (!next.includes(selected)) selected = next[0] || "";
    const target = ports.get(selected);
    const chart = node("div", "rjh-chart"), choices = node("div", "rjh-tabs");
    const choose = id => { selected = id; render(); };
    if (opts.background) imageOver(chart, opts.background);
    chart.append(seaChart(ports, current, selected));
    for (const p of ports.values()) {
      const available = next.includes(p.id);
      const marker = button("pin-" + p.id, "", () => choose(p.id), "rjh-pin");
      marker.style.left = p.x + "%";
      marker.style.top = p.y + "%";
      marker.disabled = !available;
      marker.append(artwork(p.icon, p.image), node("span", "rjh-port-name", p.name));
      if (p.id === current) marker.setAttribute("aria-current", "location");
      if (available) {
        marker.setAttribute("aria-pressed", p.id === selected);
        const option = button("route-" + p.id, p.name, () => choose(p.id));
        option.setAttribute("aria-pressed", p.id === selected);
        choices.append(option);
      }
      chart.append(marker);
    }
    const head = heading(opts.title, "compass", "当前位置 · " + here.name);
    if (!target) {
      replace(head, chart, node("p", "rjh-end", here.next.length ? "没有可用的下一站" : "航程完成 · " + here.name));
      return;
    }
    const footer = node("div", "rjh-departure");
    const go = button("go", "前往 " + target.name, () => {
      if (!alive() || !go.isConnected || current !== here.id || selected !== target.id) return;
      if (opts.onTravel?.(target.id, current) === false || !alive()) return;
      current = target.id;
      selected = "";
      render();
      if (!target.next.length) opts.onArrive?.(current);
    }, "rjh-primary");
    footer.append(node("p", "rjh-muted", target.desc || "选择下一站，确认后出发。"), go);
    replace(head, chart, choices, footer);
  }
  return controller(render, null, { current: () => current });
}
