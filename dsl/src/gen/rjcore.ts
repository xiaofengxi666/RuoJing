// Web / Cocos 共享的标准库支持代码段（JS 源码模板，Cocos 侧作为 .ts 模块导出）。
// 拆段原则：纯逻辑（数值、层级、动画、输入核心、物理、实体行为）与宿主耦合
// （DOM 输入/UI、three.js 网格、Canvas 绘制）分开，Cocos 后端只复用纯逻辑段。
// web.ts 的 RJ3D/RJ2D 由这些段按原顺序拼接，生成物与拆分前逐字节一致。

export const RJ_NUM = `
// 向量/数值助手（DSL 运算符的通用实现）
// 只把带 x 分量的对象当向量：实体也是对象，按引用比较，不能走向量分支
export const isV = v => v !== null && typeof v === 'object' && 'x' in v;
export function copyInitialStates(states) {
  const copy = {};
  for (const [key, value] of Object.entries(states)) copy[key] = isV(value) ? { ...value } : value;
  return copy;
}
function vop(a, b, f) {
  const A = isV(a), B = isV(b);
  const r = { x: f(A ? a.x : a, B ? b.x : b), y: f(A ? a.y : a, B ? b.y : b) };
  if ((A && 'z' in a) || (B && 'z' in b)) r.z = f(A ? a.z ?? 0 : a, B ? b.z ?? 0 : b);
  return r;
}
export function add(a, b) { return isV(a) || isV(b) ? vop(a, b, (x, y) => x + y) : a + b; }
export function sub(a, b) { return isV(a) || isV(b) ? vop(a, b, (x, y) => x - y) : a - b; }
export function mul(a, b) { return isV(a) || isV(b) ? vop(a, b, (x, y) => x * y) : a * b; }
export function div(a, b) { return isV(a) || isV(b) ? vop(a, b, (x, y) => x / y) : a / b; }
export function mod(a, b) { return isV(a) || isV(b) ? vop(a, b, (x, y) => x % y) : a % b; }
export function neg(a) { return isV(a) ? vop(a, 0, x => -x) : -a; }
export function eq(a, b) {
  if (isV(a) || isV(b)) {
    const A = isV(a), B = isV(b);
    const za = A && 'z' in a, zb = B && 'z' in b;
    return za === zb && (A ? a.x : a) === (B ? b.x : b) && (A ? a.y : a) === (B ? b.y : b)
      && (!za || (A ? a.z : 0) === (B ? b.z : 0));
  }
  return a === b;
}
// 长度用 sqrt 而非 hypot：sqrt 在各引擎都是正确舍入的，跨引擎轨迹才能逐位对齐
export function vlen(v) { const z = v.z ?? 0; return Math.sqrt(v.x * v.x + v.y * v.y + z * z); }
export function vdist(a, b) { return vlen(sub(a, b)); }
export function vnorm(v) { const l = vlen(v) || 1; return div(v, l); }
export function vabs(v) { return isV(v) ? vop(v, 0, x => Math.abs(x)) : Math.abs(v); }
export function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
// 随机数：平时用 Math.random；轨迹验证时切到固定种子的 mulberry32（各引擎同一算法）
let seedState = null;
export function setSeed(seed) { seedState = seed === null || seed === undefined ? null : seed >>> 0; }
export function getSeedState() { return seedState; }
function rnd() {
  if (seedState === null) return Math.random();
  seedState = (seedState + 0x6d2b79f5) >>> 0;
  let t = Math.imul(seedState ^ (seedState >>> 15), 1 | seedState);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
export function rand(a, b) { return a === undefined ? rnd() : a + rnd() * (b - a); }
export function randi(a, b) { return Math.floor(rand(a, b + 1)); }
export function hx(r, g, b) {
  const c = n => Math.round(clamp(n, 0, 1) * 255).toString(16).padStart(2, '0');
  return '#' + c(r) + c(g) + c(b);
}
export function hxa(r, g, b) { return hx(r, g, b); }
export function cp(c, k) {
  const n = parseInt(String(c).slice(1), 16);
  const shift = { r: 16, g: 8, b: 0 }[k];
  return shift === undefined ? 1 : ((n >>> shift) & 255) / 255;
}
`;

