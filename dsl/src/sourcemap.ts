// Source Map v3：行级映射即可。生成侧在拼装文本时记录 Mark（生成行 → 源 Pos），
// emit 后端把 Mark 编成标准 mappings；core/Monaco 侧按行解码回源位置。
// 行号约定：Mark.line 与 map 的 mappings 行均为 0 基；Pos.line/col 为 1 基。
import type { Pos } from "./diag.ts";

export type Mark = { line: number; pos: Pos };
export type GeneratedSource = { text: string; marks: Mark[] };

/** Add readable provenance without letting inserted comment lines invalidate the source map. */
export function annotateSource(source: GeneratedSource, comment: "//" | "#" = "//"): GeneratedSource {
  const byLine = new Map<number, Mark>();
  for (const mark of source.marks) {
    if (mark.pos.file && mark.pos.line !== undefined && !byLine.has(mark.line)) byLine.set(mark.line, mark);
  }
  const offsets: number[] = [];
  const lines: string[] = [];
  let previousSource = "";
  for (const [i, line] of source.text.split("\n").entries()) {
    const mark = byLine.get(i);
    if (mark) {
      const file = JSON.stringify(mark.pos.file).replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
      const location = `${file}:${mark.pos.line}:${mark.pos.col ?? 1}`;
      if (location !== previousSource) lines.push(`${line.match(/^[\t ]*/)?.[0] ?? ""}${comment} Source: ${location}`);
      previousSource = location;
    }
    offsets[i] = lines.length;
    lines.push(line);
  }
  return {
    text: lines.join("\n"),
    marks: source.marks.map(mark => ({ line: offsets[mark.line] ?? mark.line, pos: mark.pos })),
  };
}

const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
const B64_REV = new Map([...B64].map((ch, i) => [ch, i]));

function vlq(value: number): string {
  let v = value < 0 ? ((-value) << 1) | 1 : value << 1;
  let out = "";
  do {
    let digit = v & 31;
    v >>>= 5;
    if (v > 0) digit |= 32;
    out += B64[digit];
  } while (v > 0);
  return out;
}

export function vlqEncode(values: number[]): string {
  return values.map(vlq).join("");
}

/** 解码一串 VLQ；返回整数数组（符号已还原）。 */
export function vlqDecode(text: string): number[] {
  const out: number[] = [];
  let value = 0, shift = 0;
  for (const ch of text) {
    const digit = B64_REV.get(ch);
    if (digit === undefined) throw Error(`Invalid base64 VLQ digit: ${ch}`);
    value |= (digit & 31) << shift;
    if (digit & 32) { shift += 5; continue; }
    out.push(value & 1 ? -(value >> 1) : value >> 1);
    value = 0; shift = 0;
  }
  return out;
}

export type Segment = { genLine: number; genCol: number; srcIndex: number; srcLine: number; srcCol: number };
export type DecodedMap = {
  version: number;
  file?: string;
  sourceRoot?: string;
  sources: string[];
  segments: Segment[];
};

function countLines(text: string): number {
  return text.split("\n").length;
}

/**
 * 拼装器：顺序 push 文本片段，片段之间固定 gap 个换行；每段可带相对自身起点的 Mark。
 * 各后端用它收集映射，拼装结束取 text() 与 marks。
 */
export class Sink {
  readonly parts: string[] = [];
  readonly marks: Mark[] = [];
  private line = 0; // 下一片段的首行（0 基）
  private gap: number;
  constructor(gap = 2) { this.gap = gap; }

  /** text 为片段内容；marks 相对 text 首行（0 基）；shift 额外平移（如片段前置头行）。 */
  push(text: string, marks: Mark[] = [], shift = 0): void {
    if (!text) return;
    for (const m of marks) {
      if (m.pos.file && m.pos.line !== undefined) this.marks.push({ line: this.line + shift + m.line, pos: m.pos });
    }
    this.parts.push(text);
    this.line += countLines(text) + this.gap - 1;
  }

