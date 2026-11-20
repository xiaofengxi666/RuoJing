// 编译诊断：稳定的 RJDnnnn 编码，带行列号与简短修复提示。
// 号段：1xxx 词法/语法，2xxx 名称/类型，3xxx 引用/语义，4xxx 目标引擎不支持。

import { DIAGNOSTICS } from "./diagnostics.ts";
import type { CodesFor, DiagnosticCode, Severity } from "./diagnostics.ts";
export type { Severity } from "./diagnostics.ts";

export type Diagnostic = {
  code: string;
  severity: Severity;
  message: string;
  hint?: string;
  file?: string;
  line?: number;
  col?: number;
};

export type Pos = { file?: string; line?: number; col?: number };

function makeDiagnostic(code: DiagnosticCode, severity: Severity, message: string, pos: Pos, hint?: string): Diagnostic {
  const definition = DIAGNOSTICS[code];
  if (!(definition.severities as readonly Severity[]).includes(severity)) throw Error(`Invalid severity for ${code}: ${severity}`);
  const d: Diagnostic = { code, severity, message, hint: hint ?? definition.fix };
  if (pos.file) d.file = pos.file;
  if (pos.line !== undefined) d.line = pos.line;
  if (pos.col !== undefined) d.col = pos.col;
  return d;
}

export function diag(code: CodesFor<"error">, message: string, pos: Pos = {}, hint?: string): Diagnostic {
  return makeDiagnostic(code, "error", message, pos, hint);
}

export function warn(code: CodesFor<"warning">, message: string, pos: Pos = {}, hint?: string): Diagnostic {
  return makeDiagnostic(code, "warning", message, pos, hint);
}

export class DiagnosticError extends Error {
  readonly diagnostics: Diagnostic[];
  constructor(diagnostic: Diagnostic) {
    super(formatDiagnostic(diagnostic));
    this.name = "DiagnosticError";
    this.diagnostics = [diagnostic];
  }
}

export function formatDiagnostic(d: Diagnostic): string {
  const where = d.file ? `${d.file}${d.line !== undefined ? `:${d.line}:${d.col ?? 1}` : ""}` : "";
  const head = `${d.code} ${where ? where + " " : ""}${d.message}`;
  return d.hint ? `${head}\n  提示：${d.hint}` : head;
}

export function formatDiagnostics(list: Diagnostic[]): string {
  return list.map(formatDiagnostic).join("\n");
}