export const RJ_TREE = `
// ===== 层级：子实体跟随父实体 =====
// 子实体的 pos 是由父实体推出来的世界坐标；rot / yaw / scl / off 是相对父实体的值。
// 世界朝向用 3x3 旋转矩阵逐级相乘（wm，行主序），渲染用的欧拉角（we，弧度）从矩阵取回；
// 缩放按分量逐级相乘：父实体非等比缩放且子实体有旋转时是近似，不做剪切。
const D2R = Math.PI / 180;
// 与渲染同一个欧拉顺序：R = Rx · Ry · Rz，绕 Y 的角度含 yaw
function rotMat(r, yaw) {
  const a = r.x * D2R, b = r.y * D2R + yaw, c = r.z * D2R;
  const ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cc = Math.cos(c), sc = Math.sin(c);
  return [
    cb * cc, -cb * sc, sb,
    ca * sc + sa * cc * sb, ca * cc - sa * sc * sb, -sa * cb,
    sa * sc - ca * cc * sb, sa * cc + ca * sc * sb, ca * cb,
  ];
}
function mulMat(a, b) {
  return [
    a[0] * b[0] + a[1] * b[3] + a[2] * b[6], a[0] * b[1] + a[1] * b[4] + a[2] * b[7], a[0] * b[2] + a[1] * b[5] + a[2] * b[8],
    a[3] * b[0] + a[4] * b[3] + a[5] * b[6], a[3] * b[1] + a[4] * b[4] + a[5] * b[7], a[3] * b[2] + a[4] * b[5] + a[5] * b[8],
    a[6] * b[0] + a[7] * b[3] + a[8] * b[6], a[6] * b[1] + a[7] * b[4] + a[8] * b[7], a[6] * b[2] + a[7] * b[5] + a[8] * b[8],
  ];
}
function eulerOf(m, out) {
  out.y = Math.asin(clamp(m[2], -1, 1));
  if (Math.abs(m[2]) < 0.9999999) { out.x = Math.atan2(-m[5], m[8]); out.z = Math.atan2(-m[1], m[0]); }
  else { out.x = Math.atan2(m[7], m[4]); out.z = 0; }
}
// 世界旋转矩阵：子实体在 place 里算好；根实体按需现算，下次 place 时作废
function matOf(e) { return e.wm ?? (e.wm = rotMat(e.rot, e.yaw)); }
/** 按父实体当前的世界变换，算出 e 的世界位置、朝向与缩放。 */
export function place(e) {
  const p = e.parent;
  if (!p) {
    e.wm = null;
    e.we.x = e.rot.x * D2R; e.we.y = e.rot.y * D2R + e.yaw; e.we.z = e.rot.z * D2R;
    e.ws.x = e.scl.x; e.ws.y = e.scl.y; e.ws.z = e.scl.z;
    return;
  }
  const m = matOf(p);
  const x = e.off.x * p.ws.x, y = e.off.y * p.ws.y, z = e.off.z * p.ws.z;
  e.pos.x = p.pos.x + (m[0] * x + m[1] * y + m[2] * z);
  e.pos.y = p.pos.y + (m[3] * x + m[4] * y + m[5] * z);
  e.pos.z = p.pos.z + (m[6] * x + m[7] * y + m[8] * z);
  e.wm = mulMat(m, rotMat(e.rot, e.yaw));
  eulerOf(e.wm, e.we);
  e.ws.x = p.ws.x * e.scl.x; e.ws.y = p.ws.y * e.scl.y; e.ws.z = p.ws.z * e.scl.z;
}
// 从根往下重算 e 这条链：处理器里改过父实体的朝向后，立刻要用到最新的世界变换
function refresh(e, depth) {
  if (e.parent && depth < 32) refresh(e.parent, depth + 1);
  place(e);
}
function syncEnt(e, stamp, depth) {
  if (e.stamp === stamp) return;
  e.stamp = stamp;
  if (e.parent && depth < 32) syncEnt(e.parent, stamp, depth + 1);
  place(e);
}
/** 每帧一次：父实体先于子实体更新，与实体在列表里的先后无关。 */
export function syncTree(G) {
  const stamp = ++G.stamp;
  for (const e of G.ents) syncEnt(e, stamp, 0);
}
function rootOf(e) { let n = 0; while (e.parent && n++ < 32) e = e.parent; return e; }
/** 同一棵树里的实体互不阻挡、互不触发碰撞事件（炮塔不会顶开自己的车身）。 */
export function sameTree(a, b) { return a.parent || b.parent ? rootOf(a) === rootOf(b) : false; }
/** 父实体销毁时，子孙在同一帧一并销毁。 */
export function killOrphans(G) {
  for (const e of G.ents) {
    let p = e.parent, n = 0;
    while (p && !e.dead && n++ < 32) { if (p.dead) e.dead = true; p = p.parent; }
  }
}
// attach / detach 只改变位置关系：实体自己的 rotation / scale 数值不变，挂接后按相对父实体解释
export function attach(c, p, off) {
  if (!c || !p || c === p) return;
  for (let q = p, n = 0; q && n < 32; q = q.parent, n++) if (q === c) return;   // 不能挂到自己的子孙上
  refresh(p, 0);
  if (off) c.off = { x: off.x, y: off.y ?? 0, z: off.z ?? 0 };
  else {
    // 不给偏移：留在当前的世界位置（逆旋转 = 转置）
    const m = matOf(p), dx = c.pos.x - p.pos.x, dy = c.pos.y - p.pos.y, dz = c.pos.z - p.pos.z;
    c.off = {
      x: (m[0] * dx + m[3] * dy + m[6] * dz) / (p.ws.x || 1),
      y: (m[1] * dx + m[4] * dy + m[7] * dz) / (p.ws.y || 1),
      z: (m[2] * dx + m[5] * dy + m[8] * dz) / (p.ws.z || 1),
    };
  }
  c.parent = p;
  c.vel.x = 0; c.vel.y = 0; c.vel.z = 0;
  place(c);
}
export function detach(c) {
  if (!c || !c.parent) return;
  refresh(c, 0);
  c.parent = null;
  place(c);
}
/** 生成时的公共初始化：层级字段、子实体的相对变换、静止缩放。 */
export function initEnt(E, desc, parent, kid) {
  E.parent = null; E.off = { x: 0, y: 0, z: 0 };
  E.wm = null; E.we = { x: 0, y: 0, z: 0 }; E.ws = { x: 1, y: 1, z: 1 }; E.stamp = 0;
  E.refs = {}; E.tint = null; E.tintOn = null; E.adefs = desc.anims ?? null; E.an = null;
  if (kid) {
    E.parent = parent;
    E.off = { x: kid.at[0], y: kid.at[1], z: kid.at[2] };
    if (kid.rot) E.rot = { x: kid.rot[0], y: kid.rot[1], z: kid.rot[2] };
    if (kid.scale) E.scl = { x: kid.scale[0], y: kid.scale[1], z: kid.scale[2] };
  }
  E.s0 = { x: E.scl.x, y: E.scl.y, z: E.scl.z };
  place(E);
}
`;

