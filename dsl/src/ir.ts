// 规范化 IR：各后端共享的中间表示。
// 约定：右手系、Y 向上、米、角度制；scatter 在编译期确定性展开（实体名做种子），
// 保证同一 .rj 在所有引擎里生成完全一致的初始布局。
import type { Decl, EntityItem, Expr, Handler, Param, Stmt } from "./ast.ts";
import type { Diagnostic, Pos } from "./diag.ts";
import { diag, warn } from "./diag.ts";
import type { EntityInfo, FnInfo, Program } from "./check.ts";

export type IrMaterial = {
  name: string; color: string; metallic: number; roughness: number;
  emission: number; emissiveColor?: string; opacity: number; texture?: string;
};

export type IrShape = { shape: string; p: Record<string, number | string> };

export type IrProp = { name: string; type: string; init: Expr };

type V3 = [number, number, number];

// 关键帧轨道：t 升序，v 与 t 等长（颜色为 0–255 的 RGB）
export type IrTrack = { t: number[]; v: V3[] };
export type IrAnim = {
  name: string; mode: "once" | "loop" | "pingpong"; auto: boolean; ease: boolean; d: number;
  position?: IrTrack; rotation?: IrTrack; scale?: IrTrack; color?: IrTrack;
};
// 子实体：at/rot/scale 相对父实体；rot/scale 写了就覆盖子类型自己的 rotate/scale
export type IrChild = { type: string; name?: string; at: V3; rot?: V3; scale?: V3 };

export type IrEntity = {
  name: string; prefab: boolean;
  pos?: Pos;                       // entity/prefab 声明位置（source map 用）
  mesh?: { shape: IrShape; material?: string };
  collider?: { shape: IrShape | null; trigger: boolean };
  rigidbody?: { mass: number; kinematic: boolean; freezeRotation: boolean; gravity: number };
  props: IrProp[];
  at?: Expr; rotate?: Expr; scale?: Expr;
  handlers: Handler[];
  audio?: { path: string; loop: boolean; volume?: Expr };
  tags: string[];
  children: IrChild[];
  anims: IrAnim[];
};

export type IrInstance = { type: string; at?: Expr; pos?: [number, number, number]; source: string; declPos?: Pos };

export type IrCamera =
  | { mode: "follow"; target: string; height: number; distance: number; lerp: number; ahead: number }
  | { mode: "fixed"; at: [number, number, number]; look: [number, number, number]; fov: number };

export type IrLight =
  | { kind: "ambient"; intensity: number; color: string }
  | { kind: "sun"; dir: [number, number, number]; intensity: number; color: string; shadow: boolean }
  | { kind: "point"; at: [number, number, number]; intensity: number; color: string; range: number };

export type IrUiItem =
  | { kind: "text"; text: string; parts: (string | Expr)[]; at: string | [number, number]; size: number; color: string; align: string; pos?: Pos }
  | { kind: "button"; text: string; at: string | [number, number]; body: Stmt[]; pos?: Pos }
  | { kind: "bar"; bind: Expr; at: string | [number, number]; width: number; color: string; pos?: Pos };

export type IrAudio = { name: string; path: string; volume: number; loop: boolean };

export type Ir = {
  name: string;
  dimension: "2d" | "3d";
  materials: IrMaterial[];
  states: IrProp[];
  entityTypes: IrEntity[];
  instances: IrInstance[];
  camera: IrCamera;
  lights: IrLight[];
  sky: { color: string; fog: number };
  ui: IrUiItem[];
  whens: { cond: Expr; body: Stmt[]; pos: Pos }[];
  fns: FnInfo[];
  audios: IrAudio[];
  native: string[];   // extern 函数名
  observesModelPlayback: boolean;
};

