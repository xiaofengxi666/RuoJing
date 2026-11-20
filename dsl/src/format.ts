// 格式化器：基于 token 流重写 .rj 源文件。保留注释与作者的换行结构，
// 只规范缩进（按括号深度 2 空格）、连续空行（折叠为 1 行）、行尾空白与运算符间距。
// 输入或输出校验失败时保留原文；写回前证明 token、注释和 AST 未改变。
import type { Diagnostic } from "./diag.ts";
import { diag } from "./diag.ts";
import { lex } from "./lex.ts";
import type { Token } from "./lex.ts";
import { parseSource } from "./parse.ts";

export type FormatResult = { ok: boolean; text: string; diagnostics: Diagnostic[] };

// 需要两侧空格的（二元/赋值）运算符
const SPACED = new Set([
  "=", "+=", "-=", "*=", "/=", "%=", "==", "!=", "<=", ">=", "<", ">", "&&", "||",
  "+", "-", "*", "/", "%",
]);
// 前无空格
const TIGHT_BEFORE = new Set([",", ";", ")", "]", ":", ".", ".."]);

const OPERAND_END = new Set(["ident", "num", "str", "color", "comment"]);
const isOperandEnd = (t: Token): boolean =>
  OPERAND_END.has(t.kind) || (t.kind === "punct" && (t.image === ")" || t.image === "]" || t.image === "}"));

function unary(t: Token, prev: Token | undefined): boolean {
  if (t.image !== "-" && t.image !== "!") return false;
  if (!prev) return true;
  if (prev.kind === "punct") return !isOperandEnd(prev);
  return false;
}

/** 两 token 之间是否需要空格；t 的原样文本取自 source 片段，保留原始写法（引号/大小写/数字形式）。 */
function needsSpace(prev: Token, cur: Token, prevUnary: boolean): boolean {
  if (prevUnary) return false;                       // 一元 -/! 紧贴操作数
  if (prev.kind === "comment") return true;
  if (cur.kind === "comment") return true;
  if (cur.kind === "punct" && TIGHT_BEFORE.has(cur.image)) {
    // 紧跟开括号的逗号等不会出现；. 与 .. 两侧都无空格
    return false;
  }
  if (prev.kind === "punct" && prev.image === ".") return false;
  if (prev.kind === "punct" && prev.image === "..") return false;
  if (prev.kind === "punct" && (prev.image === "(" || prev.image === "[")) return false;
  if (cur.kind === "punct" && cur.image === "(") {
    // 调用/向量字面量的歧义无法纯靠 token 判定（`at (0,0)` vs `f(x)`），保留作者原有间距
    return cur.offset > prev.end;
  }
  if (cur.kind === "punct" && cur.image === "[") {
    return cur.offset > prev.end;                    // 同上，列表字面量保留作者间距
  }
  if (cur.kind === "punct" && cur.image === "{") {
    return !(prev.kind === "punct" && (prev.image === "(" || prev.image === "[" || prev.image === "{" || prev.image === ","));
  }
  if (cur.kind === "punct" && cur.image === "}") {
    return !(prev.kind === "punct" && prev.image === "{");
  }
  if (prev.kind === "punct" && (prev.image === "," || prev.image === ";" || prev.image === ":")) return true;
  if (cur.kind === "punct" && (cur.image === "!" || cur.image === "-") && unary(cur, prev)) {
    return isOperandEnd(prev);                       // 一元运算符：跟在操作数后才有空格（异常写法也容忍）
  }
  if (prev.kind === "punct" && SPACED.has(prev.image)) return true;
  if (cur.kind === "punct" && SPACED.has(cur.image)) return true;
  return true;
}