export const RJ_ANIM = `
// ===== 关键帧动画 =====
// position / rotation 轨道按增量叠加到实体上（挂接的子实体叠加到 off）：不会把正在移动的实体拉回原点；
// scale 是出生时缩放的倍数；color 直接替换显示颜色。
function sample(tr, ts, smooth) {
  const t = tr.t, v = tr.v, n = t.length;
  if (ts <= t[0]) return v[0];
  if (ts >= t[n - 1]) return v[n - 1];
  let i = 1;
  while (t[i] < ts) i++;
  let u = (ts - t[i - 1]) / (t[i] - t[i - 1]);
  if (smooth) u = u * u * (3 - 2 * u);
  const a = v[i - 1], b = v[i];
  return [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u];
}
const hex2 = n => Math.round(clamp(n, 0, 255)).toString(16).padStart(2, '0');
function animIndex(E, name) {
  const d = E.adefs;
  if (d) for (let i = 0; i < d.length; i++) if (d[i].name === name) return i;
  return -1;
}
export const anim = {
  play(E, name) {
    const i = E ? animIndex(E, name) : -1;
    if (i < 0) return;
    const a = E.adefs[i], st = E.an[i];
    st.on = true; st.t = 0;
    st.lp = a.position ? a.position.v[0] : null;
    st.lr = a.rotation ? a.rotation.v[0] : null;
  },
  stop(E, name) { const i = E ? animIndex(E, name) : -1; if (i >= 0) E.an[i].on = false; },
  on(E, name) { const i = E ? animIndex(E, name) : -1; return i >= 0 && E.an[i].on; },
};
export function initAnims(E) {
  if (!E.adefs) return;
  E.an = E.adefs.map(() => ({ on: false, t: 0, lp: null, lr: null }));
  for (const a of E.adefs) if (a.auto) anim.play(E, a.name);
}
export function stepAnims(E, dt) {
  const defs = E.adefs;
  if (!defs) return;
  for (let i = 0; i < defs.length; i++) {
    const st = E.an[i];
    if (!st.on) continue;
    const a = defs[i];
    st.t += dt;
    let ts = st.t;
    if (a.mode === 'loop' && a.d > 0) {
      if (ts >= a.d) { ts -= a.d * Math.floor(ts / a.d); st.t = ts; }
    } else if (a.mode === 'pingpong' && a.d > 0) {
      const period = 2 * a.d;
      if (ts >= period) { ts -= period * Math.floor(ts / period); st.t = ts; }
      if (ts > a.d) ts = period - ts;
    } else if (ts >= a.d) { ts = a.d; st.on = false; }
    if (a.position) {
      const v = sample(a.position, ts, a.ease), l = st.lp, to = E.parent ? E.off : E.pos;
      to.x += v[0] - l[0]; to.y += v[1] - l[1]; to.z += v[2] - l[2];
      st.lp = v;
    }
    if (a.rotation) {
      const v = sample(a.rotation, ts, a.ease), l = st.lr;
      E.rot.x += v[0] - l[0]; E.rot.y += v[1] - l[1]; E.rot.z += v[2] - l[2];
      st.lr = v;
    }
    if (a.scale) {
      const v = sample(a.scale, ts, a.ease);
      E.scl.x = E.s0.x * v[0]; E.scl.y = E.s0.y * v[1]; E.scl.z = E.s0.z * v[2];
    }
    if (a.color) {
      const v = sample(a.color, ts, a.ease);
      E.tint = '#' + hex2(v[0]) + hex2(v[1]) + hex2(v[2]);
    }
  }
}
`;

