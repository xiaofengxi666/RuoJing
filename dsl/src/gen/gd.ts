// DSL 语句/表达式 → GDScript 源码编译，语义与 gen/js.ts 逐条对应。
// 为了让同一份 .rj 在两个引擎里算出同样的逻辑状态，数值一律按 64 位浮点处理：
// 字面量写成浮点、向量用 {x,y,z} 字典而不是 Vector3（Vector3 是 32 位），
// 运算走支持库里的 rj_add/rj_sub/…，它们与 Web 支持库的 add/sub/… 同一套规则。
import type { Expr, Stmt } from "../ast.ts";
import type { Diagnostic } from "../diag.ts";
import { diag } from "../diag.ts";
import type { Ir, IrEntity } from "../ir.ts";
import type { Mark } from "../sourcemap.ts";

export type GCtx = {
  ir: Ir;
  types: Map<Expr, string>;
  entity?: IrEntity;                  // 处于实体处理器/属性初始化时
  locals: Map<string, string>;        // DSL 名 → GDScript 名
  used: Set<string>;                  // 当前函数里已声明的 GDScript 局部名（GDScript 不允许内层块遮蔽外层）
  loopStep?: string;                  // 所在 for 循环的步进语句：continue 之前要先执行
  usedInputs: Set<string>;
  nativeAvailable: Set<string>;
  diagnostics: Diagnostic[];
};

const MEMBER_GD: Record<string, string> = {
  position: "pos", rotation: "rot", scale: "scl", alive: "alive", tag: "tag", offset: "off", parent: "parent",
};

/** 实体成员 → GDScript 访问式；优先级与检查器、Web 后端一致：属性 > 具名子实体 > 内置成员。 */
function entityMember(obj: string, info: IrEntity | undefined, name: string): string {
  if (info?.props.some(p => p.name === name)) return `${obj}.props[${gdStr(name)}]`;
  if (info?.children.some(k => k.name === name)) return `${obj}.refs[${gdStr(name)}]`;
  if (name === "attached") return `(${obj}.parent != null)`;
  const mapped = MEMBER_GD[name];
  return mapped ? `${obj}.${mapped}` : `${obj}.props[${gdStr(name)}]`;
}

function entityInfo(t: string, c: GCtx): IrEntity | undefined {
  return t.startsWith("entity:") ? c.ir.entityTypes.find(e => e.name === t.slice(7)) : undefined;
}

export function newGCtx(ir: Ir, types: Map<Expr, string>, nativeAvailable: Set<string>, diagnostics: Diagnostic[]): GCtx {
  return { ir, types, locals: new Map(), used: new Set(), usedInputs: new Set(), nativeAvailable, diagnostics };
}

/** 进入一个新的 GDScript 函数：局部名表清空，params 为 DSL 名 → 已确定的 GDScript 名。 */
export function fnCtx(c: GCtx, entity: IrEntity | undefined, params: [string, string][] = []): GCtx {
  const next: GCtx = { ...c, locals: new Map(params), used: new Set(params.map(p => p[1])) };
  if (entity) next.entity = entity; else delete next.entity;
  delete next.loopStep;
  return next;
}

/** 任意 DSL 名字 → 合法的 ASCII 标识符片段（中文等非 ASCII 字符按码点转写）。 */
export function gident(name: string): string {
  return [...name].map(ch => /[A-Za-z0-9_]/.test(ch) ? ch : "_u" + ch.codePointAt(0)!.toString(16)).join("");
}

export function gdNum(n: number): string {
  if (!Number.isFinite(n)) return "0.0";
  const s = String(n);
  return /[.eE]/.test(s) ? s : s + ".0";
}

export function gdStr(s: string): string {
  return JSON.stringify(s);
}

/** JSON 值 → GDScript 字面量；数字全部写成浮点，避免整数除法混进模拟。 */
export function gdLit(v: unknown): string {
  if (v === null || v === undefined) return "null";
  if (typeof v === "number") return gdNum(v);
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "string") return gdStr(v);
  if (Array.isArray(v)) return `[${v.map(gdLit).join(", ")}]`;
  return `{${Object.entries(v as Record<string, unknown>).filter(([, x]) => x !== undefined)
    .map(([k, x]) => `${gdStr(k)}: ${gdLit(x)}`).join(", ")}}`;
}

