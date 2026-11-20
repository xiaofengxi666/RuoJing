import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { formatSource } from "../src/format.ts";
import { writeFormattedSource } from "../src/source-output.ts";
import { parseSource } from "../src/parse.ts";
import type { Diagnostic } from "../src/diag.ts";
import { lex } from "../src/lex.ts";

const here = fileURLToPath(new URL(".", import.meta.url));
const testData = join(here, "..", "test-data");

// 忽略 pos 的 AST 规范化，用于断言 parse(format(x)) == parse(x)
function strip(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(strip);
  if (v && typeof v === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, val] of Object.entries(v)) {
      if (k === "pos" || k === "path" || k === "span") continue;
      out[k] = strip(val);
    }
    return out;
  }
  return v;
}

const astOf = (src: string) =>
  strip(parseSource(src, "t.rj", [] as Diagnostic[]));

function countComments(src: string): string[] {
  return lex(src, "t.rj", [], { comments: true }).filter(t => t.kind === "comment").map(t => t.image);
}

for (const name of readdirSync(testData).filter(n => n.endsWith(".rj"))) {
  test(`格式化 ${name}：AST 等价、幂等、注释保留`, () => {
    const source = readFileSync(join(testData, name), "utf-8");
    const r1 = formatSource(source, name);
    assert.ok(r1.ok, `${name}: ${JSON.stringify(r1.diagnostics)}`);
    const r2 = formatSource(r1.text, name);
    assert.equal(r2.text, r1.text, "幂等");
    assert.deepEqual(astOf(r1.text), astOf(source), "AST 等价");
    assert.deepEqual(countComments(r1.text), countComments(source), "注释保留");
  });
}

test("缩进按括号深度、运算与逗号间距规范化", () => {
  const messy = [
    "game g 3d",
    "state score : int = 0",
    "entity P {",
    "on start {",
    "score=  1+2*3",
    "let x=score>0&& score<10",
    "}",
    "}",
  ].join("\n");
  const r = formatSource(messy);
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  assert.equal(
    r.text,
    [
      "game g 3d",
      "state score: int = 0",
      "entity P {",
      "  on start {",
      "    score = 1 + 2 * 3",
      "    let x = score > 0 && score < 10",
      "  }",
      "}",
      "",
    ].join("\n"),
  );
});

test("连续空行折叠为 1、去行尾空白、单一结尾换行", () => {
  const r = formatSource('game g 3d   \n\n\n\nstate s: int = 0\n\n\n');
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  assert.equal(r.text, 'game g 3d\n\nstate s: int = 0\n');
});

test("注释行与行尾注释保留", () => {
  const src = 'game g 3d // hi\n// 头注释\nstate score: int = 0 // 尾注\n';
  const r = formatSource(src);
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  assert.equal(r.text, 'game g 3d // hi\n// 头注释\nstate score: int = 0 // 尾注\n');
});