export function constNum(e: Expr | undefined): number | undefined {
  if (!e) return undefined;
  switch (e.kind) {
    case "num": return e.value;
    case "unary": {
      const v = constNum(e.arg);
      return v === undefined ? undefined : e.op === "-" ? -v : v;
    }
    case "binary": {
      const l = constNum(e.left), r = constNum(e.right);
      if (l === undefined || r === undefined) return undefined;
      switch (e.op) {
        case "+": return l + r;
        case "-": return l - r;
        case "*": return l * r;
        case "/": return r === 0 ? undefined : l / r;
        case "%": return r === 0 ? undefined : l % r;
        default: return undefined;
      }
    }
    default: return undefined;
  }
}

export function constVec(e: Expr | undefined): [number, number, number] | undefined {
  if (!e) return undefined;
  if (e.kind === "vec") {
    const items = e.items.map(constNum);
    if (items.some(v => v === undefined)) return undefined;
    const v = items as number[];
    return [v[0] ?? 0, v[1] ?? 0, v[2] ?? 0];
  }
  if (e.kind === "call" && e.callee.kind === "ident" && (e.callee.name === "vec3" || e.callee.name === "vec2")) {
    const items = e.args.map(constNum);
    if (items.some(v => v === undefined)) return undefined;
    const v = items as number[];
    return [v[0] ?? 0, v[1] ?? 0, v[2] ?? 0];
  }
  const n = constNum(e);
  return n === undefined ? undefined : [n, n, n];
}

export function constColor(e: Expr | undefined): string | undefined {
  if (!e) return undefined;
  if (e.kind === "color") return e.value;
  if (e.kind === "str") return e.value;
  if (e.kind === "vec") {
    const v = constVec(e);
    if (!v) return undefined;
    const c = (n: number) => Math.round(Math.max(0, Math.min(1, n)) * 255).toString(16).padStart(2, "0");
    return "#" + c(v[0]) + c(v[1]) + c(v[2]);
  }
  if (e.kind === "call" && e.callee.kind === "ident" && e.callee.name === "rgb") {
    const v = e.args.map(constNum);
    if (v.some(n => n === undefined)) return undefined;
    const c = (n: number) => Math.round(Math.max(0, Math.min(1, n!)) * 255).toString(16).padStart(2, "0");
    return "#" + c(v[0]!) + c(v[1]!) + c(v[2]!);
  }
  return undefined;
}

function paramNum(params: Param[], name: string, fallback: number): number {
  const p = params.find(p => p.name === name);
  if (!p) return fallback;
  return constNum(p.value) ?? fallback;
}

/** 布尔常量：.rj 里 true/false 解析成标识符，.rj.ts 里是布尔字面量，两种都要认。 */
export function constBool(e: Expr | undefined): boolean | undefined {
  if (e?.kind === "bool") return e.value;
  if (e?.kind === "ident" && (e.name === "true" || e.name === "false")) return e.name === "true";
  return undefined;
}

function paramBool(params: Param[], name: string, fallback = false): boolean {
  const p = params.find(p => p.name === name);
  if (!p) return fallback;
  return constBool(p.value) ?? constNum(p.value) !== 0;
}

function paramStr(params: Param[], name: string): string | undefined {
  const p = params.find(p => p.name === name);
  if (p && p.value.kind === "str") return p.value.value;
  return undefined;
}

const POSITIONAL: Record<string, string[]> = {
  box: ["width", "height", "depth"], sphere: ["radius"], capsule: ["radius", "height"],
  cylinder: ["radius", "height"], plane: ["width", "height"], cone: ["radius", "height"],
  torus: ["radius", "tube"], model: ["path"], sprite: ["path", "size"],
};