export const RJ_INPUT_CORE = `
// ===== 输入 =====
export const In = {
  held: Object.create(null), pressedKeys: Object.create(null), pad: Object.create(null),
  joy: null, tapF: false, ptr: { x: 0, y: 0 },
  axis2(name) {
    if (name !== 'move') return { x: 0, y: 0 };
    const k = In.held;
    let x = (k.KeyD || k.ArrowRight ? 1 : 0) - (k.KeyA || k.ArrowLeft ? 1 : 0);
    let y = (k.KeyW || k.ArrowUp ? 1 : 0) - (k.KeyS || k.ArrowDown ? 1 : 0);
    if (In.joy) { x += In.joy.x; y += In.joy.y; }
    const l = Math.sqrt(x * x + y * y);
    return l > 1 ? { x: x / l, y: y / l } : { x, y };
  },
  down(name) { return !!In.pad[name] || keyFor(name).some(c => In.held[c]); },
  pressed(name) { return !!In.pressedKeys[name]; },
  pointer() { return In.ptr; },
  tap() { return In.tapF; },
};
const KEYMAP = { jump: ['Space'], action: ['Enter', 'KeyE'], pause: ['Escape', 'KeyP'] };
function keyFor(n) { return KEYMAP[n] ?? []; }
`;

export const RJ_INPUT_DOM = `export function initInput(_In, hooks) {
  const game_keys = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'Space', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']);
  addEventListener('keydown', e => {
    if (e.repeat) { if (game_keys.has(e.code)) e.preventDefault(); return; }
    if (game_keys.has(e.code)) e.preventDefault();
    In.held[e.code] = true;
    for (const [name, codes] of Object.entries(KEYMAP)) {
      if (codes.includes(e.code)) In.pressedKeys[name] = true;
    }
    if (e.code === 'Escape' || e.code === 'KeyP') hooks.onPause && hooks.onPause();
  });
  addEventListener('keyup', e => { delete In.held[e.code]; });
  const release = () => { In.held = Object.create(null); In.joy = null; hooks.onBlur && hooks.onBlur(); };
  addEventListener('blur', release);
  document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
  addEventListener('pointermove', e => { In.ptr = { x: e.clientX / innerWidth * 2 - 1, y: 1 - e.clientY / innerHeight * 2 }; });
  addEventListener('pointerdown', e => {
    if (e.target.closest && e.target.closest('#rjjoy, .rjpad, #rjover, .rjb')) return;
    In.tapF = true;
  });
  // 触屏摇杆
  const joy = document.getElementById('rjjoy');
  if (joy) {
    joy.classList.add('on');
    const knob = joy.querySelector('.knob');
    let pid = null;
    const set = e => {
      const r = joy.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      let dx = (e.clientX - cx) / (r.width / 2), dy = (e.clientY - cy) / (r.height / 2);
      const l = Math.hypot(dx, dy);
      if (l > 1) { dx /= l; dy /= l; }
      In.joy = { x: dx, y: -dy };
      if (knob) { knob.style.left = (34 + dx * 34) + 'px'; knob.style.top = (34 + dy * 34) + 'px'; }
    };
    joy.addEventListener('pointerdown', e => { pid = e.pointerId; joy.setPointerCapture(pid); set(e); });
    joy.addEventListener('pointermove', e => { if (e.pointerId === pid) set(e); });
    const end = e => { if (e.pointerId === pid) { pid = null; In.joy = null; if (knob) { knob.style.left = '34px'; knob.style.top = '34px'; } } };
    for (const ev of ['pointerup', 'pointercancel', 'lostpointercapture']) joy.addEventListener(ev, end);
  }
}
export function mkPad(name, label) {
  const b = document.createElement('button');
  b.className = 'rjpad on';
  b.textContent = label;
  b.style.right = 'calc(24px + env(safe-area-inset-right))';
  b.style.bottom = name === 'jump' ? 'calc(24px + env(safe-area-inset-bottom))' : 'calc(100px + env(safe-area-inset-bottom))';
  const press = e => { e.preventDefault(); In.pressedKeys[name] = true; In.pad[name] = true; };
  const up = () => { delete In.pad[name]; };
  b.addEventListener('pointerdown', press);
  for (const ev of ['pointerup', 'pointercancel', 'lostpointercapture', 'pointerleave']) b.addEventListener(ev, up);
  document.body.appendChild(b);
}
`;