export function formatSource(source: string, file = "main.rj"): FormatResult {
  const diagnostics: Diagnostic[] = [];
  if (file.endsWith(".rj.ts")) {
    diagnostics.push(diag("RJD1500", "格式化不支持 .rj.ts 源文件（TypeScript 子集请用通用 TS 格式化工具）", { file }));
    return { ok: false, text: source, diagnostics };
  }
  const tokens = lex(source, file, diagnostics, { comments: true });
  const before = parseSource(source, file, diagnostics);
  if (diagnostics.some(d => d.severity === "error")) return { ok: false, text: source, diagnostics };

  // 同一组一直延伸到最后一个 token 的结束行，块注释结束后的代码也属于这一组。
  const code = tokens.filter(t => t.kind !== "eof");
  const groups: { tokens: Token[]; endLine: number }[] = [];
  for (const t of code) {
    const endLine = t.line + source.slice(t.offset, t.end).split("\n").length - 1;
    const previous = groups[groups.length - 1];
    if (previous && t.line === previous.endLine) {
      previous.tokens.push(t);
      previous.endLine = endLine;
    } else {
      groups.push({ tokens: [t], endLine });
    }
  }

  // game collect-three 2d：名字里紧挨着的连字符属于名字，不能按减号加空格（否则重新解析成减法）
  const tight = new Set<Token>();
  for (let i = 0; i + 1 < code.length; i++) {
    if (code[i]!.kind !== "ident" || code[i]!.image !== "game" || code[i + 1]!.kind !== "ident") continue;
    for (let j = i + 2; j + 1 < code.length; j += 2) {
      const dash = code[j]!, part = code[j + 1]!;
      if (!(dash.kind === "punct" && dash.image === "-" && dash.offset === code[j - 1]!.end
            && (part.kind === "ident" || part.kind === "num") && part.offset === dash.end)) break;
      tight.add(dash).add(part);
    }
  }

  const out: string[] = [];
  let depth = 0;
  let previousEndLine = 0;
  for (const group of groups) {
    const toks = group.tokens;
    if (out.length && toks[0]!.line > previousEndLine + 1) out.push("");
    previousEndLine = group.endLine;
    // 行首闭合括号先减一级缩进
    let closers = 0;
    while (closers < toks.length && toks[closers]!.kind === "punct"
           && (toks[closers]!.image === "}" || toks[closers]!.image === ")" || toks[closers]!.image === "]")) closers++;
    const indent = Math.max(0, depth - Math.min(closers, 1));
    let text = "";
    let prev: Token | undefined;
    let prevUnary = false;
    for (const t of toks) {
      if (prev && !tight.has(t) && needsSpace(prev, t, prevUnary)) text += " ";
      text += source.slice(t.offset, t.end);
      prevUnary = unary(t, prev);
      prev = t;
    }
    out.push("  ".repeat(indent) + text);
    for (const t of toks) {
      if (t.kind !== "punct") continue;
      if (t.image === "{" || t.image === "(" || t.image === "[") depth++;
      else if (t.image === "}" || t.image === ")" || t.image === "]") depth--;
    }
  }
  // 只删除 token 外的空白；注释中的空格和换行也属于作者内容。
  const text = out.join("\n") + "\n";
  const outputDiagnostics: Diagnostic[] = [];
  const afterTokens = lex(text, file, outputDiagnostics, { comments: true }).filter(t => t.kind !== "eof");
  const after = parseSource(text, file, outputDiagnostics);
  const sameTokens = code.length === afterTokens.length && code.every((t, i) => {
    const other = afterTokens[i]!;
    return t.kind === other.kind && source.slice(t.offset, t.end) === text.slice(other.offset, other.end);
  });
  const ast = (value: unknown) => JSON.stringify(value, (key, v: unknown) => key === "pos" ? undefined : v);
  if (outputDiagnostics.some(d => d.severity === "error") || !sameTokens || ast(before) !== ast(after)) {
    diagnostics.push(diag("RJD1501", "格式化结果未通过源码等价校验，已保留原文", { file },
      "请保留此输入并报告格式化器问题；不要手工覆盖源码"));
    return { ok: false, text: source, diagnostics };
  }
  return { ok: true, text, diagnostics };
}