function normShape(shape: { shape: string; params: Param[] } | undefined, diags: Diagnostic[]): IrShape | undefined {
  if (!shape) return undefined;
  const order = POSITIONAL[shape.shape] ?? [];
  const p: Record<string, number | string> = {};
  let positional = 0;
  for (const param of shape.params) {
    const name = param.name || order[positional++] || `arg${positional}`;
    const str = paramStr([{ name, value: param.value, pos: param.pos }], name);
    if (str !== undefined) { p[name] = str; continue; }
    const n = constNum(param.value);
    p[name] = n ?? 0;
    if (n === undefined && constBool(param.value) === undefined) {
      diags.push(warn("RJD3013", `${shape.shape} 参数 ${name} 不是常量，按 0 处理`, param.pos));
    }
  }
  // size 简写展开
  if ("size" in p) {
    for (const k of order.slice(0, shape.shape === "box" ? 3 : 2)) if (!(k in p)) p[k] = p["size"]!;
    delete p["size"];
  }
  const defaults: Record<string, Record<string, number | string>> = {
    box: { width: 1, height: 1, depth: 1 }, sphere: { radius: 0.5 },
    capsule: { radius: 0.5, height: 1.8 }, cylinder: { radius: 0.5, height: 1 },
    plane: { width: 10, height: 10 }, cone: { radius: 0.5, height: 1 },
    torus: { radius: 0.5, tube: 0.15 }, model: { path: "" }, sprite: { path: "", size: 1 },
  };
  return { shape: shape.shape, p: { ...defaults[shape.shape], ...p } };
}

function normMaterial(m: Extract<Decl, { kind: "material" }>): IrMaterial {
  const out: IrMaterial = { name: m.name, color: "#ffffff", metallic: 0, roughness: 0.8, emission: 0, opacity: 1 };
  for (const p of m.props) {
    switch (p.name) {
      case "color": out.color = constColor(p.value) ?? out.color; break;
      case "emissiveColor": { const c = constColor(p.value); if (c !== undefined) out.emissiveColor = c; break; }
      case "metallic": out.metallic = constNum(p.value) ?? 0; break;
      case "roughness": out.roughness = constNum(p.value) ?? 0.8; break;
      case "emission": out.emission = constNum(p.value) ?? 0; break;
      case "opacity": out.opacity = constNum(p.value) ?? 1; break;
      case "texture": if (p.value.kind === "str") out.texture = p.value.value; break;
    }
  }
  return out;
}

// mulberry32：确定性散点
function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hashName(s: string): number {
  let h = 0x811c9dc5;
  for (const ch of s) { h ^= ch.codePointAt(0)!; h = Math.imul(h, 0x01000193); }
  return h >>> 0;
}

/** 常量数值元组：数字 → [n]，(x, y) → [x, y]，(x, y, z) / vec3(…) → [x, y, z]。 */
function constTuple(e: Expr): number[] | undefined {
  const items = e.kind === "vec" ? e.items
    : e.kind === "call" && e.callee.kind === "ident" && (e.callee.name === "vec2" || e.callee.name === "vec3") ? e.args
    : undefined;
  if (!items) {
    const n = constNum(e);
    return n === undefined ? undefined : [n];
  }
  const values = items.map(constNum);
  if (values.some(v => v === undefined)) return undefined;
  const v = values as number[];
  // vec3(n) 是三个分量都取 n
  return e.kind === "call" && e.callee.kind === "ident" && e.callee.name === "vec3" && v.length === 1 ? [v[0]!, v[0]!, v[0]!] : v;
}

export function hexRgb(color: string): V3 {
  let h = color.replace("#", "");
  if (h.length === 3) h = [...h].map(c => c + c).join("");
  const n = parseInt(h, 16);
  return Number.isFinite(n) ? [(n >> 16) & 255, (n >> 8) & 255, n & 255] : [255, 255, 255];
}

/** 变换量的规范形：三个分量齐全。失败时报 RJD3017 并返回 undefined。 */
function transformValue(kind: "position" | "rotation" | "scale", e: Expr, dim: "2d" | "3d", what: string, diags: Diagnostic[]): V3 | undefined {
  const t = constTuple(e);
  if (!t) {
    diags.push(diag("RJD3017", `${what} 需要常量`, e.pos, "写成数字或 (x, y, z) 字面量，不能引用 state/prop"));
    return undefined;
  }
  const bad = (hint: string) => { diags.push(diag("RJD3017", `${what} 的分量个数不对`, e.pos, hint)); return undefined; };
  if (kind === "position") {
    if (t.length === 3) return [t[0]!, t[1]!, t[2]!];
    if (t.length === 2 && dim === "2d") return [t[0]!, t[1]!, 0];
    return bad(dim === "3d" ? "3d 写成 (x, y, z)" : "写成 (x, y)");
  }
  if (kind === "rotation") {
    if (t.length === 3) return [t[0]!, t[1]!, t[2]!];
    if (t.length === 1 && dim === "2d") return [0, 0, t[0]!];
    return bad(dim === "3d" ? "3d 写成 (x, y, z) 角度" : "2d 写一个角度，或 (0, 0, 角度)");
  }
  if (t.length === 1) return [t[0]!, t[0]!, t[0]!];
  if (t.length === 2) return [t[0]!, t[1]!, 1];
  return [t[0]!, t[1]!, t[2]!];
}

