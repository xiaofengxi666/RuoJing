import type { CompileInput } from "./api.ts";
import type { Decl, Expr } from "./ast.ts";
import { compileProject, numericLiteral } from "./api.ts";
import type { Diagnostic } from "./diag.ts";
import { lex } from "./lex.ts";
import type { Token } from "./lex.ts";
import { parseSource } from "./parse.ts";

type Edit = { target: string; expected: number; value: number; path?: string };
type Request = { inputs: CompileInput[]; natives: string[]; edits: Edit[] };

type Owner = Extract<Decl, { kind: "entity" | "prefab" }>;
type State = Extract<Decl, { kind: "state" }>;
type Declaration<T> = { input: CompileInput; decl: T };

function propertyDeclarations(inputs: CompileInput[], parser: typeof parseSource, diagnostics: Diagnostic[]) {
  const owners = new Map<string, Declaration<Owner>[]>();
  const states = new Map<string, Declaration<State>[]>();
  for (const input of inputs) {
    for (const decl of parser(input.source, input.path, diagnostics).decls) {
      if (decl.kind === "state") {
        states.set(decl.name, [...(states.get(decl.name) ?? []), { input, decl }]);
      } else if (decl.kind === "entity" || decl.kind === "prefab") {
        owners.set(decl.name, [...(owners.get(decl.name) ?? []), { input, decl }]);
      }
    }
  }
  return { owners, states };
}

export function listPropertyValues(inputs: CompileInput[], parser = parseSource) {
  const diagnostics: Diagnostic[] = [];
  const { owners, states } = propertyDeclarations(inputs, parser, diagnostics);
  const properties: { path: string; target: string; owner: string | null; name: string; value: number }[] = [];
  if (diagnostics.some(item => item.severity === "error")) return { ok: false, diagnostics, properties };
  const add = (input: CompileInput, owner: string | null, name: string, init: Expr) => {
    const number = numericLiteral(init);
    if (input.path.endsWith(".rj") && number && Math.abs(number.value) <= Number.MAX_SAFE_INTEGER) {
      properties.push({ path: input.path, owner, name, target: owner === null ? name : `${owner}.${name}`, value: number.value });
    }
  };
  for (const entries of states.values()) {
    if (entries.length !== 1) continue;
    const { input, decl } = entries[0]!;
    add(input, null, decl.name, decl.init);
  }
  for (const entries of owners.values()) {
    if (entries.length !== 1) continue;
    const { input, decl } = entries[0]!;
    const props = decl.items.filter(item => item.kind === "prop");
    const duplicate = new Set<string>(), names = new Set<string>();
    for (const prop of props) {
      if (names.has(prop.name)) duplicate.add(prop.name);
      names.add(prop.name);
    }
    for (const prop of props) {
      if (!duplicate.has(prop.name)) add(input, decl.name, prop.name, prop.init);
    }
  }
  return { ok: true, diagnostics, properties };
}

// 所有修改项都对同一份源码快照核对旧值和唯一性，再把全部替换合成一份候选工程只编译一次；
// 任何一项不成立就整体拒绝，调用方不会拿到只改了一半的计划。
// target 两段是 实体/预制体.属性，一段是全局 state（实体可以叫 state，所以不用 state. 前缀）。
export function planPropertyEdit(request: Request, parser = parseSource) {
  const { inputs, natives, edits } = request;
  if (!Array.isArray(edits) || !edits.length) throw Error("至少需要一项属性修改");
  const diagnostics: Diagnostic[] = [];
  const declarations = propertyDeclarations(inputs, parser, diagnostics);
  if (diagnostics.some(item => item.severity === "error")) return { ok: false, diagnostics };
  const tokens = new Map<CompileInput, Token[]>();
  const replacements = new Map<CompileInput, { token: Token; text: string }[]>();
  const targets = new Set<string>();
  const errors: string[] = [];
  edits.forEach(({ target, expected, value, path }, index) => {
    try {
      const parts = String(target).split(".");
      if (parts.length > 2 || ![value, expected].every(number => Number.isFinite(number) && Math.abs(number) <= Number.MAX_SAFE_INTEGER)) {
        throw Error("需要 实体.属性 或 状态名，以及可精确比较的有限数值");
      }
      if (targets.has(target)) throw Error(`${target} 在同一次调用里出现了多次`);
      targets.add(target);
      let input: CompileInput, init: Expr;
      if (parts.length === 1) {
        const states = declarations.states.get(target);
        if (states?.length !== 1) throw Error(`找不到唯一的状态 ${target}`);
        ({ input } = states[0]!);
        init = states[0]!.decl.init;
      } else {
        const owners = declarations.owners.get(parts[0]!);
        if (owners?.length !== 1) throw Error(`找不到唯一的实体或预制体 ${parts[0]}`);
        const { decl } = owners[0]!;
        input = owners[0]!.input;
        const properties = decl.items.filter(item => item.kind === "prop" && item.name === parts[1]);
        if (properties.length !== 1 || properties[0]?.kind !== "prop") throw Error(`找不到唯一的属性 ${target}`);
        init = properties[0].init;
      }
      if (!input.path.endsWith(".rj")) throw Error("语义编辑仅支持 .rj 声明，不改写 .rj.ts");
      if (path !== undefined && path !== input.path) throw Error(`${target} 已移至 ${input.path}，请重新从游戏读取`);
      const number = numericLiteral(init);
      if (!number) throw Error(`${target} 不是数值字面量，不能替换表达式，请改用文本编辑`);
      if (number.value !== expected) throw Error(`${target} 旧值不符：实际 ${number.value}，预期 ${expected}`);
      if (number.value === value) throw Error(`${target} 已是目标值`);
      if (!tokens.has(input)) tokens.set(input, lex(input.source, input.path, diagnostics));
      const tokenAt = (pos: typeof init.pos) => tokens.get(input)!.find(token => token.line === pos.line && token.col === pos.col)!;
      const planned = replacements.get(input) ?? [];
      planned.push({ token: tokenAt(number.literal.pos), text: String(number.signed ? Math.abs(value) : value) });
      if (init.kind === "unary") planned.push({ token: tokenAt(init.pos), text: value < 0 ? "-" : init.op === "+" ? "+" : "" });
      replacements.set(input, planned);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      errors.push(edits.length > 1 ? `第 ${index + 1} 项：${message}` : message);
    }
  });
  if (errors.length) throw Error(errors.join("\n") + (edits.length > 1 ? "\n全部未写入" : ""));
  const candidates = new Map<CompileInput, string>();
  const files = [...replacements].map(([input, planned]) => {
    let candidate = input.source;
    const changes = planned.filter(({ token, text }) => token.image !== text).sort((left, right) => right.token.offset - left.token.offset)
      .map(({ token, text }) => {
        candidate = candidate.slice(0, token.offset) + text + candidate.slice(token.end);
        return { offset: Buffer.byteLength(input.source.slice(0, token.offset)), before: token.image, after: text };
      });
    candidates.set(input, candidate);
    return { path: input.path, edits: changes };
  });
  const compiled = compileProject(inputs.map(file => candidates.has(file) ? { ...file, source: candidates.get(file)! } : file),
    "web", new Set(natives), parser);
  return { ok: compiled.ok, diagnostics: compiled.diagnostics, files };
}
