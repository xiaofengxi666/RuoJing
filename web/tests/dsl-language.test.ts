import assert from "node:assert/strict";
import test from "node:test";
import { diagToMarker, isDslLike, isDslPath, markersForFile, siblingDslPaths } from "../src/dslLanguage.ts";

test("路径判定", () => {
  assert.ok(isDslPath("main.rj") && isDslLike("a.rj.ts") && !isDslPath("a.rj.ts") && !isDslLike("b.ts"));
});

test("同级 .rj 文件筛选：同目录且不含自己", () => {
  const all = ["main.rj", "a.rj", "a.rj.ts", "lib/b.rj", "lib/c.rj", "style.css"];
  assert.deepEqual(siblingDslPaths(all, "main.rj"), ["a.rj"]);
  assert.deepEqual(siblingDslPaths(all, "lib/b.rj"), ["lib/c.rj"]);
  assert.deepEqual(siblingDslPaths(all, "a.rj.ts"), ["main.rj", "a.rj"]);
});

test("诊断转 marker：含 RJD 码与提示", () => {
  const m = diagToMarker({ code: "RJD2100", severity: "error", message: "类型不匹配", hint: "写成 int", line: 3, col: 5 }, 20);
  assert.equal(m.severity, "error");
  assert.match(m.message, /RJD2100.*类型不匹配.*提示：写成 int/);
  assert.deepEqual([m.startLineNumber, m.startColumn, m.endLineNumber, m.endColumn], [3, 5, 3, 20]);
  assert.equal(diagToMarker({ code: "W", severity: "warning", message: "w" }).severity, "warning");
});

test("只在当前文件显示 marker", () => {
  const diags = [
    { code: "E", severity: "error", message: "a", file: "main.rj" },
    { code: "E", severity: "error", message: "b", file: "other.rj" },
    { code: "E", severity: "error", message: "nofile" },
  ];
  assert.deepEqual(markersForFile(diags, "main.rj").map(d => d.message), ["a"]);
});
