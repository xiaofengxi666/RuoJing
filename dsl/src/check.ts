// 名称解析 + 类型检查。诊断码：RJD2xxx 名称/类型，RJD3xxx 引用/语义。
import type { Decl, EntityItem, Expr, Handler, SourceFile, Stmt, } from "./ast.ts";
import type { Diagnostic, Pos } from "./diag.ts";
import { diag, warn } from "./diag.ts";
import { ANIM_FNS, CONSTANTS, ENTITY_MEMBERS, INPUT_NAMES, MATERIAL_PROPS, NAMESPACES, READONLY_MEMBERS, SHAPES, STDLIB } from "./stdlib.ts";
import { lex } from "./lex.ts";
import { parseExprTokens } from "./parse.ts";
import { foreignFunction, foreignName, foreignType, suggestHint } from "./suggest.ts";

// ---------- 类型 ----------

const NUM = new Set(["int", "float"]);
const VEC = new Set(["vec2", "vec3"]);
const BASE_TYPES = new Set(["int", "float", "bool", "string", "vec2", "vec3", "color", "entity", "bounds", "result", "void"]);

export function isEntity(t: string): boolean { return t === "entity" || t.startsWith("entity:"); }
export function isEnum(t: string): boolean { return t.startsWith("enum:"); }
export function entityType(t: string): string { return t.startsWith("entity:") ? t.slice(7) : ""; }

/** target := value 是否成立 */
export function assignable(target: string, value: string): boolean {
  if (target === value || value === "any" || target === "any") return true;
  if (target === "float" && value === "int") return true;
  if (isEntity(target) && isEntity(value)) return true;
  return false;
}

function accepts(spec: string, actual: string): boolean {
  switch (spec) {
    case "any": return true;
    case "num": return NUM.has(actual);
    case "vec": return VEC.has(actual);
    case "entity": return isEntity(actual);
    case "entityType": return actual === "entityType";
    default: return actual === spec || (spec === "float" && actual === "int") || (isEntity(spec) && isEntity(actual));
  }
}

// ---------- 符号模型 ----------

export type PropInfo = { name: string; type: string; init: Expr; pos: Pos };
export type ChildInfo = Extract<EntityItem, { kind: "child" }>;
export type EntityInfo = {
  name: string;
  isPrefab: boolean;
  decl: Extract<Decl, { kind: "entity" | "prefab" }>;
  props: Map<string, PropInfo>;
  mesh?: Extract<EntityItem, { kind: "mesh" }>;
  collider?: Extract<EntityItem, { kind: "collider" }>;
  rigidbody?: Extract<EntityItem, { kind: "rigidbody" }>;
  at?: Expr; rotate?: Expr; scale?: Expr;
  handlers: Handler[];
  tags: Set<string>;
  children: ChildInfo[];
  anims: Extract<EntityItem, { kind: "anim" }>[];
};

export type FnInfo = { name: string; params: { name: string; type: string }[]; ret: string; extern: boolean; decl: Decl };
export type Program = {
  game?: Extract<Decl, { kind: "game" }>;
  materials: Map<string, Extract<Decl, { kind: "material" }>>;
  states: Map<string, PropInfo>;
  entities: Map<string, EntityInfo>;
  fns: Map<string, FnInfo>;
  audios: Map<string, Extract<Decl, { kind: "audio" }>>;
  enums: Map<string, Extract<Decl, { kind: "enum" }>>;
  spawns: Extract<Decl, { kind: "spawn" | "repeat" }>[];   // 按源码顺序；repeat 在 IR 里展开
  cameras: Extract<Decl, { kind: "camera" }>[];
  lights: Extract<Decl, { kind: "light" }>[];
  sky?: Extract<Decl, { kind: "sky" }>;
  ui: Extract<Decl, { kind: "ui" }>[];
  whens: Extract<Decl, { kind: "when" }>[];
};

/** 向量参数允许直接写 2–3 个分量的动作函数：move(1, 0) 等同 move((1, 0))。 */
const VECTOR_SHORTHAND = new Set(["move", "moveTo", "impulse", "spin", "face"]);

const RESERVED = new Set([
  ...Object.keys(STDLIB), ...Object.keys(NAMESPACES), ...Object.keys(CONSTANTS), "entity", "none",
  "let", "if", "else", "for", "return", "break", "continue", "true", "false", "in", "on",
]);

type Binding = { type: string; mutable: boolean };

class Scope {
  private vars: Record<string, Binding>[] = [{}];
  private diags: Diagnostic[];
  constructor(diags: Diagnostic[]) { this.diags = diags; }

  push() { this.vars.push({}); }
  pop() { this.vars.pop(); }

  /** 静默定义（内置符号与已验证过的声明级名字可重复进入作用域，不产生诊断）。 */
  define(name: string, binding: Binding): void {
    this.vars[this.vars.length - 1]![name] = binding;
  }

  /** 用户新名字：做保留字与重复检查。 */
  declare(name: string, binding: Binding, pos: Pos): void {
    const top = this.vars[this.vars.length - 1]!;
    if (RESERVED.has(name)) {
      this.diags.push(diag("RJD2001", `名字 ${name} 与内置符号冲突`, pos, reservedHint(name)));
      top[name] = binding;   // 已报错；照常绑定，避免后续每次使用再报“未定义”
      return;
    }
    if (top[name]) {
      this.diags.push(diag("RJD2002", `重复定义 ${name}`, pos));
      return;
    }
    top[name] = binding;
  }

  /** 当前可见的全部名字（拼写建议用）。 */
  names(): string[] {
    return this.vars.flatMap(v => Object.keys(v));
  }

  lookup(name: string): Binding | undefined {
    for (let i = this.vars.length - 1; i >= 0; i--) {
      const b = this.vars[i]![name];
      if (b) return b;
    }
    return undefined;
  }
}

// ---------- 主检查 ----------

export function checkProgram(files: SourceFile[], types?: Map<Expr, string>): { program: Program; diagnostics: Diagnostic[] } {
  const diags: Diagnostic[] = [];
  const program: Program = {
    materials: new Map(), states: new Map(), entities: new Map(), fns: new Map(),
    audios: new Map(), enums: new Map(), spawns: [], cameras: [], lights: [], ui: [], whens: [],
  };
  const checker = new Checker(program, diags, types);
  checker.collect(files);
  checker.verify();
  return { program, diagnostics: diags };
}

class Checker {
  private program: Program;
  private diags: Diagnostic[];
  private types: Map<Expr, string> | undefined;
  /** 被调用过的用户函数名（未调用的普通函数报 RJD3020）。 */
  private called = new Set<string>();
  constructor(program: Program, diags: Diagnostic[], types?: Map<Expr, string>) {
    this.program = program; this.diags = diags; this.types = types;
  }

