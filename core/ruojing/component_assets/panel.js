// Shared helpers are included in this module so each package works on its own.
const limit = (value, min, max) => Math.min(max, Math.max(min, Number.isFinite(+value) ? +value : min));

function records(value) {
  const seen = new Set();
  if (!Array.isArray(value)) return [];
  return value.filter(entry => {
    if (!entry || typeof entry.id !== "string" || !entry.id || seen.has(entry.id)) return false;
    seen.add(entry.id);
    return true;
  });
}

function node(tag, className = "", text) {
  const el = document.createElement(tag);
  el.className = className;
  if (text != null) el.textContent = String(text);
  return el;
}

function button(key, text, click, style = "") {
  const el = node("button", style, text);
  el.type = "button";
  el.dataset.key = key;
  el.addEventListener("click", click);
  return el;
}

const glyphs = {
  wave: "M2 15C6 15 6 4 14 4Q21 4 22 11C17 6 12 10 14 14Q15 17 21 16M2 19Q5 17 8 19T14 19T22 19",
  moon: "M20 15A9 9 0 0 1 9 3A9.5 9.5 0 1 0 20 15ZM17 2L18 5L21 6L18 7L17 10L16 7L13 6L16 5Z",
  anchor: "M9 5A3 3 0 1 0 15 5A3 3 0 1 0 9 5M12 8V22M7 11H17M2 14Q3 20 12 22Q21 20 22 14M2 18V14L6 15M18 15L22 14V18",
  bell: "M4 17Q7 14 7 9A5 5 0 1 1 17 9Q17 14 20 17ZM10 20Q12 23 14 20M12 2V4M7 13H17",
  leaf: "M3 21Q9 12 16 9M6 18C0 8 12 4 21 3C20 11 17 22 6 18ZM10 14V10M10 14H15",
  gem: "M2 9L7 4H17L22 9L12 21ZM2 9H22M12 4L8 9L12 21L16 9Z",
  key: "M13 5A5 5 0 1 1 14 12L6 20H3V17L5 15H8V12L12 9Q11 7 13 5ZM17 7H18",
  spark: "M12 2L14 9L21 11L14 14L12 22L9 14L2 11L9 9ZM19 2V6M17 4H21",
  bolt: "M14 2L4 14H11L10 22L20 9H13Z",
  shield: "M12 2L21 6C21 14 18 19 12 22C6 19 3 14 3 6ZM8 12L11 15L16 9",
  compass: "M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M17 7L10 10L7 17L14 14ZM10 10L14 14",
  check: "M4 12L10 18L20 6",
  sound: "M3 9H7L13 4V20L7 15H3ZM16 8Q20 12 16 16M19 5Q25 12 19 19",
  music: "M8 17V6L20 3V14M8 10L20 7M8 17A3 2.5 0 1 1 2 17A3 2.5 0 1 1 8 17M20 14A3 2.5 0 1 1 14 14A3 2.5 0 1 1 20 14",
};

function svgNode(tag, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, val);
  return el;
}

function icon(name) {
  const svg = svgNode("svg", { viewBox: "0 0 24 24", class: "rjh-icon", "aria-hidden": "true" });
  svg.append(svgNode("path", { d: Object.hasOwn(glyphs, name) ? glyphs[name] : glyphs.spark,
    stroke: "currentColor", "stroke-width": 1.65, "stroke-linejoin": "round", "stroke-linecap": "round",
    fill: "currentColor", "fill-opacity": .08 }));
  return svg;
}

// Coordinates in art/treasures.svg. Each illustration has an independent 120 × 120 view.
const symbols = ["gem", "key", "leaf", "moon", "bell", "potion", "compass", "ticket",
  "spark", "book", "pearl", "anchor", "shield", "lantern", "bolt", "wave"];