function normAnims(e: EntityInfo, dim: "2d" | "3d", diags: Diagnostic[]): IrAnim[] {
  return e.anims.map(a => {
    const mode = a.flags.includes("loop") ? "loop" : a.flags.includes("pingpong") ? "pingpong" : "once";
    const out: IrAnim = { name: a.name, mode, auto: a.flags.includes("auto"), ease: a.flags.includes("ease"), d: 0 };
    // 轨道按固定顺序写出：两个后端与两种语法生成的序列一致，才能逐字节比对
    const tracks: Partial<Record<"position" | "rotation" | "scale" | "color", IrTrack>> = {};
    const keys: { time: number; key: typeof a.keys[number] }[] = [];
    for (const key of a.keys) {
      const time = constNum(key.time);
      if (time === undefined || time < 0) {
        diags.push(diag("RJD3017", "关键帧时间需要非负常量（秒）", key.time.pos));
        continue;
      }
      if (keys.some(k => k.time === time)) {
        diags.push(diag("RJD3017", `动画 ${a.name} 有两个 ${time} 秒的关键帧`, key.pos, "同一时刻的轨道写进同一个 key"));
        continue;
      }
      keys.push({ time, key });
    }
    keys.sort((x, y) => x.time - y.time);
    for (const { time, key } of keys) {
      out.d = Math.max(out.d, time);
      for (const tr of key.tracks) {
        const what = `${a.name} 的 ${tr.name} 轨道`;
        let v: V3 | undefined;
        if (tr.name === "color") {
          const c = constColor(tr.value);
          if (c === undefined) diags.push(diag("RJD3017", `${what} 需要常量颜色`, tr.value.pos, "写成 #rrggbb"));
          else v = hexRgb(c);
        } else {
          v = transformValue(tr.name as "position" | "rotation" | "scale", tr.value, dim, what, diags);
        }
        if (!v) continue;
        const track = (tracks[tr.name as "position" | "rotation" | "scale" | "color"] ??= { t: [], v: [] });
        track.t.push(time);
        track.v.push(v);
      }
    }
    if (tracks.position) out.position = tracks.position;
    if (tracks.rotation) out.rotation = tracks.rotation;
    if (tracks.scale) out.scale = tracks.scale;
    if (tracks.color) out.color = tracks.color;
    return out;
  });
}

function normChildren(e: EntityInfo, dim: "2d" | "3d", diags: Diagnostic[]): IrChild[] {
  return e.children.map(c => {
    const out: IrChild = c.name ? { type: c.entity, name: c.name, at: [0, 0, 0] as V3 } : { type: c.entity, at: [0, 0, 0] as V3 };
    for (const o of c.options) {
      const what = `child ${c.entity} 的 ${o.name}`;
      if (o.name === "at") out.at = transformValue("position", o.value, dim, what, diags) ?? out.at;
      else if (o.name === "rotate") { const v = transformValue("rotation", o.value, dim, what, diags); if (v) out.rot = v; }
      else { const v = transformValue("scale", o.value, dim, what, diags); if (v) out.scale = v; }
    }
    return out;
  });
}

// repeat 展开出的实例数上限：写错区间时给出诊断，而不是生成一个巨大的工程
const REPEAT_LIMIT = 5000;