  private exprParser = (source: string, file: string): Expr | undefined => {
    // UI 文本插值等小片段：复用词法器 + 单表达式解析
    const errors: Diagnostic[] = [];
    const tokens = lex(source, file, errors);
    this.diags.push(...errors);
    if (errors.length) return undefined;
    return parseExprTokens(tokens, this.diags);
  };

  collect(files: SourceFile[]) {
    const { program, diags } = this;
    for (const file of files) {
      for (const decl of file.decls) {
        switch (decl.kind) {
          case "game":
            if (program.game) diags.push(diag("RJD3001", "重复的 game 声明，只保留第一个", decl.pos));
            else program.game = decl;
            break;
          case "material":
            if (program.materials.has(decl.name)) diags.push(diag("RJD2002", `重复的材质 ${decl.name}`, decl.pos));
            else program.materials.set(decl.name, decl);
            break;
          case "state":
            if (program.states.has(decl.name)) diags.push(diag("RJD2002", `重复的状态 ${decl.name}`, decl.pos));
            else {
              this.checkName(decl.name, decl.pos);
              program.states.set(decl.name, { name: decl.name, type: decl.type?.name ?? "any", init: decl.init, pos: decl.pos });
            }
            break;
          case "entity": case "prefab":
            if (program.entities.has(decl.name) || program.enums.has(decl.name)) diags.push(diag("RJD2002", `重复的实体/预制体 ${decl.name}`, decl.pos));
            else {
              this.checkName(decl.name, decl.pos);
              program.entities.set(decl.name, this.entityInfo(decl));
            }
            break;
          case "enum":
            if (program.enums.has(decl.name) || program.entities.has(decl.name)) diags.push(diag("RJD2002", `重复的名字 ${decl.name}`, decl.pos));
            else {
              this.checkName(decl.name, decl.pos);
              const seen = new Set<string>();
              for (const m of decl.members) {
                if (seen.has(m.name)) diags.push(diag("RJD2002", `枚举 ${decl.name} 的成员 ${m.name} 重复`, m.pos));
                seen.add(m.name);
              }
              program.enums.set(decl.name, decl);
            }
            break;
          case "spawn": case "repeat": program.spawns.push(decl); break;
          case "camera": program.cameras.push(decl); break;
          case "light": program.lights.push(decl); break;
          case "sky":
            if (program.sky) diags.push(diag("RJD3001", "重复的 sky 声明", decl.pos));
            else program.sky = decl;
            break;
          case "ui": program.ui.push(decl); break;
          case "when": program.whens.push(decl); break;
          case "fn": case "extern": {
            const info: FnInfo = {
              name: decl.name, extern: decl.kind === "extern",
              params: decl.params.map(p => ({ name: p.name, type: p.type?.name ?? "any" })),
              ret: decl.ret?.name ?? (decl.kind === "extern" ? "void" : "any"), decl,
            };
            if (program.fns.has(decl.name)) diags.push(diag("RJD2002", `重复的函数 ${decl.name}`, decl.pos));
            else {
              this.checkName(decl.name, decl.pos);
              program.fns.set(decl.name, info);
            }
            break;
          }
          case "audio":
            if (program.audios.has(decl.name)) diags.push(diag("RJD2002", `重复的音频 ${decl.name}`, decl.pos));
            else program.audios.set(decl.name, decl);
            break;
        }
      }
    }
    for (const m of program.materials.values()) this.checkName(m.name, m.pos);
    for (const a of program.audios.values()) this.checkName(a.name, a.pos);
    // __default 占位：state 有类型无初值时按类型补零值（IR 展开前的合法性也在此确认）
    for (const s of program.states.values()) {
      if (s.init.kind === "ident" && s.init.name === "__default") {
        // 枚举类型没写初值：取第一个成员
        const en = program.enums.get(s.type);
        s.init = en
          ? { kind: "member", obj: { kind: "ident", name: en.name, pos: s.pos }, name: en.members[0]!.name, pos: s.pos }
          : s.type === "entity" || program.entities.has(s.type) ? { kind: "ident", name: "none", pos: s.pos }
          : defaultValueExpr(s.type, s.pos);
      }
    }
  }

  private entityInfo(decl: Extract<Decl, { kind: "entity" | "prefab" }>): EntityInfo {
    const info: EntityInfo = {
      name: decl.name, isPrefab: decl.kind === "prefab", decl,
      props: new Map(), handlers: [], tags: new Set(), children: [], anims: [],
    };
    const seenEvents = new Set<string>();
    for (const item of decl.items) {
      switch (item.kind) {
        case "mesh":
          if (info.mesh) this.diags.push(diag("RJD3002", `${decl.name} 有多个 mesh`, item.pos));
          else info.mesh = item;
          break;
        case "collider":
          if (info.collider) this.diags.push(diag("RJD3002", `${decl.name} 有多个 collider`, item.pos));
          else info.collider = item;
          break;
        case "rigidbody":
          if (info.rigidbody) this.diags.push(diag("RJD3002", `${decl.name} 有多个 rigidbody`, item.pos));
          else info.rigidbody = item;
          break;
        case "prop": {
          if (info.props.has(item.name)) this.diags.push(diag("RJD2002", `重复的属性 ${item.name}`, item.pos));
          else {
            this.checkName(item.name, item.pos);
            info.props.set(item.name, { name: item.name, type: item.type?.name ?? "any", init: item.init, pos: item.pos });
          }
          break;
        }
        case "at": info.at = info.at ?? item.value; break;
        case "rotate": info.rotate = info.rotate ?? item.value; break;
        case "scale": info.scale = info.scale ?? item.value; break;
        case "tag": info.tags.add(item.name); break;
        case "audio": break;
        case "child": info.children.push(item); break;
        case "anim":
          if (info.anims.some(a => a.name === item.name)) this.diags.push(diag("RJD2002", `重复的动画 ${item.name}`, item.pos));
          else info.anims.push(item);
          break;
        case "handler": {
          const key = eventKey(item.handler.event);
          if (item.handler.event.kind !== "timer" && item.handler.event.kind !== "input" && seenEvents.has(key)) {
            this.diags.push(diag("RJD3003", `重复的处理器 on ${key}`, item.pos));
          }
          seenEvents.add(key);
          info.handlers.push(item.handler);
          break;
        }
      }
    }
    return info;
  }

