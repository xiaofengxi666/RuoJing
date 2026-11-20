// DSL 语句/表达式 → JS 源码编译。各后端共享同一语义映射：
// 名字解析（局部 l_ / 参数 p_ / 状态 S / 属性 E.props / 实体成员）、
// 运算（向量感知助手 add/sub/mul/eq）、标准库调用（act/In/playAudio/endGame…）。
import type { Expr, Stmt } from "../ast.ts";
import type { Ir, IrEntity } from "../ir.ts";
import type { Mark } from "../sourcemap.ts";

export type JCtx = {
  ir: Ir;
  types: Map<Expr, string>;
  entity?: IrEntity;                  // 处于实体处理器/属性初始化时
  locals: Map<string, string>;        // DSL 名 → JS 名（l_/p_ 前缀）
  usedInputs: Set<string>;
  audioUsed: Set<string>;
  externsUsed: Set<string>;           // 实际调用到的 extern 函数
  nativeAvailable: Set<string>;       // 目标平台已有的 native 实现
  errors: string[];                   // 编译期兜底（不应出现，检查器已拦）
};

const MEMBER_JS: Record<string, string> = {
  position: "pos", rotation: "rot", scale: "scl", alive: "alive", tag: "tag", offset: "off", parent: "parent",
};

/**
 * 实体成员 → JS 访问式。与检查器同一优先级：属性 > 具名子实体 > 内置成员；
 * 类型未知的实体引用上，非内置名一律当属性。
 */
function entityMember(obj: string, info: IrEntity | undefined, name: string): string {
  if (info?.props.some(p => p.name === name)) return `${obj}.props.${name}`;
  if (info?.children.some(k => k.name === name)) return `${obj}.refs.${name}`;
  if (name === "attached") return `(${obj}.parent !== null)`;
  const mapped = MEMBER_JS[name];
  return mapped ? `${obj}.${mapped}` : `${obj}.props.${name}`;
}

function entityInfo(t: string, c: JCtx): IrEntity | undefined {
  return t.startsWith("entity:") ? c.ir.entityTypes.find(e => e.name === t.slice(7)) : undefined;
}

function cmember(e: Extract<Expr, { kind: "member" }>, c: JCtx): string {
  const t = typeOf(e.obj, c);
  // 枚举成员是编译期常量：直接写成成员名字符串
  if (t.startsWith("enumType:")) return JSON.stringify(e.name);
  const o = cexpr(e.obj, c);
  if (isEntityT(t) || t === "any") return entityMember(o, entityInfo(t, c), e.name);
  if (t === "color") return `cp(${o},${JSON.stringify(e.name)})`;
  return `${o}.${e.name}`;
}

export function newCtx(ir: Ir, types: Map<Expr, string>, nativeAvailable: Set<string>): JCtx {
  return {
    ir, types, locals: new Map(), usedInputs: new Set(), audioUsed: new Set(),
    externsUsed: new Set(), nativeAvailable, errors: [],
  };
}

function typeOf(e: Expr, c: JCtx): string {
  return c.types.get(e) ?? "any";
}

function isEntityT(t: string): boolean { return t === "entity" || t.startsWith("entity:"); }

// ---- 表达式 ----

export function cexpr(e: Expr, c: JCtx): string {
  switch (e.kind) {
    case "num": return Number.isFinite(e.value) ? String(e.value) : "0";
    case "str": return JSON.stringify(e.value);
    case "bool": return e.value ? "true" : "false";
    case "color": return JSON.stringify(e.value);
    case "vec": {
      const [x, y, z] = e.items.map(i => cexpr(i, c));
      return z === undefined ? `{x:${x},y:${y}}` : `{x:${x},y:${y},z:${z}}`;
    }
    case "ident": return cident(e.name, c);
    case "unary": {
      const a = cexpr(e.arg, c);
      if (e.op === "!") return `!(${a})`;
      if (e.op === "-") return `neg(${a})`;
      return `(${a})`;
    }
    case "binary": {
      const l = cexpr(e.left, c), r = cexpr(e.right, c);
      switch (e.op) {
        case "&&": return `(${l} && ${r})`;
        case "||": return `(${l} || ${r})`;
        case "==": return `eq(${l}, ${r})`;
        case "!=": return `!eq(${l}, ${r})`;
        case "<": case "<=": case ">": case ">=": return `(${l} ${e.op} ${r})`;
        case "+": return `add(${l}, ${r})`;
        case "-": return `sub(${l}, ${r})`;
        case "*": return `mul(${l}, ${r})`;
        case "/": return `div(${l}, ${r})`;
        case "%": return `mod(${l}, ${r})`;
        default: return `(${l} ${e.op} ${r})`;
      }
    }
    case "member": return cmember(e, c);
    case "call": return ccall(e, c);
  }
}