/** 把表达式里的 repeat 循环变量换成整数字面量；不含循环变量的子树保持原对象（类型信息仍然有效）。 */
function substitute(e: Expr, env: Map<string, number>, types?: Map<Expr, string>): Expr {
  if (!env.size) return e;
  const keep = <T extends Expr>(next: T): T => {
    const t = types?.get(e);
    if (t !== undefined) types!.set(next, t);
    return next;
  };
  switch (e.kind) {
    case "ident": {
      const v = env.get(e.name);
      if (v === undefined) return e;
      const lit: Expr = { kind: "num", value: v, pos: e.pos };
      types?.set(lit, "int");
      return lit;
    }
    case "vec": {
      const items = e.items.map(i => substitute(i, env, types));
      return items.every((x, i) => x === e.items[i]) ? e : keep({ ...e, items });
    }
    case "unary": {
      const arg = substitute(e.arg, env, types);
      return arg === e.arg ? e : keep({ ...e, arg });
    }
    case "binary": {
      const left = substitute(e.left, env, types), right = substitute(e.right, env, types);
      return left === e.left && right === e.right ? e : keep({ ...e, left, right });
    }
    case "member": {
      const obj = substitute(e.obj, env, types);
      return obj === e.obj ? e : keep({ ...e, obj });
    }
    case "call": {
      const args = e.args.map(a => substitute(a, env, types));
      return args.every((x, i) => x === e.args[i]) ? e : keep({ ...e, args });
    }
    default: return e;
  }
}

