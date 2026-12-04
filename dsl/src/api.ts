// 编译器对外 API：core 侧经 CLI 调用，前端 Monaco 直接 import 做实时诊断。
import type { Diagnostic } from "./diag.ts";
import { diag, formatDiagnostics } from "./diag.ts";
import type { Decl, Expr, SourceFile } from "./ast.ts";
import { parseSource } from "./parse.ts";
import { checkProgram } from "./check.ts";
import type { Program } from "./check.ts";
import { buildIr } from "./ir.ts";
import type { Ir } from "./ir.ts";
import { genWeb } from "./gen/web.ts";
import { genGodot } from "./gen/godot.ts";
import { genCocos } from "./gen/cocos.ts";
import { genUnreal } from "./gen/ue.ts";
import { DSL_TARGETS } from "./capabilities.ts";

export type CompileInput = { path: string; source: string };
export type CompileResult = {
  ok: boolean;
  diagnostics: Diagnostic[];
  files: { path: string; content: string }[];
  /** 种子文件：只在目标目录里不存在时写入，之后归目标引擎的编辑器管理（如 project.godot）。 */
  seeds: { path: string; content: string }[];
  ir?: Ir;
};

// 各目标的代码生成后端；新增引擎在这里登记。
const BACKENDS = { web: genWeb, godot: genGodot, cocos: genCocos, unreal: genUnreal };
export const TARGETS = DSL_TARGETS.map(target => target.id);
if (TARGETS.length !== Object.keys(BACKENDS).length || TARGETS.some(target => !Object.hasOwn(BACKENDS, target))) {
  throw Error("DSL capability manifest and compiler backends disagree");
}

export function compileProject(inputs: CompileInput[], target = "web", nativeAvailable: Set<string> = new Set(), parser = parseSource,
  options: { dreamShader?: boolean } = {}): CompileResult {
  const diagnostics: Diagnostic[] = [];
  const files: SourceFile[] = [];
  for (const input of inputs) {
    files.push(parser(input.source, input.path, diagnostics));
  }
  const types = new Map<Expr, string>();
  const { program, diagnostics: checkDiags } = checkProgram(files, types);
  diagnostics.push(...checkDiags);
  const failed = (): CompileResult => ({ ok: false, diagnostics: sortDiags(diagnostics), files: [], seeds: [] });
  if (diagnostics.some(d => d.severity === "error")) return failed();
  const ir = buildIr(program, diagnostics, types);
  if (!ir || diagnostics.some(d => d.severity === "error")) return failed();
  const backend = Object.hasOwn(BACKENDS, target) ? BACKENDS[target as keyof typeof BACKENDS] : undefined;
  if (!backend) {
    diagnostics.push(diag("RJD4000", `未知目标 ${target}（当前支持：${TARGETS.join("/")}）`));
    return failed();
  }
  const out = backend(ir, types, nativeAvailable, options.dreamShader);
  diagnostics.push(...out.diagnostics);
  const ok = !diagnostics.some(d => d.severity === "error");
  const entries = (files: Map<string, string> | undefined) =>
    ok && files ? [...files.entries()].map(([path, content]) => ({ path, content })) : [];
  return { ok, diagnostics: sortDiags(diagnostics), files: entries(out.files), seeds: entries(out.seeds), ir };
}

function repeatOutline(d: Extract<Decl, { kind: "repeat" }>): string {
  const items = d.body.flatMap(b => b.kind === "repeat" ? [repeatOutline(b)]
    : b.kind === "spawn" ? [`spawn ${b.entity}${b.scatter ? " scatter" : ""}`] : []);
  return `repeat ${d.name} { ${items.join(" | ")} }`;
}

function sortDiags(list: Diagnostic[]): Diagnostic[] {
  const rank = (d: Diagnostic) => (d.severity === "error" ? 0 : 1);
  return [...list].sort((a, b) =>
    rank(a) - rank(b) || (a.file ?? "").localeCompare(b.file ?? "")
    || (a.line ?? 0) - (b.line ?? 0) || a.code.localeCompare(b.code));
}

export function diagnosticsText(list: Diagnostic[]): string {
  return formatDiagnostics(list);
}

// 语义编辑只认（可带正负号的）数值字面量；大纲用同一判定标出哪些属性能直接改
export function numericLiteral(init: Expr) {
  const signed = init.kind === "unary" && (init.op === "-" || init.op === "+");
  const literal = signed ? init.arg : init;
  if (literal.kind !== "num") return undefined;
  return { literal, signed, value: signed && init.op === "-" ? -literal.value : literal.value };
}