  verify() {
    const { program, diags } = this;
    if (!program.game) {
      diags.push(diag("RJD3001", "缺少 game 声明", {}, "第一行写 game 名字 3d（或 2d）"));
    }
    // 材质属性名
    for (const m of program.materials.values()) {
      for (const p of m.props) {
        if (!MATERIAL_PROPS.has(p.name)) {
          diags.push(warn("RJD3004", `未知材质属性 ${p.name}`, p.pos, suggestHint(p.name, MATERIAL_PROPS, "可用：" + [...MATERIAL_PROPS].join("/"))));
        }
      }
    }
    // 声明里写的类型名统一成内部类型：实体名 → entity:名，枚举名 → enum:名
    for (const s of program.states.values()) s.type = this.resolveType(s.type, s.pos);
    // 写了类型的 state：初值也要推导一遍（后端靠推导结果编译枚举成员、向量分量），并核对两者相符
    const typed = [...program.states.values()].filter(s => s.type !== "any");
    const stateScope = this.gameScope();
    for (const s of typed) {
      const t = this.exprType(s.init, stateScope);
      if (!assignable(s.type, t)) {
        diags.push(diag("RJD2100", `状态 ${s.name} 声明为 ${typeLabel(s.type)}，初始值是 ${typeLabel(t)}`, s.pos, conversionHint(s.type, t)));
      }
    }
    for (const f of program.fns.values()) {
      for (const p of f.params) p.type = this.resolveType(p.type, f.decl.pos);
      f.ret = this.resolveType(f.ret, f.decl.pos);
    }
    for (const e of program.entities.values()) {
      for (const p of e.props.values()) p.type = this.resolveType(p.type, p.pos);
    }
    // 先推导所有 prop 类型（other: T 的成员访问依赖），再做实体检查
    for (const e of program.entities.values()) this.inferProps(e);
    this.checkChildren();
    // 类型引用合法性 + 实体成员检查
    for (const e of program.entities.values()) this.checkEntity(e);
    // spawn
    for (const s of program.spawns) this.checkPlacement(s, this.gameScope());
    // camera
    for (const c of program.cameras) {
      if (c.mode === "follow" && c.target) {
        const target = program.entities.get(c.target);
        if (!target) diags.push(diag("RJD2003", `camera follow 的目标 ${c.target} 未定义`, c.pos,
          suggestHint(c.target, program.entities.keys())));
        else if (target.isPrefab) diags.push(diag("RJD3005", `camera follow 的目标 ${c.target} 是 prefab`, c.pos, "prefab 没有实例；改用 entity"));
      }
      if (c.at) this.expectType(this.exprType(c.at, this.gameScope()), "vec3", c.at.pos, "camera 位置");
      if (c.look) this.expectType(this.exprType(c.look, this.gameScope()), "vec3", c.look.pos, "camera 朝向");
    }
    // when：游戏级作用域，条件须 bool
    for (const w of program.whens) {
      const scope = this.gameScope();
      this.expectType(this.exprType(w.cond, scope), "bool", w.cond.pos, "when 条件");
      this.checkStmts(w.body, scope, "any", false);
    }
    // fn 体
    for (const f of program.fns.values()) {
      if (f.extern) continue;
      const decl = f.decl as Extract<Decl, { kind: "fn" }>;
      const scope = this.gameScope();
      decl.params.forEach((p, i) => scope.declare(p.name, { type: f.params[i]!.type, mutable: true }, p.type?.pos ?? decl.pos));
      this.checkStmts(decl.body, scope, f.ret, false);
      if (f.ret !== "any" && f.ret !== "void" && !hasReturn(decl.body)) {
        diags.push(warn("RJD3006", `函数 ${f.name} 声明返回 ${f.ret} 但没有 return`, f.decl.pos));
      }
    }
    // ui
    for (const ui of program.ui) this.checkUi(ui);
    // 普通函数不会自动执行：定义了却没人调用，多半是把每帧逻辑或胜负判断写进了函数
    for (const f of program.fns.values()) {
      if (f.extern || this.called.has(f.name)) continue;
      diags.push(warn("RJD3020", `函数 ${f.name} 没有被调用`, f.decl.pos,
        `普通函数不会自动执行：每帧逻辑写进实体的 on update，胜负写成 when 条件 { end(win, "…") }，或在处理器、按钮里调用 ${f.name}()；用不到就删掉`));
    }
  }

  /** 声明的类型名 → 内部类型；未知类型报错并按 any 继续。 */
  private resolveType(name: string, pos: Pos): string {
    if (name === "any" || BASE_TYPES.has(name) || isEntity(name) || isEnum(name)) return name;
    if (this.program.entities.has(name)) return `entity:${name}`;
    if (this.program.enums.has(name)) return `enum:${name}`;
    this.diags.push(diag("RJD2004", `未知类型 ${name}`, pos, foreignType(name)
      ?? suggestHint(name, [...BASE_TYPES, ...this.program.entities.keys(), ...this.program.enums.keys()],
        "类型：int/float/bool/string/vec2/vec3/color/entity、实体名或枚举名")));
    return "any";
  }

  /** spawn / repeat：repeat 的循环变量是编译期整数，只在它的体内可见。 */
  private checkPlacement(s: Extract<Decl, { kind: "spawn" | "repeat" }>, scope: Scope) {
    const { program, diags } = this;
    if (s.kind === "repeat") {
      this.expectType(this.exprType(s.from, scope), "num", s.from.pos, "repeat 起点");
      this.expectType(this.exprType(s.to, scope), "num", s.to.pos, "repeat 终点");
      scope.push();
      scope.declare(s.name, { type: "int", mutable: false }, s.pos);
      for (const d of s.body) if (d.kind === "spawn" || d.kind === "repeat") this.checkPlacement(d, scope);
      scope.pop();
      return;
    }
    if (!program.entities.has(s.entity)) {
      // 真实运行里出现过：把 material Ground 当成地面实体去 spawn。
      // 示例必须带 collider none：省略 collider 时会按网格生成实心碰撞体，装饰会挡住角色。
      const hint = program.materials.has(s.entity)
        ? `${s.entity} 是 material，spawn 只能生成 entity/prefab。只要背景色就写 sky #颜色；要一块纯装饰的地面，先声明 entity Floor { mesh box { width 20 height 0.5 material ${s.entity} } collider none }，再 spawn Floor 到不和角色重叠的位置`
        : suggestHint(s.entity, program.entities.keys(), "先写 entity/prefab 声明");
      diags.push(diag("RJD2003", `spawn 的目标 ${s.entity} 未定义`, s.pos, hint));
      return;
    }
    if (s.at) this.expectType(this.exprType(s.at, scope), "vec", s.at.pos, "spawn 位置");
    // 实体里写了 at 已自动生成一个实例；在同一位置再 spawn 会多出一个重叠的实例（位置不同时视为有意生成多个）
    const declared = program.entities.get(s.entity)!.at;
    if (s.at && declared && sameExpr(s.at, declared)) {
      diags.push(warn("RJD3021", `${s.entity} 在实体里已写 at，这里又在同一位置 spawn，会生成两个重叠的实例`, s.pos,
        "删掉这条 spawn；实体里的 at 已经生成了一个实例"));
    }
    if (s.scatter) {
      this.expectType(this.exprType(s.scatter.count, scope), "num", s.scatter.count.pos, "scatter 数量");
      this.expectType(this.exprType(s.scatter.area, scope), "bounds", s.scatter.area.pos, "scatter 区域");
    }
  }