function artwork(name, url) {
  const item = node("span", "rjh-art");
  item.setAttribute("aria-hidden", "true");
  const index = symbols.includes(name) ? symbols.indexOf(name) : 8;
  item.style.backgroundPosition = (index % 4) * 100 / 3 + "% " + Math.floor(index / 4) * 100 / 3 + "%";
  if (url) imageOver(item, url);
  return item;
}

function imageOver(target, url) {
  const img = node("img");
  img.alt = "";
  img.addEventListener("load", () => { target.style.backgroundImage = "none"; }, { once: true });
  img.addEventListener("error", () => img.remove(), { once: true });
  img.src = url;
  target.append(img);
}

function face(role, name, url) {
  const avatar = node("span", "rjh-face");
  avatar.title = name || "";
  avatar.style.backgroundPosition = role === "fox" ? "50% center" : role === "whale" ? "100% center" : "left center";
  if (url) imageOver(avatar, url);
  return avatar;
}

function crew(list) {
  const party = node("div", "rjh-crew");
  for (const role of records(list)) party.append(face(role.id, role.name, role.avatar));
  return party;
}

function gild(text) {
  const fragment = document.createDocumentFragment();
  const chunks = String(text || "").split(/([+−-]?\d+(?:\.\d+)?[%％]?)/g);
  chunks.forEach((part, index) => fragment.append(index % 2 ? node("b", "", part) : part));
  return fragment;
}

function notice(message) {
  const el = node("div", "rjh-status", message);
  el.setAttribute("role", "status");
  return el;
}

function diamonds(rank = 3) {
  const stars = node("span", "rjh-rank", "✦".repeat(Math.floor(limit(rank, 1, 5))));
  stars.setAttribute("aria-label", stars.textContent.length + " 星");
  return stars;
}

// A short, local burst. Replacing the panel or destroying the instance also removes it.
function celebrate(target) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const burst = node("span", "rjh-burst");
  burst.setAttribute("aria-hidden", "true");
  for (let n = 0; n < 14; n++) {
    const spark = node("i");
    spark.style.setProperty("--angle", n * 360 / 14 + "deg");
    spark.style.setProperty("--radius", 42 + (n * 17) % 48 + "px");
    burst.append(spark);
  }
  burst.addEventListener("animationend", () => burst.remove(), { once: true });
  burst.addEventListener("animationcancel", () => burst.remove(), { once: true });
  target.append(burst);
}

function heading(title, mark, info = "") {
  const row = node("header", "rjh-heading");
  row.append(icon(mark), node("strong", "", title), node("span", "", info));
  return row;
}

function createPanel(root, kind, options) {
  if (!(root instanceof HTMLElement)) throw new TypeError("A component root element is required");
  const panel = node("section", "rjh-panel rjh-" + kind);
  panel.dataset.kit = kit;
  const opts = { ...defaults, ...options };
  let closed = false;
  root.replaceChildren(panel);

  // Preserve the portrait while stats or text change. Only a different character
  // or skin should replay the entrance animation and reload a custom image.
  let picture, lastRole, lastUrl;
  function illustration(role, url) {
    if (picture && lastRole === role && lastUrl === url) {
      picture.classList.remove("rjh-enter");
      return picture;
    }
    picture = node("div", "rjh-figure rjh-enter");
    lastRole = role;
    lastUrl = url;
    if (url) imageOver(picture, url);
    return picture;
  }

  function replace(...children) {
    const focused = panel.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    panel.replaceChildren(...children);
    if (focused) {
      const buttons = [...panel.querySelectorAll("[data-key]:not(:disabled)")];
      const target = buttons.find(item => item.dataset.key === focused) || buttons[0];
      target?.focus({ preventScroll: true });
    }
  }

  function controller(render, cleanup, extra = {}) {
    function update(patch = {}) {
      if (closed) return;
      Object.assign(opts, patch);
      render(patch);
    }
    function destroy() {
      if (closed) return;
      closed = true;
      cleanup?.();
      panel.remove();
    }
    render({});
    return { update, updateBindings: update, destroy, ...extra };
  }

  return { panel, opts, replace, illustration, controller, alive: () => !closed };
}