function cident(name: string, c: JCtx): string {
  const local = c.locals.get(name);
  if (local) return local;
  if (c.entity) {
    if (name === "self") return "E";
    if (name === "grounded") return "E.grounded";
    if (c.entity.props.some(p => p.name === name) || c.entity.children.some(k => k.name === name)
        || MEMBER_JS[name] || name === "attached") return entityMember("E", c.entity, name);
  }
  switch (name) {
    case "none": return "null";
    case "dt": return "dt";
    case "time": return "G.time";
    case "input": return "In";
    case "win": return `"win"`;
    case "lose": return `"lose"`;
    case "self": return "E";
    case "grounded": return "E.grounded";
    case "other": return "O";
  }
  if (c.ir.states.some(s => s.name === name)) return `S.${name}`;
  if (c.ir.entityTypes.some(t => t.name === name)) return JSON.stringify(name); // 类型名 → spawn 实参
  if (c.ir.fns.some(f => f.name === name)) return `u_${name}`;
  return name; // fn/extern 调用位由 ccall 处理；这里兜底保持可读名
}

function ccall(e: Extract<Expr, { kind: "call" }>, c: JCtx): string {
  const callee = e.callee;
  const args = e.args.map(a => cexpr(a, c));
  if (callee.kind === "member" && callee.obj.kind === "ident" && callee.obj.name === "input") {
    const m = callee.name;
    if (m === "axis2" || m === "pressed" || m === "down") {
      const input = e.args[0]?.kind === "str" ? e.args[0].value : "";
      c.usedInputs.add(input);
    }
    if (m === "tap") c.usedInputs.add("jump");
    return `In.${m}(${args.join(", ")})`;
  }
  if (callee.kind !== "ident") return `/*不可调用*/undefined`;
  const fn = callee.name;
  switch (fn) {
    case "vec2": return `{x:${args[0] ?? 0},y:${args[1] ?? 0}}`;
    case "vec3": return `{x:${args[0] ?? 0},y:${args[1] ?? args[0] ?? 0},z:${args[2] ?? args[1] ?? args[0] ?? 0}}`;
    case "rgb": return `hx(${args.join(", ")})`;
    case "rgba": return `hxa(${args.join(", ")})`;
    case "box": return `{min:${args[0]},max:${args[1]}}`;
    case "min": case "max": return `Math.${fn}(${args.join(", ")})`;
    case "clamp": return `clamp(${args.join(", ")})`;
    case "mul": return `mul(${args.join(", ")})`;
    case "abs": return `vabs(${args.join(", ")})`;
    case "floor": case "ceil": case "round": case "sqrt": case "sin": case "cos": case "pow":
      return `Math.${fn}(${args.join(", ")})`;
    case "atan2": return `Math.atan2(${args.join(", ")})`;
    case "len": return `vlen(${args.join(", ")})`;
    case "dist": return `vdist(${args.join(", ")})`;
    case "norm": return `vnorm(${args.join(", ")})`;
    case "rand": return `rand(${args.join(", ")})`;
    case "randi": return `randi(${args.join(", ")})`;
    case "int": return `Math.trunc(${args.join(", ")})`;
    case "float": return `Number(${args.join(", ")})`;
    case "str": return `String(${args.join(", ")})`;
    case "log": return `console.log(${args.join(", ")})`;
    case "move": return `act.move(E, ${args[0]})`;
    case "moveTo": return `act.moveTo(E, ${args[0]})`;
    case "impulse": return `act.impulse(E, ${args[0]})`;
    case "spin": return `act.spin(E, ${args[0]})`;
    case "face": return `act.face(E, ${args[0]})`;
    case "destroy": return `act.destroy(${args[0]})`;
    case "spawn": return `spawnEnt(${args.join(", ")})`;
    case "play": {
      if (e.args[0]?.kind === "str") c.audioUsed.add(e.args[0].value);
      return `playAudio(${args.join(", ")})`;
    }
    // 单参数形式作用于当前实体
    case "animate": return `anim.play(${args.length === 1 ? "E, " : ""}${args.join(", ")})`;
    case "stopAnim": return `anim.stop(${args.length === 1 ? "E, " : ""}${args.join(", ")})`;
    case "animating": return `anim.on(${args.length === 1 ? "E, " : ""}${args.join(", ")})`;
    case "playModel": return `modelAnim.play(${args.join(", ")})`;
    case "stopModel": return `modelAnim.stop(${args.join(", ")})`;
    case "modelPlaying": return `modelAnim.on(${args.join(", ")})`;
    case "attach": return `attach(${args.join(", ")})`;
    case "detach": return `detach(${args.join(", ")})`;
    case "restart": return `restartGame()`;
    case "end": return `endGame(${args.join(", ")})`;
    default: {
      const info = c.ir.fns.find(f => f.name === fn);
      if (info?.extern) {
        c.externsUsed.add(fn);
        return `n_${fn}(${args.join(", ")})`;
      }
      if (info) return `u_${fn}(${args.join(", ")})`;
      c.errors.push(`未知调用 ${fn}`);
      return `undefined`;
    }
  }
}