test("块注释原样保留", () => {
  const src = 'game g 3d\n/* 一段\n   说明 */\nstate score: int = 0\n';
  const r = formatSource(src);
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  assert.match(r.text, /\/\* 一段\n   说明 \*\//);
});

for (const src of [
  'game g 3d\n/* begin\nend */ state score: int = 0\n',
  'game g 3d\nentity P { on start { /* begin\nend */ let x = 1 /* next\nend */ log(x) } }\n',
  'game g 3d\n/* begin\nend */ /* another\nend */ state score: int = 0 // tail  \n',
  'game g 3d\r\n/* begin  \r\n\r\nend */ state score: int = 0 // tail  \r\n',
  'game g 3d\nstate text: string = "/* not a comment */ // text" // comment  \n',
]) {
  test(`块注释结束行的源码和注释原文保留：${JSON.stringify(src)}`, () => {
    const diagnostics: Diagnostic[] = [];
    parseSource(src, "t.rj", diagnostics);
    assert.deepEqual(diagnostics, [], "输入必须合法");
    const result = formatSource(src);
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
    assert.deepEqual(astOf(result.text), astOf(src));
    assert.deepEqual(countComments(result.text), countComments(src));
    assert.equal(formatSource(result.text).text, result.text);
  });
}

test("原子写入保留并发修改的源码并清理临时文件", () => {
  const dir = mkdtempSync(join(tmpdir(), "rjfmt-"));
  const file = join(dir, "main.rj");
  const original = 'game g   3d\n';
  const edited = 'game edited 3d\n';
  writeFileSync(file, edited);
  assert.throws(() => writeFormattedSource(file, original, 'game g 3d\n'), /RJD1502/);
  assert.equal(readFileSync(file, "utf8"), edited);
  assert.deepEqual(readdirSync(dir), ["main.rj"]);
  writeFormattedSource(file, edited, 'game edited 3d\nstate score: int = 0\n');
  assert.equal(readFileSync(file, "utf8"), 'game edited 3d\nstate score: int = 0\n');
  assert.deepEqual(readdirSync(dir), ["main.rj"]);
});

test("乱排版但合法的文件被重排且 AST 等价", () => {
  const messy = 'game g   3d\nstate   score:int=0   \nentity P{on start{  score=score+1}}';
  const r = formatSource(messy);
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  assert.deepEqual(astOf(r.text), astOf(messy));
  assert.match(r.text, /^game g 3d\n/);
});

test("词法错误时原样返回", () => {
  const src = 'game g 3d\nstate score: int = 0 @@@\n';
  const r = formatSource(src);
  assert.equal(r.ok, false);
  assert.equal(r.text, src);
  assert.ok(r.diagnostics.length > 0);
});

test("语法错误时原样返回", () => {
  const src = 'game g 3d\nstate score: = 0\n';
  const r = formatSource(src);
  assert.equal(r.ok, false);
  assert.equal(r.text, src);
});

test(".rj.ts 不支持", () => {
  const r = formatSource("const x = 1", "a.rj.ts");
  assert.equal(r.ok, false);
  assert.match(r.diagnostics[0]!.message, /不支持/);
});

const cli = join(here, "..", "src", "cli.ts");

test("rjc fmt 检测并写回", () => {
  const dir = mkdtempSync(join(tmpdir(), "rjfmt-"));
  const file = join(dir, "main.rj");
  writeFileSync(file, 'game g   3d\nstate   score:int=0\n');
  const check = execFileSync("node", [cli, "fmt", file], { encoding: "utf-8" });
  const report = JSON.parse(check);
  assert.ok(report.ok);
  assert.equal(report.files[0].changed, true);
  assert.equal(readFileSync(file, "utf-8"), 'game g   3d\nstate   score:int=0\n', "未 --write 不写");
  execFileSync("node", [cli, "fmt", file, "--write"]);
  const r = formatSource(readFileSync(file, "utf-8"));
  assert.ok(r.ok && r.text === readFileSync(file, "utf-8"));
});

﻿test("rjc fmt 目录模式跳过 .rj.ts、点名 .rj.ts 报错", () => {
  const dir = mkdtempSync(join(tmpdir(), "rjfmt-"));
  writeFileSync(join(dir, "main.rj"), "game g   3d\n");
  writeFileSync(join(dir, "extra.rj.ts"), "export const x = 1\n");
  const check = execFileSync("node", [cli, "fmt", dir], { encoding: "utf-8" });
  const report = JSON.parse(check);
  assert.ok(report.ok);
  const skipped = report.files.find((f: { path: string }) => f.path === "extra.rj.ts");
  assert.deepEqual(skipped, { path: "extra.rj.ts", ok: true, changed: false, skipped: "rj.ts" });
  assert.throws(() => execFileSync("node", [cli, "fmt", join(dir, "extra.rj.ts")], { encoding: "utf-8" }));
});