export const RJ_FRAME = `export function afterFrame() { In.pressedKeys = Object.create(null); In.tapF = false; }
`;

export const RJ_UI_DOM = `
// ===== UI 覆盖层 =====
const ANCHOR_POS = {
  topLeft: 0, top: 0, topRight: 0, left: 0, center: 0, right: 0, bottomLeft: 0, bottom: 0, bottomRight: 0,
};
export function buildUI(root, uis, acceptsInput = () => true) {
  for (const item of uis) {
    if (item.k === 'text') {
      const el = document.createElement('div');
      el.className = 'rjt ' + anchorClass(item.at);
      el.style.fontSize = item.size + 'px';
      el.style.color = item.color;
      if (item.align) el.style.textAlign = item.align;
      item._el = el;
      root.appendChild(el);
    } else if (item.k === 'button') {
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'rjb ' + anchorClass(item.at);
      el.textContent = item.text;
      el.addEventListener('click', () => { if (acceptsInput()) item.on(); });
      root.appendChild(el);
    } else if (item.k === 'bar') {
      const wrap = document.createElement('div');
      wrap.className = 'rjbar ' + anchorClass(item.at);
      wrap.style.width = item.width + 'px';
      const fill = document.createElement('div');
      fill.className = 'rjfill';
      fill.style.background = item.color;
      wrap.appendChild(fill);
      item._el = fill;
      root.appendChild(wrap);
    }
  }
}
function anchorClass(at) {
  if (typeof at === 'string') return 'a-' + (ANCHOR_POS[at] !== undefined ? at : 'topLeft');
  return 'a-center';
}
export function tickUI(uis) {
  for (const item of uis) {
    if (item._el && item.k === 'text') item._el.textContent = String(item.get());
    else if (item._el && item.k === 'bar') item._el.style.width = Math.max(0, Math.min(1, item.get() ?? 0)) * 100 + '%';
  }
}
`;

export const RJ_ACT3D = `
// ===== 3D 实体行为 =====
export const act = {
  move(E, v) {
    if ('z' in v) { E.mv.x = v.x; E.mv.y = v.y ?? 0; E.mv.z = v.z; }
    else { E.mv.x = v.x; E.mv.y = 0; E.mv.z = -(v.y ?? 0); }
  },
  moveTo(E, v) {
    if ('z' in v) { E.pos.x = v.x; E.pos.y = v.y ?? 0; E.pos.z = v.z; }
    else { E.pos.x = v.x; E.pos.z = -(v.y ?? 0); }
  },
  impulse(E, v) { E.vel.x += v.x; E.vel.y += v.y ?? 0; E.vel.z += v.z ?? 0; },
  spin(E, v) { E.rotVel = { x: v.x ?? 0, y: v.y ?? 0, z: v.z ?? 0 }; },
  face(E, v) {
    let dx, dz;
    if ('z' in v) { dx = v.x; dz = v.z; } else { dx = v.x; dz = -(v.y ?? 0); }
    if (dx || dz) E.yaw = Math.atan2(dx, dz);
  },
  destroy(e) { if (e) e.dead = true; },
};
`;

export const RJ_MODEL_ANIM = `
// 模型动作请求独立于模型异步加载。重复请求同一动作不会在 update 中逐帧重置。
export const modelAnim = {
  play(E, name, loop = true, speed = 1) {
    if (!E || E.dead || !name || !Number.isFinite(speed) || speed <= 0) return;
    const previous = E.modelRequest;
    if (previous && previous.name === name && previous.loop === loop && previous.speed === speed) return;
    E.modelRequest = { name, loop, speed };
  },
  stop(E) { if (E) { E.modelRequest = null; if (E.modelController) E.modelController.stop(); } },
  on(E, name) { return !!(E && !E.dead && E.modelRequest?.name === name && E.modelController?.playing(name)); },
};
`;