  /** child 声明：目标存在、命名不冲突、类型之间不成环（否则生成时无限递归）。 */
  private checkChildren() {
    const { program, diags } = this;
    const dim3 = program.game?.dimension === "3d";
    for (const e of program.entities.values()) {
      const names = new Set<string>();
      for (const c of e.children) {
        if (!program.entities.has(c.entity)) {
          diags.push(diag("RJD2003", `child 的类型 ${c.entity} 未定义`, c.pos, suggestHint(c.entity, this.program.entities.keys(), "先写 entity/prefab 声明")));
        }
        if (c.name) {
          if (e.props.has(c.name) || names.has(c.name)) diags.push(diag("RJD2002", `重复的属性 ${c.name}`, c.pos));
          this.checkName(c.name, c.pos);
          names.add(c.name);
        }
        for (const o of c.options) {
          const t = this.exprType(o.value, this.gameScope());
          if (o.name === "at") this.expectType(t, dim3 ? "vec3" : "vec", o.value.pos, "child 的 at");
          else if (o.name === "rotate") this.expectType(t, "vec3", o.value.pos, "child 的 rotate");
          else if (!NUM.has(t)) this.expectType(t, "vec", o.value.pos, "child 的 scale");
        }
      }
    }
    const state = new Map<string, 1 | 2>();   // 1 访问中，2 已完成
    const visit = (name: string, trail: string[]): void => {
      const e = program.entities.get(name);
      if (!e || state.get(name) === 2) return;
      if (state.get(name) === 1) {
        const loop = [...trail.slice(trail.indexOf(name)), name].join(" → ");
        diags.push(diag("RJD3016", `child 声明成环：${loop}`, e.decl.pos, "子实体不能直接或间接包含自己的父类型"));
        return;
      }
      state.set(name, 1);
      for (const c of e.children) visit(c.entity, [...trail, name]);
      state.set(name, 2);
    };
    for (const name of program.entities.keys()) visit(name, []);
  }

  private checkAnims(e: EntityInfo) {
    const { diags } = this;
    const scope = this.gameScope();
    for (const a of e.anims) {
      if (a.flags.includes("loop") && a.flags.includes("pingpong")) {
        diags.push(diag("RJD3015", `动画 ${a.name} 不能同时是 loop 和 pingpong`, a.pos));
      }
      if (!a.keys.length) diags.push(diag("RJD3015", `动画 ${a.name} 没有关键帧`, a.pos, "写为 key 0 { … } key 1 { … }"));
      for (const k of a.keys) {
        this.expectType(this.exprType(k.time, scope), "num", k.time.pos, "关键帧时间");
        const seen = new Set<string>();
        for (const tr of k.tracks) {
          if (seen.has(tr.name)) diags.push(diag("RJD3015", `同一关键帧里 ${tr.name} 重复`, tr.pos));
          seen.add(tr.name);
          const t = this.exprType(tr.value, scope);
          if (tr.name === "color") this.expectType(t, "color", tr.value.pos, "color 轨道");
          else if (tr.name === "position") this.expectType(t, "vec", tr.value.pos, "position 轨道");
          else if (!NUM.has(t)) this.expectType(t, "vec", tr.value.pos, `${tr.name} 轨道`);
        }
      }
    }
  }

  private checkName(name: string, pos: Pos) {
    if (RESERVED.has(name)) this.diags.push(diag("RJD2001", `名字 ${name} 与内置符号冲突`, pos, reservedHint(name)));
  }

  private gameScope(): Scope {
    const scope = new Scope(this.diags);
    for (const [name, s] of this.program.states) {
      if (s.type === "any") s.type = this.exprType(s.init, scope);
      scope.define(name, { type: s.type, mutable: true });
    }
    for (const [name] of this.program.entities) scope.define(name, { type: "entityType", mutable: false });
    scope.define("input", { type: "input", mutable: false });
    scope.define("time", { type: "float", mutable: false });
    scope.define("win", { type: "result", mutable: false });
    scope.define("lose", { type: "result", mutable: false });
    scope.define("none", { type: "entity", mutable: false });   // 空实体引用
    return scope;
  }

  private entityScope(e: EntityInfo, event?: Handler["event"], withChildren = true): Scope {
    const scope = this.gameScope();
    scope.define("self", { type: `entity:${e.name}`, mutable: false });
    scope.define("dt", { type: "float", mutable: false });
    scope.define("grounded", { type: "bool", mutable: false });
    for (const m of Object.keys(ENTITY_MEMBERS)) {
      scope.define(m, { type: ENTITY_MEMBERS[m]!, mutable: !READONLY_MEMBERS.has(m) });
    }
    // 属性与内置成员同名时属性优先（后端按同一规则生成）
    for (const [name, p] of e.props) {
      scope.define(name, { type: p.type, mutable: true });
    }
    // 具名子实体：只读引用，生成时才存在，所以属性初值里不可见
    if (withChildren) {
      for (const c of e.children) {
        if (c.name && this.program.entities.has(c.entity)) scope.define(c.name, { type: `entity:${c.entity}`, mutable: false });
      }
    }
    scope.push();
    if (event && (event.kind === "collide" || event.kind === "trigger")) {
      const t = event.type?.name ?? "entity";
      const et = t === "entity" || this.program.entities.has(t) ? t : undefined;
      if (!et) this.diags.push(diag("RJD2003", `碰撞类型 ${t} 未定义`, event.pos, suggestHint(t, this.program.entities.keys())));
      scope.declare(event.param, { type: et === "entity" ? "entity" : `entity:${et}`, mutable: false }, event.pos);
    }
    return scope;
  }

  private checkEntity(e: EntityInfo) {
    const { diags, program } = this;
    if (e.mesh) {
      const spec = SHAPES[e.mesh.shape.shape];
      if (!spec) diags.push(diag("RJD3007", `未知形状 ${e.mesh.shape.shape}`, e.mesh.shape.pos, "形状：" + Object.keys(SHAPES).join("/")));
      else for (const req of spec.required ?? []) {
        if (!e.mesh.shape.params.some(p => p.name === req)) {
          diags.push(diag("RJD3008", `${e.mesh.shape.shape} 缺少参数 ${req}`, e.mesh.shape.pos));
        }
      }
      for (const p of e.mesh.shape.params) this.exprType(p.value, this.gameScope());
      if (e.mesh.material && !program.materials.has(e.mesh.material)) {
        diags.push(diag("RJD2003", `材质 ${e.mesh.material} 未定义`, e.mesh.pos, suggestHint(e.mesh.material, program.materials.keys(), "先写 material 声明")));
      }
    }
    if (e.collider?.shape) for (const p of e.collider.shape.params) this.exprType(p.value, this.gameScope());
    if (e.at) this.expectType(this.exprType(e.at, this.entityScope(e)), "vec", e.at.pos, "at");
    if (e.rotate) this.expectType(this.exprType(e.rotate, this.entityScope(e)), "vec3", e.rotate.pos, "rotate");
    if (e.scale) this.expectType(this.exprType(e.scale, this.entityScope(e)), "vec", e.scale.pos, "scale");
    for (const h of e.handlers) {
      const scope = this.entityScope(e, h.event);
      if (h.event.kind === "timer") {
        this.expectType(this.exprType(h.event.interval, scope), "num", h.event.interval.pos, "timer 间隔");
      }
      if (h.event.kind === "input" && !INPUT_NAMES.has(h.event.input)) {
        diags.push(warn("RJD3009", `未知输入 ${h.event.input}`, h.event.pos, suggestHint(h.event.input, INPUT_NAMES, "预定义输入：" + [...INPUT_NAMES].join("/"))));
      }
      this.checkStmts(h.body, scope, "void", true);
    }
    this.checkAnims(e);
    if (e.rigidbody && program.game?.dimension === "2d") {
      diags.push(warn("RJD3010", "2d 游戏没有重力，rigidbody 仅影响碰撞阻挡", e.rigidbody.pos));
    }
  }