export function buildIr(program: Program, diagnostics: Diagnostic[], types?: Map<Expr, string>): Ir | undefined {
  if (!program.game) return undefined;
  const dim = program.game.dimension;

  const materials = [...program.materials.values()].map(normMaterial);

  const entityTypes: IrEntity[] = [...program.entities.values()].map(e => {
    const ir: IrEntity = {
      name: e.name, prefab: e.isPrefab, pos: e.decl.pos,
      props: e.props.size ? [...e.props.values()].map(p => ({ name: p.name, type: p.type, init: p.init })) : [],
      handlers: e.handlers, tags: [...e.tags],
      children: normChildren(e, dim, diagnostics), anims: normAnims(e, dim, diagnostics),
    };
    if (e.mesh) {
      const shape = normShape(e.mesh.shape, diagnostics);
      if (shape) ir.mesh = { shape, ...(e.mesh.material ? { material: e.mesh.material } : {}) };
    }
    if (e.collider) {
      ir.collider = { shape: normShape(e.collider.shape ?? undefined, diagnostics) ?? null, trigger: e.collider.trigger };
    } else if (ir.mesh) {
      // 无显式 collider 时沿用 mesh 形状（不是 trigger）
      ir.collider = { shape: { ...ir.mesh.shape, p: { ...ir.mesh.shape.p } }, trigger: false };
    }
    if (e.rigidbody) {
      const o = e.rigidbody.options;
      // gravity 可写倍率或 true/false；false 此前被当成缺省值 1，关不掉重力
      const flag = constBool(o.find(p => p.name === "gravity")?.value);
      ir.rigidbody = {
        mass: paramNum(o, "mass", 1), kinematic: paramBool(o, "kinematic"),
        freezeRotation: paramBool(o, "freezeRotation"),
        gravity: flag === undefined ? paramNum(o, "gravity", 1) : flag ? 1 : 0,
      };
    }
    if (e.at) ir.at = e.at;
    if (e.rotate) ir.rotate = e.rotate;
    if (e.scale) ir.scale = e.scale;
    const audio = e.decl.items.find((i): i is Extract<EntityItem, { kind: "audio" }> => i.kind === "audio");
    if (audio) ir.audio = { path: audio.name, loop: audio.loop, ...(audio.volume ? { volume: audio.volume } : {}) };
    return ir;
  });

  const instances: IrInstance[] = [];
  for (const e of entityTypes) {
    // 仅当实体声明里显式写了 at 才自动放置一个实例；其余经 spawn 生成
    if (!e.prefab && e.at) {
      const at = constVec(e.at);
      const declPos = e.at.pos;
      instances.push(at ? { type: e.name, pos: at, source: "entity", declPos }
                      : { type: e.name, at: e.at, source: "entity", declPos });
    }
  }
  let repeated = 0;
  const place = (s: Extract<Decl, { kind: "spawn" | "repeat" }>, env: Map<string, number>, trail: string): void => {
    if (s.kind === "repeat") {
      const from = constNum(substitute(s.from, env, types)), to = constNum(substitute(s.to, env, types));
      if (from === undefined || to === undefined) {
        diagnostics.push(diag("RJD3013", "repeat 的区间需要常量", s.pos, "运行时循环请在处理器里用 for"));
        return;
      }
      // 与 for 一致：两端包含，非整数端点向内取整
      for (let i = Math.ceil(from); i <= Math.floor(to); i++) {
        if (repeated > REPEAT_LIMIT) return;
        const inner = new Map(env).set(s.name, i);
        for (const d of s.body) if (d.kind === "spawn" || d.kind === "repeat") place(d, inner, `${trail}/${i}`);
      }
      return;
    }
    if (env.size && ++repeated > REPEAT_LIMIT) {
      if (repeated === REPEAT_LIMIT + 1) {
        diagnostics.push(diag("RJD3019", `repeat 展开超过 ${REPEAT_LIMIT} 个实例`, s.pos, "缩小区间，或改用处理器里的运行时 spawn"));
      }
      return;
    }
    if (s.scatter) {
      const count = constNum(substitute(s.scatter.count, env, types));
      const area = substitute(s.scatter.area, env, types);
      let box: [number, number, number][] | undefined;
      if (area.kind === "call" && area.callee.kind === "ident" && area.callee.name === "box" && area.args.length === 2) {
        const lo = constVec(area.args[0]), hi = constVec(area.args[1]);
        if (lo && hi) box = [lo, hi];
      }
      if (count === undefined || !box) {
        diagnostics.push(diag("RJD3013", "scatter 需要常量数量与 box(最小角, 最大角) 常量区域", s.pos));
        return;
      }
      // repeat 里的每一轮各用一个种子，否则每轮撒出的位置完全相同
      const rand = rng(hashName(s.entity + trail));
      const avoids = (s.scatter.avoid ?? []).map(a => ({
        entity: a.entity,
        dist: a.dist ? constNum(a.dist) ?? 0 : 1,
      }));
      const placed = Math.max(0, Math.floor(count));
      let made = 0, guard = 0;
      while (made < placed && guard < placed * 40 + 40) {
        guard++;
        const lo = box[0]!, hi = box[1]!;
        const pos: [number, number, number] = [
          lo[0] + rand() * (hi[0] - lo[0]),
          lo[1] + rand() * (hi[1] - lo[1]),
          lo[2] + rand() * (hi[2] - lo[2]),
        ];
        // avoid：与已放置的指定实体保持最小距离（xz 平面）
        const near = avoids.some(av => {
          if (av.dist <= 0) return false;
          return instances.some(inst => {
            if (inst.type !== av.entity || !inst.pos) return false;
            const dx = inst.pos[0] - pos[0], dz = inst.pos[2] - pos[2];
            return Math.hypot(dx, dz) < av.dist;
          });
        });
        if (near) continue;
        made++;
        instances.push({ type: s.entity, pos, source: "scatter", declPos: s.pos });
      }
      if (made < placed) {
        diagnostics.push(warn("RJD3014",
          `scatter 只放下了 ${made}/${placed} 个 ${s.entity}（avoid 约束过紧或区域过小）`, s.pos));
      }
    } else {
      const expr = s.at ? substitute(s.at, env, types) : undefined;
      const at = constVec(expr);
      instances.push(at ? { type: s.entity, pos: at, source: "spawn", declPos: s.pos }
                        : { type: s.entity, ...(expr ? { at: expr } : {}), source: "spawn", declPos: s.pos });
    }
  };
  for (const s of program.spawns) place(s, new Map(), "");
  overlapWarnings(entityTypes, instances, dim, diagnostics);

  let camera: IrCamera;
  const camDecl = program.cameras[0];
  if (program.cameras.length > 1) diagnostics.push(warn("RJD3001", "多个 camera 声明，只使用第一个", program.cameras[1]!.pos));
  if (camDecl?.mode === "follow") {
    camera = {
      mode: "follow", target: camDecl.target ?? "",
      height: paramNum(camDecl.options, "height", 7), distance: paramNum(camDecl.options, "distance", 10),
      lerp: paramNum(camDecl.options, "lerp", 8), ahead: paramNum(camDecl.options, "ahead", 0),
    };
  } else if (camDecl?.mode === "fixed") {
    camera = {
      mode: "fixed", at: constVec(camDecl.at) ?? [0, 8, 12], look: constVec(camDecl.look) ?? [0, 0, 0],
      fov: paramNum(camDecl.options, "fov", 60),
    };
  } else {
    camera = dim === "3d"
      ? { mode: "fixed", at: [0, 8, 12], look: [0, 0, 0], fov: 60 }
      : { mode: "fixed", at: [0, 0, 100], look: [0, 0, 0], fov: 60 };
  }

  let lights: IrLight[];
  if (program.lights.length) {
    lights = program.lights.map(l => {
      const intensity = paramNum(l.params, "intensity", 1);
      const color = constColor(l.params.find(p => p.name === "color")?.value) ?? "#ffffff";
      if (l.light === "sun") {
        return { kind: "sun", dir: constVec(l.params.find(p => p.name === "dir")?.value) ?? [5, 10, 4], intensity, color, shadow: paramBool(l.params, "shadow") };
      }
      if (l.light === "point") {
        return { kind: "point", at: constVec(l.params.find(p => p.name === "at")?.value) ?? [0, 3, 0], intensity, color, range: paramNum(l.params, "range", 20) };
      }
      return { kind: "ambient", intensity, color };
    });
  } else {
    lights = [
      { kind: "ambient", intensity: 0.9, color: "#ffffff" },
      { kind: "sun", dir: [5, 10, 4], intensity: 1.8, color: "#ffffff", shadow: true },
    ];
  }

  const sky = { color: "#10131a", fog: 0 };
  if (program.sky) {
    if (program.sky.color) sky.color = constColor(program.sky.color) ?? sky.color;
    const c = program.sky.params.find(p => p.name === "color");
    if (c) sky.color = constColor(c.value) ?? sky.color;
    const fog = program.sky.params.find(p => p.name === "fog");
    if (fog) sky.fog = constNum(fog.value) ?? 0;
  }

  const ui: IrUiItem[] = [];
  for (const block of program.ui) {
    for (const item of block.items) {
      const at = uiAt(item.at, diagnostics, item.pos);
      if (item.kind === "text") {
        ui.push({
          kind: "text", text: item.text, parts: item.parts ?? [item.text], at,
          size: paramNum(item.options, "size", 18),
          color: constColor(item.options.find(o => o.name === "color")?.value) ?? "#ffffff",
          align: paramStr(item.options, "align") ?? "left",
          pos: item.pos,
        });
      } else if (item.kind === "button") {
        ui.push({ kind: "button", text: item.text, at, body: item.body, pos: item.pos });
      } else {
        ui.push({
          kind: "bar", bind: item.bind, at,
          width: paramNum(item.options, "width", 160),
          color: constColor(item.options.find(o => o.name === "color")?.value) ?? "#5ad1ff",
          pos: item.pos,
        });
      }
    }
  }

  const audios: IrAudio[] = [...program.audios.values()].map(a => ({
    name: a.name, path: a.path,
    volume: paramNum(a.options, "volume", 1), loop: paramBool(a.options, "loop"),
  }));

  return {
    name: program.game.name, dimension: dim,
    materials, states: [...program.states.values()].map(s => ({ name: s.name, type: s.type, init: s.init })),
    entityTypes, instances, camera, lights, sky, ui,
    whens: program.whens.map(w => ({ cond: w.cond, body: w.body, pos: w.pos })),
    fns: [...program.fns.values()],
    audios,
    native: [...program.fns.values()].filter(f => f.extern).map(f => f.name),
    observesModelPlayback: [...(types?.keys() ?? [])].some(expr =>
      expr.kind === "call" && expr.callee.kind === "ident" && expr.callee.name === "modelPlaying"),
  };
}