export const RJ_MESH3D = `
// ===== 网格构建 =====
export function buildMesh(desc, MATS, scene, THREE) {
  let obj = null;
  if (desc.mesh) {
    const spec = desc.mesh, p = spec.p ?? {};
    const mat = makeMaterial(MATS[spec.mat] ?? null, THREE);
    let geo = null;
    switch (spec.shape) {
      case 'box': geo = new THREE.BoxGeometry(p.width ?? 1, p.height ?? 1, p.depth ?? 1); break;
      case 'sphere': geo = new THREE.SphereGeometry(p.radius ?? 0.5, 24, 16); break;
      case 'capsule': { const r = p.radius ?? 0.5; geo = new THREE.CapsuleGeometry(r, Math.max(0.01, (p.height ?? 1.8) - 2 * r), 6, 16); break; }
      case 'cylinder': { const rt = p.radiusTop ?? p.radius ?? 0.5, rb2 = p.radiusBottom ?? p.radius ?? 0.5; geo = new THREE.CylinderGeometry(rt, rb2, p.height ?? 1, 24); break; }
      case 'plane': geo = new THREE.PlaneGeometry(p.width ?? 10, p.height ?? 10); geo.rotateX(-Math.PI / 2); break;
      case 'cone': geo = new THREE.ConeGeometry(p.radius ?? 0.5, p.height ?? 1, 24); break;
      case 'torus': geo = new THREE.TorusGeometry(p.radius ?? 0.5, p.tube ?? 0.15, 12, 24); break;
      case 'sprite': {
        const tex = new THREE.TextureLoader().load(p.path);
        const sm = new THREE.SpriteMaterial({ map: tex, transparent: true });
        const sp = new THREE.Sprite(sm);
        sp.scale.set(p.size ?? 1, p.size ?? 1, 1);
        obj = sp;
        break;
      }
      case 'model': {
        obj = new THREE.Group();
        const root = obj;
        import('three/addons/loaders/GLTFLoader.js')
          .then(m => new m.GLTFLoader().load(p.path, g => {
            if (root.userData.rjDisposed) { disposeObject(g.scene); return; }
            root.add(g.scene);
            const mixer = new THREE.AnimationMixer(g.scene);
            root.userData.rjModel = { mixer, clips: g.animations, applied: null, action: null,
              loopRepeat: THREE.LoopRepeat, loopOnce: THREE.LoopOnce };
          }, undefined, error => console.warn('[rj] 模型加载失败', p.path, error)))
          .catch(error => console.warn('[rj] 模型加载失败', p.path, error));
        break;
      }
    }
    if (!obj && geo) {
      // 平面的朝向烘进几何体（水平放置，与碰撞盒一致）：
      // applyTransform 每帧整体重写 rotation，写在 obj.rotation 上的初始朝向会被冲掉
      obj = new THREE.Mesh(geo, mat);
      obj.castShadow = spec.shape !== 'plane';
      obj.receiveShadow = true;
    }
  }
  if (!obj) obj = new THREE.Group();
  scene.add(obj);
  return obj;
}
export function stepModel(E, dt) {
  const model = E.obj?.userData?.rjModel;
  if (!model || E.dead) return;
  if (!E.modelController) E.modelController = {
    stop() { model.mixer.stopAllAction(); model.action = null; },
    playing(name) { return model.action?.getClip().name === name && model.action.isRunning(); },
  };
  const request = E.modelRequest ?? null;
  if (model.applied !== request) {
    E.modelController.stop();
    model.applied = request;
    if (request) {
      const clip = model.clips.find(c => c.name === request.name);
      if (clip) {
        const action = model.mixer.clipAction(clip);
        action.reset().setLoop(request.loop ? model.loopRepeat : model.loopOnce, request.loop ? Infinity : 1);
        action.clampWhenFinished = !request.loop;
        action.setEffectiveTimeScale(request.speed).play();
        model.action = action;
      } else console.warn('[rj] 模型缺少动作', request.name);
    }
  }
  model.mixer.update(dt);
}
function disposeObject(root) {
  const geometries = new Set(), materials = new Set(), textures = new Set(), skeletons = new Set();
  root.traverse(object => {
    if (object.geometry) geometries.add(object.geometry);
    if (object.skeleton) skeletons.add(object.skeleton);
    for (const material of Array.isArray(object.material) ? object.material : object.material ? [object.material] : []) {
      materials.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
    }
  });
  for (const texture of textures) texture.dispose();
  for (const material of materials) material.dispose();
  for (const geometry of geometries) geometry.dispose();
  for (const skeleton of skeletons) skeleton.dispose();
}
export function disposeModel(E) {
  const root = E.obj;
  if (!root) return;
  root.userData.rjDisposed = true;
  const model = root.userData.rjModel;
  if (model) { model.mixer.stopAllAction(); model.mixer.uncacheRoot(model.mixer.getRoot()); }
  disposeObject(root);
  E.modelRequest = null; E.modelController = null;
}
function makeMaterial(m, THREE) {
  if (!m) return new THREE.MeshStandardMaterial({ color: '#8fa4c8' });
  const params = {
    color: m.color ?? '#ffffff',
    metalness: m.metallic ?? 0,
    roughness: m.roughness ?? 0.8,
  };
  const mat = new THREE.MeshStandardMaterial(params);
  if (m.emission) { mat.emissive = new THREE.Color(m.emissiveColor ?? m.color); mat.emissiveIntensity = m.emission; }
  if (m.opacity !== undefined && m.opacity < 1) { mat.transparent = true; mat.opacity = m.opacity; }
  if (m.texture) { mat.map = new THREE.TextureLoader().load(m.texture); }
  return mat;
}
export function applyTransform(E) {
  if (!E.obj) return;
  E.obj.position.set(E.pos.x, E.pos.y, E.pos.z);
  E.obj.rotation.set(E.we.x, E.we.y, E.we.z);
  E.obj.scale.set(E.ws.x, E.ws.y, E.ws.z);
  if (E.tint !== E.tintOn) {
    E.tintOn = E.tint;
    if (E.tint && E.obj.material && E.obj.material.color) E.obj.material.color.set(E.tint);
  }
}
`;