  private inferProps(e: EntityInfo) {
    for (const [name, p] of e.props) {
      const scope = this.entityScope(e, undefined, false);
      const t = this.exprType(p.init, scope);
      if (p.type !== "any" && !assignable(p.type, t)) {
        this.diags.push(diag("RJD2100", `属性 ${name} 声明为 ${typeLabel(p.type)}，初始值是 ${typeLabel(t)}`, p.pos, conversionHint(p.type, t)));
      } else if (p.type === "any") p.type = t;
    }
  }

  private checkUi(ui: Extract<Decl, { kind: "ui" }>) {
    for (const item of ui.items) {
      if (item.kind === "text") {
        // {expr} 插值在全局作用域检查；解析结果留在节点上，后端沿用同一批已定型的表达式
        item.parts = item.text.split(/\{([^{}]+)\}/g).map((piece, i) => {
          if (i % 2 === 0) return piece;
          const inner = this.exprParser(piece, item.pos.file ?? "");
          if (inner) this.exprType(inner, this.gameScope());
          return inner ?? "";
        });
        if (item.at && typeof item.at !== "string") this.expectType(this.exprType(item.at, this.gameScope()), "vec2", item.pos, "text 位置");
      } else if (item.kind === "bar") {
        this.expectType(this.exprType(item.bind, this.gameScope()), "num", item.bind.pos, "bar 绑定");
      } else {
        const scope = this.gameScope();
        this.checkStmts(item.body, scope, "void", false);
      }
      for (const o of ("options" in item ? item.options : [])) this.exprType(o.value, this.gameScope());
    }
  }

  // ---------- 语句 ----------

  private checkStmts(stmts: Stmt[], scope: Scope, ret: string, inEntity: boolean) {
    for (const s of stmts) this.checkStmt(s, scope, ret, inEntity, false);
  }

  private checkStmt(s: Stmt, scope: Scope, ret: string, inEntity: boolean, inLoop: boolean) {
    const { diags } = this;
    switch (s.kind) {
      case "let": {
        const t = this.exprType(s.init, scope);
        const declared = s.type ? this.resolveType(s.type.name, s.type.pos) : undefined;
        if (declared && !assignable(declared, t)) {
          diags.push(diag("RJD2100", `变量 ${s.name} 声明为 ${typeLabel(declared)}，初始值是 ${typeLabel(t)}`, s.pos, conversionHint(declared, t)));
        }
        scope.declare(s.name, { type: declared ?? t, mutable: true }, s.pos);
        break;
      }
      case "assign": {
        const target = this.assignTarget(s.target, scope);
        const mark = diags.length;
        const value = this.exprType(s.value, scope);
        // time += dt 这类给内置只读名赋值的语句，整条都该删；值里的错误（如函数里读 dt）不再另报，
        // 免得提示互相矛盾（一边说删掉，一边说给函数加参数）
        if (s.target.kind === "ident" && (s.target.name === "time" || s.target.name === "dt") && !scope.lookup(s.target.name)?.mutable) {
          diags.length = mark;
          break;
        }
        if (s.op !== "=") {
          const ok = (NUM.has(target) && NUM.has(value)) || (VEC.has(target) && (VEC.has(value) || NUM.has(value)))
            || (s.op === "+=" && (target === "string" || target === "color" ? false : target === value));
          if (!ok && target !== "any" && value !== "any") {
            diags.push(diag("RJD2101", `不能对 ${target} 做 ${s.op} ${value}`, s.pos));
          }
        } else if (!assignable(target, value)) {
          diags.push(diag("RJD2100", `不能把 ${typeLabel(value)} 赋给 ${typeLabel(target)}`, s.pos, conversionHint(target, value)));
        }
        break;
      }
      case "if": {
        this.expectType(this.exprType(s.cond, scope), "bool", s.cond.pos, "if 条件");
        scope.push(); this.checkStmts2(s.then, scope, ret, inEntity, inLoop); scope.pop();
        scope.push(); this.checkStmts2(s.else, scope, ret, inEntity, inLoop); scope.pop();
        break;
      }
      case "for": {
        this.expectType(this.exprType(s.from, scope), "num", s.from.pos, "for 起点");
        this.expectType(this.exprType(s.to, scope), "num", s.to.pos, "for 终点");
        scope.push();
        scope.declare(s.name, { type: "int", mutable: true }, s.pos);
        this.checkStmts2(s.body, scope, ret, inEntity, true);
        scope.pop();
        break;
      }
      case "return": {
        if (ret === "void" && s.value) diags.push(diag("RJD2102", "void 上下文不应返回值", s.pos));
        if (ret !== "void" && ret !== "any") {
          const t = s.value ? this.exprType(s.value, scope) : "void";
          if (!assignable(ret, t)) diags.push(diag("RJD2100", `return 类型 ${typeLabel(t)} 与声明的 ${typeLabel(ret)} 不符`, s.pos, conversionHint(ret, t)));
        }
        break;
      }
      case "break": case "continue":
        if (!inLoop) diags.push(diag("RJD3005", `${s.kind} 只能在 for 内`, s.pos, `${s.kind} 只能写在 for 循环体内；要提前结束处理器用 return`));
        break;
      case "expr": this.exprType(s.expr, scope, inEntity); break;
    }
  }

  private checkStmts2(stmts: Stmt[], scope: Scope, ret: string, inEntity: boolean, inLoop: boolean) {
    for (const s of stmts) this.checkStmt(s, scope, ret, inEntity, inLoop);
  }