function typeOf(e: Expr, c: GCtx): string {
  return c.types.get(e) ?? "any";
}

function isEntityT(t: string): boolean { return t === "entity" || t.startsWith("entity:"); }

// ---- 表达式 ----

export function gexpr(e: Expr, c: GCtx): string {
  switch (e.kind) {
    case "num": return gdNum(e.value);
    case "str": return gdStr(e.value);
    case "bool": return e.value ? "true" : "false";
    case "color": return gdStr(e.value);
    case "vec": {
      const [x, y, z] = e.items.map(i => gexpr(i, c));
      return z === undefined ? `{"x": ${x}, "y": ${y}}` : `{"x": ${x}, "y": ${y}, "z": ${z}}`;
    }
    case "ident": return gname(e.name, c);
    case "unary": {
      const a = gexpr(e.arg, c);
      if (e.op === "!") return `(not ${a})`;
      if (e.op === "-") return `rj_neg(${a})`;
      return `(${a})`;
    }
    case "binary": {
      const l = gexpr(e.left, c), r = gexpr(e.right, c);
      switch (e.op) {
        case "&&": return `(${l} and ${r})`;
        case "||": return `(${l} or ${r})`;
        case "==": return `rj_eq(${l}, ${r})`;
        case "!=": return `(not rj_eq(${l}, ${r}))`;
        case "<": case "<=": case ">": case ">=": return `(${l} ${e.op} ${r})`;
        case "+": return `rj_add(${l}, ${r})`;
        case "-": return `rj_sub(${l}, ${r})`;
        case "*": return `rj_mul(${l}, ${r})`;
        case "/": return `rj_div(${l}, ${r})`;
        case "%": return `rj_mod(${l}, ${r})`;
        default: return `(${l} ${e.op} ${r})`;
      }
    }
    case "member": return gmember(e, c);
    case "call": return gcall(e, c);
  }
}

function gmember(e: Extract<Expr, { kind: "member" }>, c: GCtx): string {
  const t = typeOf(e.obj, c);
  // 枚举成员是编译期常量：直接写成成员名字符串
  if (t.startsWith("enumType:")) return gdStr(e.name);
  const o = gexpr(e.obj, c);
  if (isEntityT(t) || t === "any") return entityMember(o, entityInfo(t, c), e.name);
  if (t === "color") return `rj_cp(${o}, ${gdStr(e.name)})`;
  return `${o}[${gdStr(e.name)}]`;
}

function gname(name: string, c: GCtx): string {
  const local = c.locals.get(name);
  if (local) return local;
  if (c.entity) {
    if (name === "self") return "E";
    if (name === "grounded") return "E.grounded";
    if (c.entity.props.some(p => p.name === name) || c.entity.children.some(k => k.name === name)
        || MEMBER_GD[name] || name === "attached") return entityMember("E", c.entity, name);
  }
  switch (name) {
    case "none": return "null";
    case "dt": return "dt";
    case "time": return "g_time";
    case "win": return `"win"`;
    case "lose": return `"lose"`;
    case "self": return "E";
    case "grounded": return "E.grounded";
    case "other": return "O";
  }
  if (c.ir.states.some(s => s.name === name)) return `S[${gdStr(name)}]`;
  if (c.ir.entityTypes.some(t => t.name === name)) return gdStr(name); // 类型名 → spawn 实参
  if (c.ir.fns.some(f => f.name === name)) return `u_${gident(name)}`;
  return gident(name);
}

