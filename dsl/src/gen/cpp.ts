// DSL 语句/表达式 → Unreal C++ 源码编译，语义与 gen/js.ts、gen/gd.ts 逐条对应。
// C++ 是静态类型语言：所有 DSL 值统一用运行时的 RJValue（Null/Num/Str/Vec/Ent/Bool），
// 数值一律 double，向量是 {X,Y,Z,HasZ}，与 Web 支持库同一套运算规则（RJAdd/RJSub/RJEq…）。
// 生成的自由函数都带 ARjRuntime* R 首参：状态、实体列表、标准库都挂在运行时上。
import type { Expr, Stmt } from "../ast.ts";
import type { Diagnostic } from "../diag.ts";
import { diag } from "../diag.ts";
import type { Ir, IrEntity } from "../ir.ts";
import type { Mark } from "../sourcemap.ts";

export type CppCtx = {
  ir: Ir;
  types: Map<Expr, string>;
  entity?: IrEntity;
  locals: Map<string, string>;        // DSL 名 → C++ 名（l_/p_ 前缀）
  usedInputs: Set<string>;
  nativeAvailable: Set<string>;
  diagnostics: Diagnostic[];
};

export function newCppCtx(ir: Ir, types: Map<Expr, string>, nativeAvailable: Set<string>, diagnostics: Diagnostic[]): CppCtx {
  return { ir, types, locals: new Map(), usedInputs: new Set(), nativeAvailable, diagnostics };
}

/** 进入一个新的 C++ 函数：局部名表清空，params 为 DSL 名 → 已确定的 C++ 名。 */
export function cppFnCtx(c: CppCtx, entity: IrEntity | undefined, params: [string, string][] = []): CppCtx {
  const next: CppCtx = { ...c, locals: new Map(params) };
  if (entity) next.entity = entity; else delete next.entity;
  return next;
}

/** 任意 DSL 名字 → 合法的 ASCII 标识符片段（与 gd.ts 的转写一致）。 */
export function cpident(name: string): string {
  return [...name].map(ch => /[A-Za-z0-9_]/.test(ch) ? ch : "_u" + ch.codePointAt(0)!.toString(16)).join("");
}

export function cppNum(n: number): string {
  if (!Number.isFinite(n)) return "(0.0/0.0)";
  const s = String(n);
  return /[.eE]/.test(s) ? s : s + ".0";
}

export function cppStr(s: string): string {
  // TEXT("…") 里的字面量：转义反斜杠、引号与换行；非 ASCII 原样保留（UE 源文件按 UTF-8 编译）
  return `TEXT("${s.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, "\\n").replace(/\r/g, "\\r").replace(/\t/g, "\\t")}")`;
}

function typeOf(e: Expr, c: CppCtx): string {
  return c.types.get(e) ?? "any";
}

function isEntityT(t: string): boolean { return t === "entity" || t.startsWith("entity:"); }

function entityInfo(t: string, c: CppCtx): IrEntity | undefined {
  return t.startsWith("entity:") ? c.ir.entityTypes.find(e => e.name === t.slice(7)) : undefined;
}

/** 实体成员 → C++ 访问式；obj 是 RJValue 表达式（.E 取实体指针）。 */
function entityMember(obj: string, info: IrEntity | undefined, name: string): string {
  const ptr = obj === "RJEnt(E)" ? "E" : obj === "RJEnt(O)" ? "O" : `(${obj}).E`;
  if (info?.props.some(p => p.name === name)) return `RJGet(${ptr}->Props, ${cppStr(name)})`;
  if (info?.children.some(k => k.name === name)) return `RJEnt(${ptr}->Refs.FindRef(${cppStr(name)}))`;
  switch (name) {
    case "position": return `${ptr}->Pos`;
    case "rotation": return `${ptr}->Rot`;
    case "scale": return `${ptr}->Scl`;
    case "alive": return `RJBool(${ptr}->Alive)`;
    case "tag": return `RJStr(${ptr}->Tag)`;
    case "offset": return `${ptr}->Off`;
    case "parent": return `RJEnt(${ptr}->Parent)`;
    case "attached": return `RJBool(${ptr}->Parent != nullptr)`;
  }
  return `RJGet(${ptr}->Props, ${cppStr(name)})`;
}

// ---- 表达式 ----