  /** 赋值目标：ident（局部/状态/属性）或 member（实体成员/组件）。 */
  private assignTarget(e: Expr, scope: Scope): string {
    const { diags } = this;
    if (e.kind === "ident") {
      const b = scope.lookup(e.name);
      if (!b) {
        diags.push(diag("RJD2003", `未定义的名字 ${e.name}`, e.pos, undefinedNameHint(e.name, scope) ?? suggestHint(e.name, scope.names(), "先 let / state / prop 声明")));
        return "any";
      }
      if (!b.mutable) diags.push(diag("RJD2103", `${e.name} 不可写`, e.pos, readonlyHint(e.name)));
      return b.type;
    }
    if (e.kind === "member") {
      if (this.enumMember(e, scope)) { diags.push(diag("RJD2103", `枚举成员 ${e.name} 不可写`, e.pos)); return "any"; }
      const t = this.exprType(e.obj, scope);
      const member = this.memberType(t, e.name, e.pos);
      if (!member) return "any";
      if (member.readonly) { diags.push(diag("RJD2103", `${e.name} 不可写`, e.pos)); return "any"; }
      return member.type;
    }
    diags.push(diag("RJD2104", "赋值目标必须是名字或成员", e.pos));
    return "any";
  }

  /** `枚举名.成员`：返回 enum:名（成员不存在时已报错）；不是枚举访问返回 undefined。 */
  private enumMember(e: Extract<Expr, { kind: "member" }>, scope: Scope): string | undefined {
    if (e.obj.kind !== "ident" || scope.lookup(e.obj.name)) return undefined;
    const en = this.program.enums.get(e.obj.name);
    if (!en) return undefined;
    this.types?.set(e.obj, `enumType:${en.name}`);
    if (!en.members.some(m => m.name === e.name)) {
      this.diags.push(diag("RJD2005", `枚举 ${en.name} 没有成员 ${e.name}`, e.pos, suggestHint(e.name, en.members.map(m => m.name), "成员：" + en.members.map(m => m.name).join("/"))));
    }
    return `enum:${en.name}`;
  }

  /** 成员的类型与可写性；undefined 表示不存在（已报错）。 */
  private memberType(objType: string, name: string, pos: Pos): { type: string; readonly?: boolean } | undefined {
    const { diags, program } = this;
    const of = (type: string | undefined) => type === undefined ? undefined : { type };
    if (objType === "any") return { type: "any" };
    if (objType === "vec2") return of(name === "x" || name === "y" ? "float" : undefinedMember(diags, objType, name, pos, suggestHint(name, ["x", "y"])));
    if (objType === "vec3") return of(["x", "y", "z"].includes(name) ? "float" : undefinedMember(diags, objType, name, pos, suggestHint(name, ["x", "y", "z"])));
    if (objType === "color") return of(["r", "g", "b", "a"].includes(name) ? "float" : undefinedMember(diags, objType, name, pos, suggestHint(name, ["r", "g", "b", "a"])));
    if (objType === "input") {
      if (!NAMESPACES.input[name]) return of(undefinedMember(diags, "input", name, pos, suggestHint(name, Object.keys(NAMESPACES.input), "成员：" + Object.keys(NAMESPACES.input).join("/"))));
      return { type: "fn" }; // 调用时处理
    }
    if (isEntity(objType)) {
      // 属性与具名子实体优先于同名的内置成员
      const info = program.entities.get(entityType(objType));
      const prop = info?.props.get(name);
      if (prop) return { type: prop.type };
      const child = info?.children.find(c => c.name === name);
      if (child) return { type: program.entities.has(child.entity) ? `entity:${child.entity}` : "any", readonly: true };
      if (name in ENTITY_MEMBERS) return { type: ENTITY_MEMBERS[name]!, readonly: READONLY_MEMBERS.has(name) };
      return of(undefinedMember(diags, typeLabel(objType), name, pos, info
        ? suggestHint(name, [...info.props.keys(), ...info.children.flatMap(c => c.name ? [c.name] : []), ...Object.keys(ENTITY_MEMBERS)])
        : suggestHint(name, Object.keys(ENTITY_MEMBERS), "无实体类型的引用只能访问 " + Object.keys(ENTITY_MEMBERS).join("/"))));
    }
    return of(undefinedMember(diags, typeLabel(objType), name, pos));
  }

  private expectType(actual: string, spec: string, pos: Pos, what: string) {
    if (actual === "any" || accepts(spec, actual)) return;
    this.diags.push(diag("RJD2100", `${what} 需要 ${spec}，实际是 ${typeLabel(actual)}`, pos));
  }

  // ---------- 表达式 ----------

  /** 记录每个表达式的推导类型，供后端做精确的成员/运算编译。 */
  exprType(e: Expr, scope: Scope, inEntity = false): string {
    const t = this.exprTypeInner(e, scope, inEntity);
    this.types?.set(e, t);
    return t;
  }

  private exprTypeInner(e: Expr, scope: Scope, inEntity = false): string {
    const { diags, program } = this;
    switch (e.kind) {
      case "num": return Number.isInteger(e.value) ? "int" : "float";
      case "str": return "string";
      case "bool": return "bool";
      case "color": return "color";
      case "vec": {
        const ts = e.items.map(i => this.exprType(i, scope));
        for (const [i, t] of ts.entries()) {
          // any 是前面诊断已经报过的兜底，不再追加一条
          if (!NUM.has(t) && t !== "any") diags.push(diag("RJD2100", `向量第 ${i + 1} 个分量需要数值，实际是 ${t}`, e.items[i]!.pos));
        }
        return e.items.length === 2 ? "vec2" : "vec3";
      }
      case "ident": {
        if (e.name === "true" || e.name === "false") return "bool";
        const b = scope.lookup(e.name);
        if (b) return b.type;
        if (program.entities.has(e.name)) return "entityType";
        if (program.enums.has(e.name)) {
          diags.push(diag("RJD2005", `${e.name} 是枚举类型，要写成 ${e.name}.成员`, e.pos));
          return "any";
        }
        if (program.fns.has(e.name) || STDLIB[e.name]) {
          diags.push(diag("RJD2005", `${e.name} 是函数，须带括号调用`, e.pos));
          return "any";
        }
        diags.push(diag("RJD2003", `未定义的名字 ${e.name}`, e.pos, undefinedNameHint(e.name, scope)
          ?? suggestHint(e.name, [...scope.names(), ...program.entities.keys(), ...program.enums.keys(), "true", "false"],
            "检查拼写；或先声明 state/prop/let")));
        return "any";
      }
      case "unary": {
        const t = this.exprType(e.arg, scope);
        if (e.op === "!") {
          this.expectType(t, "bool", e.pos, "! 的操作数");
          return "bool";
        }
        if (!NUM.has(t) && !VEC.has(t) && t !== "any") {
          diags.push(diag("RJD2100", `不能对 ${t} 取${e.op === "-" ? "负" : "正"}`, e.pos));
        }
        return t;
      }
      case "binary": {
        const l = this.exprType(e.left, scope);
        const r = this.exprType(e.right, scope);
        return this.binaryType(e.op, l, r, e.pos);
      }
      case "member": {
        const enumType = this.enumMember(e, scope);
        if (enumType) return enumType;
        const t = this.exprType(e.obj, scope, inEntity);
        return this.memberType(t, e.name, e.pos)?.type ?? "any";
      }
      case "call": return this.callType(e, scope, inEntity);
    }
  }