function uiAt(at: string | Expr | undefined, diags: Diagnostic[], pos: Pos): string | [number, number] {
  if (at === undefined) return "topLeft";
  if (typeof at === "string") return at;
  const v = constVec(at);
  if (v) return [v[0], v[1]];
  diags.push(warn("RJD3013", "ui at 需要锚点名或常量 (x, y)", pos));
  return "topLeft";
}

/** 碰撞体半尺寸，与运行时 halfOf（gen/web.ts）同一公式；参数不是常量时返回 undefined。 */
function colliderHalf(shape: IrShape, scale: V3): V3 | undefined {
  const p = shape.p;
  if (Object.values(p).some(v => typeof v !== "number")) return undefined;
  const n = (key: string, fallback: number) => (p[key] as number | undefined) ?? fallback;
  const [sx, sy, sz] = scale;
  switch (shape.shape) {
    case "sphere": { const r = n("radius", 0.5); return [r * sx, r * sy, r * sz]; }
    case "capsule": { const r = n("radius", 0.5); return [r * sx, n("height", 1.8) / 2 * sy, r * sz]; }
    case "plane": return [n("width", 10) / 2 * sx, 0.05, n("height", 10) / 2 * sz];
    case "cylinder": case "cone": { const r = n("radius", 0.5); return [r * sx, n("height", 1) / 2 * sy, r * sz]; }
    case "torus": { const r = n("radius", 0.5) + n("tube", 0.15); return [r * sx, n("tube", 0.15) * sy, r * sz]; }
    case "model": case "sprite": return undefined;
    default: return [n("width", 1) / 2 * sx, n("height", 1) / 2 * sy, n("depth", 1) / 2 * sz];
  }
}