export const RJ_PHYS3D = `
// ===== 物理与接触 =====
const GRAVITY = 9.8;
function overlap(a, b) {
  return Math.abs(a.pos.x - b.pos.x) < a.col.x + b.col.x
    && Math.abs(a.pos.y - b.pos.y) < a.col.y + b.col.y
    && Math.abs(a.pos.z - b.pos.z) < a.col.z + b.col.z;
}
function resolveAxis(e, o, ax, dir) {
  const pen = e.col[ax] + o.col[ax] - Math.abs(e.pos[ax] - o.pos[ax]);
  if (pen > 0) e.pos[ax] -= pen * dir;
}
function blocks(e, o) { return o !== e && o.alive && o.col && !o.trigger && !e.trigger && !o.parent && !sameTree(e, o); }
export function stepPhysics(G, dt, fire) {
  const ents = G.ents;
  for (const e of ents) {
    if (!e.alive) continue;
    e.grounded = false;
    // 挂接中的实体由父实体带着走，不做物理积分
    if (e.parent) { e.vel.x = 0; e.vel.y = 0; e.vel.z = 0; e.mv.x = 0; e.mv.y = 0; e.mv.z = 0; continue; }
    if (e.rb && !e.rb.kinematic) e.vel.y -= GRAVITY * (e.rb.gravity ?? 1) * dt;
    const vx = e.vel.x + e.mv.x, vy = e.vel.y + e.mv.y, vz = e.vel.z + e.mv.z;
    if (e.col) {
      e.pos.x += vx * dt;
      for (const o of ents) if (blocks(e, o) && overlap(e, o)) resolveAxis(e, o, 'x', vx >= 0 ? 1 : -1);
      e.pos.z += vz * dt;
      for (const o of ents) if (blocks(e, o) && overlap(e, o)) resolveAxis(e, o, 'z', vz >= 0 ? 1 : -1);
      e.pos.y += vy * dt;
      for (const o of ents) if (blocks(e, o) && overlap(e, o)) {
        if (vy <= 0 && e.pos.y >= o.pos.y) { const pen = e.col.y + o.col.y - Math.abs(e.pos.y - o.pos.y); e.pos.y += pen; e.vel.y = 0; e.grounded = true; }
        else { resolveAxis(e, o, 'y', vy >= 0 ? 1 : -1); if (vy > 0) e.vel.y = Math.min(e.vel.y, 0); }
      }
    } else {
      e.pos.x += vx * dt; e.pos.y += vy * dt; e.pos.z += vz * dt;
    }
    e.mv.x = 0; e.mv.y = 0; e.mv.z = 0;
    if (e.pos.y < -80) {
      G.onFall?.(e.type, e.pos.y);
      e.dead = true;
    }
  }
  syncTree(G);
  for (let i = 0; i < ents.length; i++) {
    const a = ents[i];
    if (!a.alive || !a.col) continue;
    for (let j = i + 1; j < ents.length; j++) {
      const b = ents[j];
      if (!b.alive || !b.col || sameTree(a, b)) continue;
      const key = a.id + '|' + b.id;
      const hit = overlap(a, b);
      const was = G.contacts.get(key);
      if (hit && !was) { G.contacts.set(key, true); fire(a, b); fire(b, a); }
      else if (!hit && was) G.contacts.delete(key);
    }
  }
}
`;

export const RJ_ACT2D = `
// ===== 2D 实体行为 =====
export const act = {
  move(E, v) { E.mv.x = v.x; E.mv.y = v.y ?? (v.z ?? 0); },
  moveTo(E, v) { E.pos.x = v.x; E.pos.y = v.y ?? (v.z ?? 0); },
  impulse(E, v) { E.vel.x += v.x; E.vel.y += v.y ?? (v.z ?? 0); },
  spin(E, v) { E.rotVel = { x: 0, y: 0, z: v.z ?? v.x ?? 0 }; },
  face(E, v) { if (v.x || v.y) E.rot.z = Math.atan2(v.y, v.x) * 180 / Math.PI; },
  destroy(e) { if (e) e.dead = true; },
};
`;

