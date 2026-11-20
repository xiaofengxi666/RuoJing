// 前端共享入口：浏览器（Monaco）直接 import 的纯逻辑面。
// 不引入 node: 模块，也不引入 typescript 包——.rj.ts 在编辑器侧只有语法高亮。
import type { Diagnostic } from "./diag.ts";
import type { Expr } from "./ast.ts";
import { parseSource } from "./parse.ts";
import { checkProgram } from "./check.ts";
import { buildIr } from "./ir.ts";
import { formatSource } from "./format.ts";

export { formatSource };
export type { Diagnostic };
export {
  ANCHORS, BUILTINS, ENTITY_ITEMS, FLAGS, KEYWORDS, STDLIB_COMPLETIONS, TYPE_NAMES,
} from "./language.ts";
export type { CompletionItem } from "./language.ts";

export type EditorInput = { path: string; source: string };

/** 浏览器内实时诊断：parse + check + IR（不跑后端）。.rj.ts 输入在此跳过解析。 */
export function checkSources(inputs: EditorInput[]): Diagnostic[] {
  const diagnostics: Diagnostic[] = [];
  const files = inputs.filter(i => i.path.endsWith(".rj")).map(i => parseSource(i.source, i.path, diagnostics));
  const types = new Map<Expr, string>();
  const { program, diagnostics: checkDiags } = checkProgram(files, types);
  diagnostics.push(...checkDiags);
  if (!diagnostics.some(d => d.severity === "error")) buildIr(program, diagnostics, types);
  const rank = (d: Diagnostic) => (d.severity === "error" ? 0 : 1);
  return diagnostics.sort((a, b) =>
    rank(a) - rank(b) || (a.file ?? "").localeCompare(b.file ?? "")
    || (a.line ?? 0) - (b.line ?? 0) || a.code.localeCompare(b.code));
}