  private callType(e: Extract<Expr, { kind: "call" }>, scope: Scope, _inEntity: boolean): string {
    const { diags, program } = this;
    const callee = e.callee;
    let sigs: { args: { t: string; opt?: boolean }[]; ret: string }[] | undefined;
    let label = "";
    if (callee.kind === "ident") {
      label = callee.name;
      const user = program.fns.get(callee.name);
      if (user) {
        this.called.add(callee.name);
        sigs = [{ args: user.params.map(p => ({ t: p.type })), ret: user.ret }];
      } else if (STDLIB[callee.name]) {
        sigs = STDLIB[callee.name]!;
      } else {
        diags.push(diag("RJD2003", `未定义的函数 ${callee.name}`, callee.pos, foreignFunction(callee.name)
          ?? suggestHint(callee.name, [...Object.keys(STDLIB), ...program.fns.keys()], "只能调用标准库白名单函数与 fn/extern 声明")));
        for (const a of e.args) this.exprType(a, scope);
        return "any";
      }
    } else if (callee.kind === "member") {
      const objT = this.exprType(callee.obj, scope);
      if (objT === "input") {
        sigs = NAMESPACES.input[callee.name];
        label = `input.${callee.name}`;
        if (!sigs) {
          diags.push(diag("RJD2005", `input 没有成员 ${callee.name}`, callee.pos, suggestHint(callee.name, Object.keys(NAMESPACES.input), "可用：" + Object.keys(NAMESPACES.input).join("/"))));
          for (const a of e.args) this.exprType(a, scope);
          return "any";
        }
      } else {
        if (objT !== "any") diags.push(diag("RJD2005", `只能调用 input.* 成员函数`, callee.pos));
        for (const a of e.args) this.exprType(a, scope);
        return "any";
      }
    } else {
      diags.push(diag("RJD2005", "此处不可调用", callee.pos));
      return "any";
    }

    const errorsBefore = diags.filter(d => d.severity === "error").length;
    let argTypes = e.args.map(a => this.exprType(a, scope));
    // 实参本身已报错（类型推成 any）时，不再追加一条参数不匹配
    const argsFailed = diags.filter(d => d.severity === "error").length > errorsBefore;
    // entityType 实参特殊检查：spawn(Coin) 的 Coin 是类型名
    const resolved = e.args.map(a => a.kind === "ident" && this.program.entities.has(a.name) ? "entityType" : undefined);
    let match = sigs.find(sig =>
      e.args.length >= sig.args.filter(a => !a.opt).length && e.args.length <= sig.args.length
      && sig.args.every((spec, i) => {
        const t = resolved[i] ?? argTypes[i]!;
        return t === undefined || accepts(spec.t, t);
      }));
    // spin(0, 90, 0)：动作函数的向量参数可以直接写分量，就地改写成 spin((0, 90, 0))，后端只见到规范形式
    if (!match && callee.kind === "ident" && VECTOR_SHORTHAND.has(callee.name)
        && e.args.length >= 2 && e.args.length <= 3 && argTypes.every(t => NUM.has(t))) {
      const vec: Expr = { kind: "vec", items: e.args, pos: e.args[0]!.pos };
      const vt = e.args.length === 2 ? "vec2" : "vec3";
      const packed = sigs.find(sig => sig.args.length >= 1 && sig.args.filter(a => !a.opt).length <= 1 && accepts(sig.args[0]!.t, vt));
      if (packed) {
        this.types?.set(vec, vt);
        e.args = [vec];
        argTypes = [vt];
        match = packed;
      }
    }
    if (!match) {
      if (argsFailed) return "any";
      const want = sigs.map(s => `(${s.args.map(a => a.t + (a.opt ? "?" : "")).join(", ")})`).join(" 或 ");
      diags.push(diag("RJD2105", `${label} 参数不匹配：需要 ${want}，实际是 (${argTypes.join(", ")})`, e.pos, splitVectorHint(label, sigs, e.args, argTypes)));
      return "any";
    }
    // self 上下文要求
    const needsSelf = new Set(["move", "moveTo", "impulse", "spin", "face"]);
    const self = scope.lookup("self");
    if (callee.kind === "ident" && !self
        && (needsSelf.has(callee.name) || (ANIM_FNS.has(callee.name) && e.args.length === 1))) {
      diags.push(diag("RJD3011", `${callee.name} 只能在实体处理器里使用（作用于 self）`, e.pos,
        ANIM_FNS.has(callee.name) ? `在别处写 ${callee.name}(实体, "动画名")` : undefined));
    }
    // 动画名是字面量且目标类型已知时，核对该类型确实声明了这个动画
    if (callee.kind === "ident" && ANIM_FNS.has(callee.name)) {
      const nameArg = e.args[e.args.length - 1];
      const target = e.args.length === 1 ? self?.type : argTypes[0];
      const info = target ? program.entities.get(entityType(target)) : undefined;
      if (info && nameArg?.kind === "str" && !info.anims.some(a => a.name === nameArg.value)) {
        diags.push(warn("RJD3018", `${info.name} 没有动画 ${nameArg.value}`, nameArg.pos,
          info.anims.length ? "已声明：" + info.anims.map(a => a.name).join("/") : `先在 ${info.name} 里写 anim ${nameArg.value} { key … }`));
      }
    }
    if (callee.kind === "ident" && callee.name === "attach" && e.args[2]
        && program.game?.dimension === "3d" && argTypes[2] === "vec2") {
      diags.push(diag("RJD2105", "3d 游戏里 attach 的偏移要写成 vec3", e.args[2].pos, "写成 attach(子, 父, (x, y, z))"));
    }
    if (callee.kind === "ident" && callee.name === "spawn") {
      const arg = e.args[0];
      if (arg?.kind === "ident" && program.entities.has(arg.name)) return `entity:${arg.name}`;
    }
    if (callee.kind === "ident" && callee.name === "play" && e.args[0]?.kind === "str") {
      const name = (e.args[0] as Extract<Expr, { kind: "str" }>).value;
      if (!program.audios.has(name)) diags.push(warn("RJD3012", `音频 ${name} 未声明`, e.args[0].pos, "先写 audio " + name + " \"路径\""));
    }
    const ret = match.ret;
    if (ret === "num") return argTypes.some(t => t === "float") ? "float" : (argTypes[0] === "int" && match.args.length > 1 ? "int" : "float");
    if (ret === "vec") return argTypes.find(t => VEC.has(t)) ?? "vec3";
    return ret;
  }