// ---- 赋值目标 ----

function ctarget(e: Expr, c: JCtx): string {
  if (e.kind === "ident") return cident(e.name, c);
  if (e.kind === "member") return cmember(e, c);
  return "/*非法赋值目标*/";
}

// ---- 语句 ----

export function cstmts(stmts: Stmt[], c: JCtx, indent: string, marks?: Mark[]): string {
  const lines: string[] = [];
  const scoped = { ...c, locals: new Map(c.locals) };
  for (const s of stmts) emitStmt(s, scoped, indent, lines, marks);
  return lines.join("\n");
}

// 语句发射：每条语句的首行记入 marks（相对 sink 的 0 基行），复合语句的内层语句同样逐条记录。
function emitStmt(s: Stmt, c: JCtx, indent: string, sink: string[], marks?: Mark[]): void {
  const sub: Mark[] | undefined = marks ? [] : undefined;
  const out = cstmt(s, c, indent, sub);
  if (marks) {
    marks.push({ line: sink.length, pos: s.pos });
    for (const m of sub!) marks.push({ line: sink.length + m.line, pos: m.pos });
  }
  sink.push(...out);
}

function cstmt(s: Stmt, c: JCtx, indent: string, marks?: Mark[]): string[] {
  switch (s.kind) {
    case "let": {
      const js = `l_${s.name}`;
      c.locals.set(s.name, js);
      return [`${indent}let ${js} = ${cexpr(s.init, c)};`];
    }
    case "assign": {
      const t = ctarget(s.target, c);
      const v = cexpr(s.value, c);
      if (s.op === "=") return [`${indent}${t} = ${v};`];
      const op = s.op[0]!;
      return [`${indent}${t} = ${op === "+" ? "add" : op === "-" ? "sub" : op === "*" ? "mul" : op === "/" ? "div" : "mod"}(${t}, ${v});`];
    }
    case "if": {
      const lines = [`${indent}if (${cexpr(s.cond, c)}) {`];
      const inner = { ...c, locals: new Map(c.locals) };
      for (const st of s.then) emitStmt(st, inner, indent + "  ", lines, marks);
      if (s.else.length) {
        lines.push(`${indent}} else {`);
        const inner2 = { ...c, locals: new Map(c.locals) };
        for (const st of s.else) emitStmt(st, inner2, indent + "  ", lines, marks);
      }
      lines.push(`${indent}}`);
      return lines;
    }
    case "for": {
      const js = `l_${s.name}`;
      const inner = { ...c, locals: new Map(c.locals) };
      inner.locals.set(s.name, js);
      const lines = [`${indent}for (let ${js} = Math.ceil(${cexpr(s.from, c)}); ${js} <= Math.floor(${cexpr(s.to, c)}); ${js}++) {`];
      for (const st of s.body) emitStmt(st, inner, indent + "  ", lines, marks);
      lines.push(`${indent}}`);
      return lines;
    }
    case "return": return [`${indent}return${s.value ? " " + cexpr(s.value, c) : ""};`];
    case "break": return [`${indent}break;`];
    case "continue": return [`${indent}continue;`];
    case "expr": return [`${indent}${cexpr(s.expr, c)};`];
  }
}