export function cexpr(e: Expr, c: CppCtx): string {
  switch (e.kind) {
    case "num": return `RJNum(${cppNum(e.value)})`;
    case "str": return `RJStr(${cppStr(e.value)})`;
    case "bool": return `RJBool(${e.value ? "true" : "false"})`;
    case "color": return `RJStr(${cppStr(e.value)})`;
    case "vec": {
      const [x, y, z] = e.items.map(i => cppScalar(i, c));
      return z === undefined ? `RJVec2(${x}, ${y})` : `RJVec3(${x}, ${y}, ${z})`;
    }
    case "ident": return cname(e.name, c);
    case "unary": {
      const a = cexpr(e.arg, c);
      if (e.op === "!") return `RJBool(!RJTruth(${a}))`;
      if (e.op === "-") return `RJNeg(${a})`;
      return `(${a})`;
    }
    case "binary": {
      const l = cexpr(e.left, c), r = cexpr(e.right, c);
      switch (e.op) {
        case "&&": return `RJBool(RJTruth(${l}) && RJTruth(${r}))`;
        case "||": return `RJBool(RJTruth(${l}) || RJTruth(${r}))`;
        case "==": return `RJBool(RJEq(${l}, ${r}))`;
        case "!=": return `RJBool(!RJEq(${l}, ${r}))`;
        case "<": case "<=": case ">": case ">=": return `RJBool(RJAsNum(${l}) ${e.op} RJAsNum(${r}))`;
        case "+": return `RJAdd(${l}, ${r})`;
        case "-": return `RJSub(${l}, ${r})`;
        case "*": return `RJMul(${l}, ${r})`;
        case "/": return `RJDiv(${l}, ${r})`;
        case "%": return `RJMod(${l}, ${r})`;
        default: return `(${l} ${e.op} ${r})`;
      }
    }
    case "member": return cmember(e, c);
    case "call": return ccall(e, c);
  }
}

const COMPONENT: Record<string, string> = { x: "X", y: "Y", z: "Z" };

/** Numeric literals need no RJValue round trip; other expressions retain runtime conversion. */
function cppScalar(e: Expr, c: CppCtx): string {
  return e.kind === "num" ? cppNum(e.value) : `RJAsNum(${cexpr(e, c)})`;
}

function cmember(e: Extract<Expr, { kind: "member" }>, c: CppCtx): string {
  const t = typeOf(e.obj, c);
  // 枚举成员是编译期常量：直接写成成员名字符串
  if (t.startsWith("enumType:")) return `RJStr(${cppStr(e.name)})`;
  const o = cexpr(e.obj, c);
  if (isEntityT(t) || t === "any") return entityMember(o, entityInfo(t, c), e.name);
  if (t === "color") return `RJNum(RJColorPart(${o}, ${cppStr(e.name)}))`;
  // 向量分量
  return `RJNum((${o}).V.${COMPONENT[e.name] ?? "X"})`;
}

function cname(name: string, c: CppCtx): string {
  const local = c.locals.get(name);
  if (local) return local;
  if (c.entity) {
    if (name === "self") return "RJEnt(E)";
    if (name === "grounded") return "RJBool(E->Grounded)";
    if (c.entity.props.some(p => p.name === name) || c.entity.children.some(k => k.name === name)
        || ["position", "rotation", "scale", "alive", "tag", "offset", "parent", "attached"].includes(name)) {
      return entityMember("RJEnt(E)", c.entity, name);
    }
  }
  switch (name) {
    case "true": return "RJBool(true)";
    case "false": return "RJBool(false)";
    case "none": return "RJNull()";
    case "dt": return "RJNum(dt)";
    case "time": return "RJNum(R->G.Time)";
    case "win": return `RJStr(${cppStr("win")})`;
    case "lose": return `RJStr(${cppStr("lose")})`;
    case "self": return "RJEnt(E)";
    case "grounded": return "RJBool(E->Grounded)";
    case "other": return "RJEnt(O)";
  }
  if (c.ir.states.some(s => s.name === name)) return `RJGet(R->S, ${cppStr(name)})`;
  if (c.ir.entityTypes.some(t => t.name === name)) return `RJStr(${cppStr(name)})`; // 类型名 → spawn 实参
  if (c.ir.fns.some(f => f.name === name)) return `u_${cpident(name)}`;
  return cpident(name);
}