  private binaryType(op: string, l: string, r: string, pos: Pos): string {
    const { diags } = this;
    if (l === "any" || r === "any") return "any";
    switch (op) {
      case "||": case "&&":
        if (l === "bool" && r === "bool") return "bool";
        diags.push(diag("RJD2100", `${op} 需要 bool，实际是 ${l} 与 ${r}`, pos));
        return "bool";
      case "==": case "!=":
        if (!assignable(l, r) && !assignable(r, l)) {
          diags.push(diag("RJD2100", `不能比较 ${typeLabel(l)} 与 ${typeLabel(r)}`, pos));
        }
        return "bool";
      case "<": case "<=": case ">": case ">=":
        if (NUM.has(l) && NUM.has(r)) return "bool";
        diags.push(diag("RJD2100", `${op} 需要数值，实际是 ${l} 与 ${r}`, pos));
        return "bool";
      case "+":
        if (l === "string" || r === "string") return "string";
        if (NUM.has(l) && NUM.has(r)) return l === "float" || r === "float" ? "float" : "int";
        if (l === r && (VEC.has(l) || l === "color")) return l;
        diags.push(diag("RJD2100", `不能计算 ${l} + ${r}`, pos));
        return "any";
      case "-":
        if (NUM.has(l) && NUM.has(r)) return l === "float" || r === "float" ? "float" : "int";
        if (l === r && VEC.has(l)) return l;
        diags.push(diag("RJD2100", `不能计算 ${l} - ${r}`, pos));
        return "any";
      case "*": case "/": case "%": {
        if (NUM.has(l) && NUM.has(r)) {
          if (op === "%") return l === "float" || r === "float" ? "float" : "int";
          return l === "float" || r === "float" ? "float" : "int";
        }
        if (VEC.has(l) && NUM.has(r)) return l;
        if (NUM.has(l) && VEC.has(r) && op === "*") return r;
        if (l === r && VEC.has(l) && op !== "/") return l;
        diags.push(diag("RJD2100", `不能计算 ${l} ${op} ${r}`, pos));
        return "any";
      }
      default: return "any";
    }
  }
}

/** 诊断里显示给作者看的类型名。 */
export function typeLabel(t: string): string {
  if (t.startsWith("entity:")) return t.slice(7);
  if (t.startsWith("enum:")) return t.slice(5);
  return t;
}

function eventKey(e: Handler["event"]): string {
  switch (e.kind) {
    case "collide": case "trigger": return `${e.kind}(${e.param}:${e.type?.name ?? "*"})`;
    case "timer": return "timer";
    case "input": return `input(${e.input})`;
    default: return e.kind;
  }
}

function hasReturn(stmts: Stmt[]): boolean {
  return stmts.some(s => s.kind === "return"
    || (s.kind === "if" && (hasReturn(s.then) || hasReturn(s.else)))
    || (s.kind === "for" && hasReturn(s.body)));
}

function defaultValueExpr(type: string, pos: Pos): Expr {
  switch (type) {
    case "bool": return { kind: "bool", value: false, pos };
    case "string": return { kind: "str", value: "", pos };
    case "vec2": return { kind: "vec", items: [{ kind: "num", value: 0, pos }, { kind: "num", value: 0, pos }], pos };
    case "vec3": return { kind: "vec", items: [{ kind: "num", value: 0, pos }, { kind: "num", value: 0, pos }, { kind: "num", value: 0, pos }], pos };
    case "color": return { kind: "color", value: "#ffffff", pos };
    default: return { kind: "num", value: 0, pos };
  }
}

function undefinedMember(diags: Diagnostic[], objType: string, name: string, pos: Pos, hint?: string): undefined {
  diags.push(diag("RJD2005", `${objType} 没有成员 ${name}`, pos, hint));
  return undefined;
}

// ---------- 面向作者的修复提示 ----------

/** 与内置符号重名时给出可照抄的改名。 */
function reservedHint(name: string): string {
  if (name === "dt") return "dt 是实体处理器里的帧时长，不能用作名字；函数参数改名为 delta 等，在处理器里调用时传入 dt";
  if (name === "time") return "time 是内置的本局已运行秒数（结算后停止、restart() 时归零）：要显示或判断用时直接读 time，删掉这条声明；另需计时器时改名为 elapsed";
  return "换一个名字";
}

/** 未定义的名字里，有些是“在这里不可读”或“其他语言的写法”，比拼写建议更准确。 */
function undefinedNameHint(name: string, scope: Scope): string | undefined {
  if ((name === "dt" || name === "self" || name === "grounded") && !scope.lookup("self")) {
    return `${name} 只在实体处理器里可读；全局函数和 when 里需要时，加参数并在处理器里传入${name === "dt" ? "（参数不能叫 dt，可叫 delta）" : ""}`;
  }
  return foreignName(name);
}

function readonlyHint(name: string): string | undefined {
  if (name === "time") return "time 由运行时推进（结算后停止、restart() 时归零），不需要自己累加或清零，删掉这条赋值；另需计时器时声明 state elapsed: float = 0，在 on update 里 elapsed += dt";
  if (name === "dt") return "dt 是本帧时长，只读";
  return undefined;
}

/** int ← float、string ← 数值：给出显式转换写法。 */
function conversionHint(target: string, value: string): string | undefined {
  if (target === "int" && value === "float") return "用 int(…)、floor(…) 或 round(…) 转成 int，或把声明改为 float";
  if (target === "string" && (NUM.has(value) || value === "bool")) return "用 str(…) 转成字符串；UI 文本里可直接写 {名字}";
  return undefined;
}

/** spin(0, 90, 0) 这类把一个向量拆成多个数值的调用。 */
function splitVectorHint(label: string, sigs: { args: { t: string; opt?: boolean }[] }[], args: Expr[], types: string[]): string | undefined {
  if (args.length < 2 || args.length > 3 || !types.every(t => NUM.has(t))) return undefined;
  const single = sigs.find(s => s.args.length >= 1 && ["vec", "vec2", "vec3"].includes(s.args[0]!.t) && s.args.filter(a => !a.opt).length === 1);
  if (!single) return undefined;
  const need = single.args[0]!.t;
  if ((need === "vec3" && args.length !== 3) || (need === "vec2" && args.length !== 2)) {
    return `${label} 需要 ${need}：写成 ${label}((${need === "vec3" ? "x, y, z" : "x, y"}))`;
  }
  const parts = args.map(a => a.kind === "num" ? String(a.value)
    : a.kind === "unary" && a.op === "-" && a.arg.kind === "num" ? `-${a.arg.value}` : undefined);
  const inner = parts.every(p => p !== undefined) ? parts.join(", ") : args.length === 2 ? "x, y" : "x, y, z";
  return `${label} 接收一个向量，不是 ${args.length} 个数：写成 ${label}((${inner}))`;
}

/** 两个表达式结构相同（忽略源码位置）。 */
function sameExpr(a: Expr, b: Expr): boolean {
  const text = (e: Expr) => JSON.stringify(e, (key, v: unknown) => key === "pos" ? undefined : v);
  return text(a) === text(b);
}