/**
 * 初始实例中两个实心碰撞体重叠时，运行时第一帧会沿穿透最小的轴把其中一个推开（rjcore 的 stepPhysics）。
 * 真实运行里出现过：省略 collider 的大块装饰地面按网格得到实心碰撞体，把玩家推离金币所在的行。
 * 只检查位置为常量的根实例；为避免刷屏最多报 5 处。
 */
function overlapWarnings(types: IrEntity[], instances: IrInstance[], dim: "2d" | "3d", diags: Diagnostic[]) {
  const byName = new Map(types.map(t => [t.name, t]));
  const solid = instances.flatMap(inst => {
    const t = byName.get(inst.type);
    if (!inst.pos || !t?.collider?.shape || t.collider.trigger) return [];
    const s = constVec(t.scale);
    const half = colliderHalf(t.collider.shape, s ? [s[0], s[1], dim === "2d" ? 1 : s[2]] : [1, 1, 1]);
    return half ? [{ inst, half }] : [];
  });
  const axes = dim === "2d" ? [0, 1] : [0, 1, 2];
  let reported = 0;
  for (let i = 0; i < solid.length && reported < 5; i++) {
    for (let j = i + 1; j < solid.length && reported < 5; j++) {
      const a = solid[i]!, b = solid[j]!;
      if (!axes.every(k => Math.abs(a.inst.pos![k]! - b.inst.pos![k]!) < a.half[k]! + b.half[k]!)) continue;
      reported++;
      const pair = a.inst.type === b.inst.type ? `两个 ${a.inst.type}` : `${a.inst.type} 与 ${b.inst.type}`;
      diags.push(warn("RJD3022", `${pair} 的初始位置重叠，都是实心碰撞体，第一帧会把其中一个推开`, b.inst.declPos ?? a.inst.declPos ?? {},
        "纯装饰的实体写 collider none（只要触发事件写 collider … trigger）；需要互相阻挡就把位置错开"));
    }
  }
}
