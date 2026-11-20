// 词法器：把 .rj 源文本切成 token，附带行列号。手写实现，零依赖，
// 便于给出精确诊断和打包成单文件 .cjs（桌面端随包分发、前端 Monaco 直接 import）。
import type { Diagnostic } from "./diag.ts";
import { diag } from "./diag.ts";

export type TokenKind = "ident" | "num" | "str" | "color" | "punct" | "comment" | "eof";

export type Token = {
  kind: TokenKind;
  image: string;
  line: number;
  col: number;
  offset: number;
  end: number;               // 源码中 token 结束偏移（下一个字符的位置）
  file: string;
};

const PUNCTS = [
  "..", "+=", "-=", "*=", "/=", "%=", "==", "!=", "<=", ">=", "&&", "||",
  "(", ")", "{", "}", "[", "]", ",", ":", ";", ".", "=", "<", ">", "!", "+", "-", "*", "/", "%",
];

function isIdentStart(ch: string): boolean {
  return /[A-Za-z_一-鿿]/.test(ch);
}

function isIdentChar(ch: string): boolean {
  return /[A-Za-z0-9_一-鿿]/.test(ch);
}

export type LexOptions = { comments?: boolean };

export function lex(source: string, file: string, errors: Diagnostic[], options: LexOptions = {}): Token[] {
  const tokens: Token[] = [];
  let i = 0, line = 1, col = 1;
  const at = (): string => source[i] ?? "";

  function push(kind: TokenKind, image: string, startLine: number, startCol: number, offset: number, end = i) {
    tokens.push({ kind, image, line: startLine, col: startCol, offset, end, file });
  }

  function advance(n = 1) {
    for (; n > 0; n--) {
      if (source[i] === "\n") { line++; col = 1; } else { col++; }
      i++;
    }
  }

  while (i < source.length) {
    const ch = at();
    if (ch === " " || ch === "\t" || ch === "\r" || ch === "\n" || ch === "﻿") { advance(); continue; }
    if (ch === "/" && source[i + 1] === "/") {
      const startLine = line, startCol = col, offset = i;
      while (i < source.length && at() !== "\n") advance();
      if (options.comments) push("comment", source.slice(offset, i), startLine, startCol, offset);
      continue;
    }
    if (ch === "/" && source[i + 1] === "*") {
      const startLine = line, startCol = col, offset = i;
      advance(2);
      while (i < source.length && !(at() === "*" && source[i + 1] === "/")) advance();
      if (i >= source.length) {
        errors.push(diag("RJD1001", "块注释未闭合", { file, line: startLine, col: startCol }, "补上 */"));
        break;
      }
      advance(2);
      if (options.comments) push("comment", source.slice(offset, i), startLine, startCol, offset);
      continue;
    }
    const startLine = line, startCol = col, offset = i;
    if (isIdentStart(ch)) {
      let image = "";
      while (i < source.length && isIdentChar(at())) { image += at(); advance(); }
      push("ident", image, startLine, startCol, offset);
      continue;
    }
    if (/[0-9]/.test(ch) || (ch === "." && /[0-9]/.test(source[i + 1] ?? ""))) {
      // 维度字面量 2d/3d 直接作为标识符
      if ((ch === "2" || ch === "3") && source[i + 1] === "d" && !isIdentChar(source[i + 2] ?? "")) {
        advance(2);
        push("ident", ch + "d", startLine, startCol, offset);
        continue;
      }
      let image = "";
      let sawDot = false, sawExp = false;
      while (i < source.length) {
        const c = at();
        if (/[0-9]/.test(c)) { image += c; advance(); }
        else if (c === "." && !sawDot && !sawExp && source[i + 1] !== ".") { sawDot = true; image += c; advance(); }
        else if ((c === "e" || c === "E") && !sawExp) {
          sawExp = true; image += c; advance();
          if (at() === "+" || at() === "-") { image += at(); advance(); }
        } else break;
      }
      push("num", image, startLine, startCol, offset);
      continue;
    }
    if (ch === '"' || ch === "'") {
      const quote = ch;
      advance();
      let image = "";
      let closed = false;
      while (i < source.length) {
        const c = at();
        if (c === quote) { advance(); closed = true; break; }
        if (c === "\n") break;
        if (c === "\\") {
          advance();
          const e = at();
          const table: Record<string, string> = { n: "\n", t: "\t", r: "\r", "\\": "\\", '"': '"', "'": "'", "0": "\0" };
          image += e in table ? table[e] : e;
          advance();
          continue;
        }
        image += c; advance();
      }
      if (!closed) {
        errors.push(diag("RJD1002", "字符串未闭合", { file, line: startLine, col: startCol }, `补上 ${quote}`));
      }
      push("str", image, startLine, startCol, offset);
      continue;
    }
    if (ch === "#") {
      const rest = source.slice(i + 1);
      const m = /^([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b/.exec(rest);
      if (m) {
        advance(1 + m[1]!.length);
        push("color", "#" + m[1], startLine, startCol, offset);
        continue;
      }
      errors.push(diag("RJD1003", "无效的颜色字面量", { file, line: startLine, col: startCol }, "使用 #RRGGBB 或 #RGB"));
      advance();
      continue;
    }
    const punct = PUNCTS.find(p => source.startsWith(p, i));
    if (punct) {
      advance(punct.length);
      push("punct", punct, startLine, startCol, offset);
      continue;
    }
    errors.push(diag("RJD1004", `无法识别的字符 ${JSON.stringify(ch)}`, { file, line: startLine, col: startCol }));
    advance();
  }
  push("eof", "", line, col, i);
  return tokens;
}