function ccall(e: Extract<Expr, { kind: "call" }>, c: CppCtx): string {
  const callee = e.callee;
  const args = e.args.map(a => cexpr(a, c));
  const list = args.join(", ");
  if (callee.kind === "member" && callee.obj.kind === "ident" && callee.obj.name === "input") {
    const m = callee.name;
    if (m === "axis2" || m === "pressed" || m === "down") {
      c.usedInputs.add(e.args[0]?.kind === "str" ? e.args[0].value : "");
    }
    if (m === "tap") c.usedInputs.add("jump");
    switch (m) {
      case "axis2": return `R->InAxis2(${list})`;
      case "pressed": return `R->InPressed(${list})`;
      case "down": return `R->InDown(${list})`;
      case "pointer": return `R->InPointer()`;
      case "tap": return `R->InTap()`;
    }
  }
  if (callee.kind !== "ident") return "RJNull()";
  const fn = callee.name;
  const scalarArgs = () => e.args.map((a, i) => a.kind === "num" ? cppNum(a.value) : `RJAsNum(${args[i]})`);
  switch (fn) {
    case "vec2": { const n = scalarArgs(); return `RJVec2(${n[0] ?? "0.0"}, ${n[1] ?? "0.0"})`; }
    case "vec3": { const n = scalarArgs(); return `RJVec3(${n[0] ?? "0.0"}, ${n[1] ?? n[0] ?? "0.0"}, ${n[2] ?? n[1] ?? n[0] ?? "0.0"})`; }
    case "rgb": return `RJStr(RJHx(${list}))`;
    case "rgba": return `RJStr(RJHx(${list}))`;
    case "box": return `RJBounds(${list})`;
    case "min": case "max": return `RJ${fn === "min" ? "Min" : "Max"}(${list})`;
    case "clamp": return `RJClamp(${list})`;
    case "mul": return `RJMul(${list})`;
    case "abs": return `RJAbs(${list})`;
    case "floor": return `RJNum(std::floor(RJAsNum(${list})))`;
    case "ceil": return `RJNum(std::ceil(RJAsNum(${list})))`;
    case "sqrt": return `RJNum(std::sqrt(RJAsNum(${list})))`;
    case "sin": return `RJNum(std::sin(RJAsNum(${list})))`;
    case "cos": return `RJNum(std::cos(RJAsNum(${list})))`;
    case "pow": return `RJNum(std::pow(RJAsNum(${args[0]}), RJAsNum(${args[1]})))`;
    case "atan2": return `RJNum(std::atan2(RJAsNum(${args[0]}), RJAsNum(${args[1]})))`;
    case "round": return `RJNum(std::floor(RJAsNum(${list}) + 0.5))`; // 与 JS Math.round 同向（+∞）
    case "len": return `RJNum(RJLen(${list}))`;
    case "dist": return `RJDist(${list})`;
    case "norm": return `RJNorm(${list})`;
    case "rand": return `R->Rand(TArray<RJValue>{${list}})`;
    case "randi": return `R->Randi(${list})`;
    case "int": return `RJNum(std::trunc(RJAsNum(${list})))`;
    case "float": return `RJNum(RJAsNum(${list}))`;
    case "str": return `RJStr(RJToStr(${list}))`;
    case "log": return `R->Log(${list})`;
    case "move": return `R->ActMove(E, ${args[0]})`;
    case "moveTo": return `R->ActMoveTo(E, ${args[0]})`;
    case "impulse": return `R->ActImpulse(E, ${args[0]})`;
    case "spin": return `R->ActSpin(E, ${args[0]})`;
    case "face": return `R->ActFace(E, ${args[0]})`;
    case "destroy": return `R->ActDestroy(${args[0]})`;
    case "spawn": return `R->SpawnFromCall(TArray<RJValue>{${list}})`;
    case "play": return `R->PlayAudioByName(${list})`;
    case "animate": return `R->AnimPlay(${args.length === 1 ? "RJEnt(E), " : ""}${list})`;
    case "stopAnim": return `R->AnimStop(${args.length === 1 ? "RJEnt(E), " : ""}${list})`;
    case "animating": return `R->AnimOn(${args.length === 1 ? "RJEnt(E), " : ""}${list})`;
    case "playModel": return `R->ModelPlay(${list})`;
    case "stopModel": return `R->ModelStop(${list})`;
    case "modelPlaying": return `R->ModelOn(${list})`;
    case "attach": return `R->Attach(TArray<RJValue>{${list}})`;
    case "detach": return `R->Detach(${list})`;
    case "restart": return `R->RestartGame()`;
    case "end": return `R->EndGame(${list})`;
    default: {
      const info = c.ir.fns.find(f => f.name === fn);
      if (info?.extern) return `n_${cpident(fn)}(R, TArray<RJValue>{${list}})`;
      if (info) return `u_${cpident(fn)}(R${list ? ", " + list : ""})`;
      c.diagnostics.push(diag("RJD0001", `内部编译问题：未知调用 ${fn}`, e.pos));
      return "RJNull()";
    }
  }
}