function gcall(e: Extract<Expr, { kind: "call" }>, c: GCtx): string {
  const callee = e.callee;
  const args = e.args.map(a => gexpr(a, c));
  const list = args.join(", ");
  if (callee.kind === "member" && callee.obj.kind === "ident" && callee.obj.name === "input") {
    const m = callee.name;
    if (m === "axis2" || m === "pressed" || m === "down") {
      c.usedInputs.add(e.args[0]?.kind === "str" ? e.args[0].value : "");
    }
    if (m === "tap") c.usedInputs.add("jump");
    return `rj_in_${m}(${list})`;
  }
  if (callee.kind !== "ident") return "null";
  const fn = callee.name;
  switch (fn) {
    case "vec2": return `{"x": ${args[0] ?? "0.0"}, "y": ${args[1] ?? "0.0"}}`;
    case "vec3": return `{"x": ${args[0] ?? "0.0"}, "y": ${args[1] ?? args[0] ?? "0.0"}, "z": ${args[2] ?? args[1] ?? args[0] ?? "0.0"}}`;
    case "rgb": return `rj_hx(${list})`;
    case "rgba": return `rj_hxa(${list})`;
    case "box": return `{"min": ${args[0]}, "max": ${args[1]}}`;
    case "min": case "max": return `${fn}(${list})`;
    case "clamp": return `rj_clamp(${list})`;
    case "mul": return `rj_mul(${list})`;
    case "abs": return `rj_vabs(${list})`;
    case "floor": case "ceil": case "sqrt": case "sin": case "cos": case "pow": case "atan2":
      return `${fn}(${list})`;
    case "round": return `rj_round(${list})`;
    case "len": return `rj_vlen(${list})`;
    case "dist": return `rj_vdist(${list})`;
    case "norm": return `rj_vnorm(${list})`;
    case "rand": return `rj_rand(${list})`;
    case "randi": return `rj_randi(${list})`;
    case "int": return `rj_trunc(${list})`;
    case "float": return `rj_num(${list})`;
    case "str": return `rj_str(${list})`;
    case "log": return `print(rj_str(${list}))`;
    case "move": return `rj_move(E, ${args[0]})`;
    case "moveTo": return `rj_move_to(E, ${args[0]})`;
    case "impulse": return `rj_impulse(E, ${args[0]})`;
    case "spin": return `rj_spin(E, ${args[0]})`;
    case "face": return `rj_face(E, ${args[0]})`;
    case "destroy": return `rj_destroy(${args[0]})`;
    case "spawn": return `spawn_ent(${list})`;
    case "play": return `rj_play_audio(${list})`;
    // 单参数形式作用于当前实体
    case "animate": return `rj_anim_play(${args.length === 1 ? "E, " : ""}${list})`;
    case "stopAnim": return `rj_anim_stop(${args.length === 1 ? "E, " : ""}${list})`;
    case "animating": return `rj_anim_on(${args.length === 1 ? "E, " : ""}${list})`;
    case "playModel": return `rj_model_play(${list})`;
    case "stopModel": return `rj_model_stop(${list})`;
    case "modelPlaying": return `rj_model_on(${list})`;
    case "attach": return `rj_attach(${list})`;
    case "detach": return `rj_detach(${list})`;
    case "restart": return `restart_game()`;
    case "end": return `end_game(${list})`;
    default: {
      const info = c.ir.fns.find(f => f.name === fn);
      if (info?.extern) return `N_${gident(fn)}.${gident(fn)}(${list})`;
      if (info) return `u_${gident(fn)}(${list})`;
      c.diagnostics.push(diag("RJD0001", `内部编译问题：未知调用 ${fn}`, e.pos));
      return "null";
    }
  }
}

// ---- 赋值目标 ----

function gtarget(e: Expr, c: GCtx): string {
  if (e.kind === "ident") return gname(e.name, c);
  if (e.kind === "member") return gmember(e, c);
  return "_";
}

// ---- 语句 ----

function declare(name: string, c: GCtx, prefix = "l_"): string {
  const base = prefix + gident(name);
  let gd = base;
  for (let i = 2; c.used.has(gd); i++) gd = `${base}_${i}`;
  c.used.add(gd);
  c.locals.set(name, gd);
  return gd;
}