  text(): string {
    return this.parts.join("\n".repeat(this.gap));
  }
}

/** 合并一组带偏移的 Mark（用于在片段内部再嵌一层）。 */
export function shiftMarks(marks: Mark[], delta: number): Mark[] {
  return delta === 0 ? marks : marks.map(m => ({ line: m.line + delta, pos: m.pos }));
}

/** 把 0 基生成行 Mark 编成 Source Map v3 JSON；col 固定 0。 */
export function encodeMap(marks: Mark[], file: string, sourceRoot: string): string {
  const sources: string[] = [];
  const index = new Map<string, number>();
  const sorted = [...marks]
    .filter(m => m.pos.file && m.pos.line !== undefined)
    .sort((a, b) => a.line - b.line || (a.pos.col ?? 0) - (b.pos.col ?? 0));
  for (const m of sorted) {
    const file = m.pos.file!;
    if (!index.has(file)) { index.set(file, sources.length); sources.push(file); }
  }
  const mappings: string[] = [];
  let prevSrc = 0, prevSrcLine = 0, prevSrcCol = 0;
  let cursor = 0;
  for (let line = 0; line <= (sorted.at(-1)?.line ?? -1); line++) {
    const segs: string[] = [];
    let prevGenCol = 0;
    while (cursor < sorted.length && sorted[cursor]!.line < line) cursor++;
    while (cursor < sorted.length && sorted[cursor]!.line === line) {
      const m = sorted[cursor++]!;
      const si = index.get(m.pos.file!)!;
      const srcLine = (m.pos.line ?? 1) - 1;
      const srcCol = (m.pos.col ?? 1) - 1;
      segs.push(vlqEncode([0 - prevGenCol, si - prevSrc, srcLine - prevSrcLine, srcCol - prevSrcCol]));
      prevGenCol = 0; prevSrc = si; prevSrcLine = srcLine; prevSrcCol = srcCol;
    }
    mappings.push(segs.join(","));
  }
  return JSON.stringify({
    version: 3, file, sourceRoot, sources,
    sourcesContent: sources.map(() => null),
    mappings: mappings.join(";"),
  });
}

export function decodeMap(json: string | Record<string, unknown>): DecodedMap {
  const raw = typeof json === "string" ? JSON.parse(json) : json;
  const sources = (raw.sources as string[]) ?? [];
  const segments: Segment[] = [];
  let srcIndex = 0, srcLine = 0, srcCol = 0;
  String(raw.mappings ?? "").split(";").forEach((lineSegs, genLine) => {
    if (!lineSegs) return;
    let genCol = 0;
    for (const seg of lineSegs.split(",")) {
      const fields = vlqDecode(seg);
      genCol += fields[0] ?? 0;
      if (fields.length < 4) continue;
      srcIndex += fields[1]!; srcLine += fields[2]!; srcCol += fields[3]!;
      segments.push({ genLine, genCol, srcIndex, srcLine, srcCol });
    }
  });
  const out: DecodedMap = { version: (raw.version as number) ?? 3, sources, segments };
  if (typeof raw.file === "string") out.file = raw.file;
  if (typeof raw.sourceRoot === "string") out.sourceRoot = raw.sourceRoot;
  return out;
}

/** line/col 均为 1 基；返回该行 col 处生效的段（取 <= col 的最后一段）。 */
export function lookup(map: DecodedMap, line: number, col = 1): { source: string; line: number; col: number } | null {
  let best: Segment | null = null;
  for (const seg of map.segments) {
    if (seg.genLine !== line - 1) continue;
    if (seg.genCol <= col - 1 && (!best || seg.genCol > best.genCol)) best = seg;
  }
  if (!best) return null;
  const source = map.sources[best.srcIndex];
  if (source === undefined) return null;
  return { source, line: best.srcLine + 1, col: best.srcCol + 1 };
}