// ---- 赋值目标 ----

function ctarget(e: Expr, c: CppCtx): string {
  if (e.kind === "ident") return cname(e.name, c);
  if (e.kind === "member") return cmember(e, c);
  return "R->Dummy";
}

// ---- 语句 ----

export function cstmts(stmts: Stmt[], c: CppCtx, indent: string, marks?: Mark[]): string {
  const scoped: CppCtx = { ...c, locals: new Map(c.locals) };
  const lines: string[] = [];
  let line = 0;
  for (const stmt of stmts) {
    const nested: Mark[] = [];
    const text = cstmt(stmt, scoped, indent, marks ? nested : undefined);
    if (marks) {
      marks.push({ line, pos: stmt.pos });
      for (const mark of nested) marks.push({ line: line + mark.line, pos: mark.pos });
    }
    lines.push(text);
    line += text.split("\n").length;
  }
  return lines.join("\n");
}

function cstmt(s: Stmt, c: CppCtx, indent: string, marks?: Mark[]): string {
  switch (s.kind) {
    case "let": {
      const value = cexpr(s.init, c);   // 先求值再声明：let x = x + 1 里右边的 x 是外层的
      const name = `l_${cpident(s.name)}`;
      c.locals.set(s.name, name);
      return `${indent}RJValue ${name} = ${value};`;
    }
    case "assign": {
      // 向量分量（含实体 position.x、state/prop 的向量分量、局部向量）是 double 左值；
      // RJGet 返回引用，所以 (RJGet(...)).V.X 也可写。其余目标一律 RJValue。
      if (s.target.kind === "member") {
        const t = typeOf(s.target.obj, c);
        if (t === "vec2" || t === "vec3") {
          const obj = cexpr(s.target.obj, c);
          const target = `(${obj}).V.${COMPONENT[s.target.name] ?? "X"}`;
          const v = cexpr(s.value, c);
          if (s.op === "=") return `${indent}${target} = RJAsNum(${v});`;
          return `${indent}${target} ${s.op} RJAsNum(${v});`;
        }
      }
      const t = ctarget(s.target, c);
      const v = cexpr(s.value, c);
      if (s.op === "=") return `${indent}${t} = ${v};`;
      const op = s.op[0]!;
      const fn = op === "+" ? "RJAdd" : op === "-" ? "RJSub" : op === "*" ? "RJMul" : op === "/" ? "RJDiv" : "RJMod";
      return `${indent}${t} = ${fn}(${t}, ${v});`;
    }
    case "if": {
      const lines = [`${indent}if (RJTruth(${cexpr(s.cond, c)})) {`];
      const thenMarks: Mark[] = [];
      lines.push(cstmts(s.then, c, indent + "  ", marks ? thenMarks : undefined));
      if (marks) for (const m of thenMarks) marks.push({ line: 1 + m.line, pos: m.pos });
      if (s.else.length) {
        const offset = lines.join("\n").split("\n").length + 1;
        const elseMarks: Mark[] = [];
        lines.push(`${indent}} else {`);
        lines.push(cstmts(s.else, c, indent + "  ", marks ? elseMarks : undefined));
        if (marks) for (const m of elseMarks) marks.push({ line: offset + m.line, pos: m.pos });
      }
      lines.push(`${indent}}`);
      return lines.join("\n");
    }
    case "for": {
      const name = `l_${cpident(s.name)}`;
      const inner: CppCtx = { ...c, locals: new Map(c.locals) };
      inner.locals.set(s.name, name);
      const bodyMarks: Mark[] = [];
      const body = cstmts(s.body, inner, indent + "  ", marks ? bodyMarks : undefined);
      if (marks) for (const m of bodyMarks) marks.push({ line: 1 + m.line, pos: m.pos });
      // 与 Web 后端同义：起点求值一次，终点每轮重新求值；continue 会自动执行步进
      return [
        `${indent}for (RJValue ${name} = RJNum(std::ceil(RJAsNum(${cexpr(s.from, c)}))); ${name}.N <= std::floor(RJAsNum(${cexpr(s.to, inner)})); ${name}.N += 1.0) {`,
        body,
        `${indent}}`,
      ].join("\n");
    }
    case "return": return `${indent}return ${s.value ? cexpr(s.value, c) : "RJNull()"};`;
    case "break": return `${indent}break;`;
    case "continue": return `${indent}continue;`;
    case "expr": return `${indent}(void)${cexpr(s.expr, c)};`;
  }
}