/** 一个块的语句；块内声明的名字不外泄，但 GDScript 名在整个函数内保持唯一。 */
export function gstmts(stmts: Stmt[], c: GCtx, indent: string, marks?: Mark[]): string {
  const scoped: GCtx = { ...c, locals: new Map(c.locals) };
  const lines: string[] = [];
  let expanded = 0; // 已展开的行数：返回元素本身可能是多行文本
  for (const s of stmts) {
    const sub: Mark[] | undefined = marks ? [] : undefined;
    const out = gstmt(s, scoped, indent, sub);
    if (marks) {
      marks.push({ line: expanded, pos: s.pos });
      for (const m of sub!) marks.push({ line: expanded + m.line, pos: m.pos });
    }
    for (const el of out) expanded += countLines(el);
    lines.push(...out);
  }
  if (!lines.length) lines.push(`${indent}pass`);
  return lines.join("\n");
}

function countLines(text: string): number {
  return text.split("\n").length;
}

// 追加一段（可能是多行的）文本，返回它消耗的行数
function pushExpand(sink: string[], text: string): number {
  sink.push(text);
  return countLines(text);
}

function gstmt(s: Stmt, c: GCtx, indent: string, marks?: Mark[]): string[] {
  switch (s.kind) {
    case "let": {
      const value = gexpr(s.init, c);   // 先求值再声明：let x = x + 1 里右边的 x 是外层的
      return [`${indent}var ${declare(s.name, c)} = ${value}`];
    }
    case "assign": {
      const t = gtarget(s.target, c);
      const v = gexpr(s.value, c);
      if (s.op === "=") return [`${indent}${t} = ${v}`];
      const op = s.op[0]!;
      const fn = op === "+" ? "rj_add" : op === "-" ? "rj_sub" : op === "*" ? "rj_mul" : op === "/" ? "rj_div" : "rj_mod";
      return [`${indent}${t} = ${fn}(${t}, ${v})`];
    }
    case "if": {
      const lines: string[] = [`${indent}if ${gexpr(s.cond, c)}:`];
      let expanded = 1;
      const thenMarks: Mark[] | undefined = marks ? [] : undefined;
      expanded += pushExpand(lines, gstmts(s.then, c, indent + "\t", thenMarks));
      if (marks) for (const m of thenMarks!) marks.push({ line: 1 + m.line, pos: m.pos });
      if (s.else.length) {
        const elseMarks: Mark[] | undefined = marks ? [] : undefined;
        const elseText = gstmts(s.else, c, indent + "\t", elseMarks);
        if (marks) {
          marks.push({ line: expanded, pos: s.pos });
          for (const m of elseMarks!) marks.push({ line: expanded + 1 + m.line, pos: m.pos });
        }
        lines.push(`${indent}else:`, elseText);
      }
      return lines;
    }
    case "for": {
      // 写成 while，与 Web 后端生成的 for 语句逐项同义：起点求值一次，终点每轮重新求值
      //（TS 子集的 i < end 本来就是每轮求值），循环体可以改写循环变量
      const from = gexpr(s.from, c);
      const inner: GCtx = { ...c, locals: new Map(c.locals) };
      const name = declare(s.name, inner);
      inner.loopStep = `${name} += 1.0`;
      const lines: string[] = [
        `${indent}var ${name} = ceil(${from})`,
        `${indent}while ${name} <= floor(${gexpr(s.to, inner)}):`,
      ];
      const bodyMarks: Mark[] | undefined = marks ? [] : undefined;
      const bodyText = gstmts(s.body, inner, indent + "\t", bodyMarks);
      if (marks) {
        marks.push({ line: 1, pos: s.pos });
        for (const m of bodyMarks!) marks.push({ line: 2 + m.line, pos: m.pos });
      }
      lines.push(bodyText, `${indent}\t${inner.loopStep}`);
      return lines;
    }
    case "return": return [`${indent}return${s.value ? " " + gexpr(s.value, c) : ""}`];
    case "break": return [`${indent}break`];
    // while 没有自带的步进：continue 前先推进循环变量
    case "continue": return [...(c.loopStep ? [`${indent}${c.loopStep}`] : []), `${indent}continue`];
    case "expr": return [`${indent}${gexpr(s.expr, c)}`];
  }
}