export function entityLocations(inputs: CompileInput[], parser = parseSource) {
  const diagnostics: Diagnostic[] = [];
  return inputs.flatMap(({ path, source }) => parser(source, path, diagnostics).decls.flatMap(declaration => {
    if ((declaration.kind !== "entity" && declaration.kind !== "prefab") || !declaration.name) return [];
    const { file, line, col } = declaration.pos;
    return [{ file, line, column: col, symbol: declaration.name,
      tags: declaration.items.flatMap(item => item.kind === "tag" ? [item.name] : []) }];
  }));
}

// 大纲：dsl_outline 工具用——只列结构与处理器，不返回实现，省去读全文的 token。
// .rj 里的数值字面量属性和状态初值带上当前值（dsl_edit_property 的 expected 不必再读全文）；
// 表达式、非数值和 .rj.ts 的属性与状态标 [文本编辑]，不猜值；没写初值（取类型默认值）的状态不标值。
export function outline(inputs: CompileInput[], parser = parseSource): { text: string; diagnostics: Diagnostic[] } {
  const diagnostics: Diagnostic[] = [];
  const lines: string[] = [];
  for (const input of inputs) {
    const file = parser(input.source, input.path, diagnostics);
    const editable = input.path.endsWith(".rj");
    for (const d of file.decls) {
      switch (d.kind) {
        case "game": lines.push(`game ${d.name} ${d.dimension}`); break;
        case "material": lines.push(`material ${d.name} { ${d.props.map(p => p.name).join(", ")} }`); break;
        case "state": {
          const head = `state ${d.name}${d.type ? ": " + d.type.name : ""}`;
          const number = editable ? numericLiteral(d.init) : undefined;
          const implicit = d.init.kind === "ident" && d.init.name === "__default";
          lines.push(number ? `${head} = ${number.value}` : implicit ? head : `${head} [文本编辑]`);
          break;
        }
        case "enum": lines.push(`enum ${d.name} { ${d.members.map(m => m.name).join(", ")} }`); break;
        case "repeat": lines.push(repeatOutline(d)); break;
        case "entity": case "prefab": {
          const items = d.items.map(i => {
            if (i.kind === "mesh") return `mesh ${i.shape.shape}`;
            if (i.kind === "collider") return i.shape ? `collider ${i.shape.shape}${i.trigger ? " trigger" : ""}` : "collider none";
            if (i.kind === "rigidbody") return "rigidbody";
            if (i.kind === "prop") {
              const number = editable ? numericLiteral(i.init) : undefined;
              return number ? `prop ${i.name} = ${number.value}` : `prop ${i.name} [文本编辑]`;
            }
            if (i.kind === "child") return i.name ? `child ${i.name}: ${i.entity}` : `child ${i.entity}`;
            if (i.kind === "anim") return `anim ${i.name}${i.flags.length ? " " + i.flags.join(" ") : ""}`;
            if (i.kind === "handler") {
              const e = i.handler.event;
              const label = e.kind === "collide" || e.kind === "trigger" ? `${e.kind}(${e.param}${e.type ? ": " + e.type.name : ""})`
                : e.kind === "timer" ? "timer" : e.kind === "input" ? `input(${JSON.stringify(e.input)})` : e.kind;
              return `on ${label}`;
            }
            return i.kind;
          });
          lines.push(`${d.kind} ${d.name} { ${items.join(" | ")} }`);
          break;
        }
        case "spawn": lines.push(`spawn ${d.entity}${d.scatter ? " scatter" : ""}`); break;
        case "camera": lines.push(`camera ${d.mode}${d.target ? " " + d.target : ""}`); break;
        case "light": lines.push(`light ${d.light}`); break;
        case "ui": lines.push(`ui { ${d.items.length} 项 }`); break;
        case "when": lines.push(`when (…)`); break;
        case "fn": case "extern": lines.push(`${d.kind === "extern" ? "extern " : ""}fn ${d.name}(${d.params.map(p => p.name).join(", ")})`); break;
        case "audio": lines.push(`audio ${d.name}`); break;
        case "sky": lines.push(`sky`); break;
      }
    }
  }
  return { text: lines.join("\n"), diagnostics };
}

export type { Program };