export const RJ_DRAW2D = `
// ===== 2D 绘制 =====
export function drawEnt(ctx, e, MATS, scale, ox, oy) {
  const m = MATS[e.draw.mat] ?? null;
  const color = e.tint || (m && m.color) || '#8fa4c8';
  const x = ox + e.pos.x * scale, y = oy - e.pos.y * scale;
  const p = e.draw.p ?? {};
  ctx.save();
  ctx.translate(x, y);
  if (e.we.z) ctx.rotate(-e.we.z);
  ctx.fillStyle = color;
  if (m && m.opacity !== undefined && m.opacity < 1) ctx.globalAlpha = m.opacity;
  if (e.draw.shape === 'sphere') {
    // 圆按 x 方向的缩放放大，与碰撞盒一致
    const r = (p.radius ?? 0.5) * e.ws.x * scale;
    ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  } else if (e.draw.shape === 'sprite') {
    if (!e._img) { e._img = new Image(); e._img.src = p.path; }
    if (e._img.complete) {
      const sw = (p.size ?? 1) * e.ws.x * scale, sh = (p.size ?? 1) * e.ws.y * scale;
      ctx.drawImage(e._img, -sw / 2, -sh / 2, sw, sh);
    }
  } else {
    const w = (p.width ?? (p.radius ?? 0.5) * 2) * e.ws.x * scale;
    const h = (p.height ?? (p.radius ?? 0.5) * 2) * e.ws.y * scale;
    ctx.fillRect(-w / 2, -h / 2, w, h);
  }
  ctx.restore();
}
`;

export const RJ_PHYS2D = `
// ===== 物理与接触（无重力，xy 平面） =====
function overlap(a, b) {
  return Math.abs(a.pos.x - b.pos.x) < a.col.x + b.col.x
    && Math.abs(a.pos.y - b.pos.y) < a.col.y + b.col.y;
}
export function stepPhysics2d(G, dt, fire) {
  const ents = G.ents;
  for (const e of ents) {
    if (!e.alive) continue;
    // 挂接中的实体由父实体带着走，不做物理积分
    if (e.parent) { e.vel.x = 0; e.vel.y = 0; e.mv.x = 0; e.mv.y = 0; continue; }
    e.pos.x += (e.vel.x + e.mv.x) * dt;
    e.pos.y += (e.vel.y + e.mv.y) * dt;
    const damp = Math.exp(-4 * dt);
    e.vel.x *= damp; e.vel.y *= damp;
    if (e.col) {
      for (const o of ents) {
        if (o === e || !o.alive || !o.col || o.trigger || e.trigger || o.parent || sameTree(e, o)) continue;
        if (!overlap(e, o)) continue;
        const px = e.col.x + o.col.x - Math.abs(e.pos.x - o.pos.x);
        const py = e.col.y + o.col.y - Math.abs(e.pos.y - o.pos.y);
        if (px < py) e.pos.x += px * (e.pos.x >= o.pos.x ? 1 : -1);
        else e.pos.y += py * (e.pos.y >= o.pos.y ? 1 : -1);
      }
    }
    e.mv.x = 0; e.mv.y = 0;
  }
  syncTree(G);
  for (let i = 0; i < ents.length; i++) {
    const a = ents[i];
    if (!a.alive || !a.col) continue;
    for (let j = i + 1; j < ents.length; j++) {
      const b = ents[j];
      if (!b.alive || !b.col || sameTree(a, b)) continue;
      const key = a.id + '|' + b.id;
      const hit = overlap(a, b);
      const was = G.contacts.get(key);
      if (hit && !was) { G.contacts.set(key, true); fire(a, b); fire(b, a); }
      else if (!hit && was) G.contacts.delete(key);
    }
  }
}
`;

// Web：公共助手 + DOM + 维度实现（与拆分前的 rj.js 逐字节一致）
export const RJ_HELPERS = RJ_NUM + RJ_TREE + RJ_ANIM + RJ_MODEL_ANIM + RJ_INPUT_CORE + RJ_INPUT_DOM + RJ_FRAME + RJ_UI_DOM;
export const RJ3D = RJ_HELPERS + RJ_ACT3D + RJ_MESH3D + RJ_PHYS3D;
export const RJ2D = RJ_HELPERS + RJ_ACT2D + RJ_DRAW2D + RJ_PHYS2D;

// Cocos：纯逻辑段 + 维度实现（宿主绑定由 cocos_rt.ts 提供）
export const RJ_CORE_3D = RJ_NUM + RJ_TREE + RJ_ANIM + RJ_MODEL_ANIM + RJ_INPUT_CORE + RJ_FRAME + RJ_ACT3D + RJ_PHYS3D;
export const RJ_CORE_2D = RJ_NUM + RJ_TREE + RJ_ANIM + RJ_MODEL_ANIM + RJ_INPUT_CORE + RJ_FRAME + RJ_ACT2D + RJ_PHYS2D;
