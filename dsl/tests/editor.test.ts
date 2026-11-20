import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { checkSources, formatSource, KEYWORDS, STDLIB_COMPLETIONS } from "../src/editor.ts";

const here = fileURLToPath(new URL(".", import.meta.url));
const testData = join(here, "..", "test-data");

test("checkSources 返回多文件诊断", () => {
  const diags = checkSources([
    { path: "a.rj", source: `game g 3d
state score: int = 0` },
    { path: "b.rj", source: `fn bad() { let x: int = "s" }` },
  ]);
  assert.ok(diags.length > 0);
  assert.ok(diags.every(d => d.file === "b.rj"));
});

test("KEYWORDS 覆盖解析器关键字", () => {
  for (const w of ["game", "state", "entity", "mesh", "let", "if", "else", "for", "in", "return", "trigger", "int", "self", "extern"]) {
    assert.ok(KEYWORDS.includes(w), w);
  }
});

test("STDLIB_COMPLETIONS 含函数签名与实体成员", () => {
  const names = STDLIB_COMPLETIONS.map(c => c.name);
  for (const n of ["move", "destroy", "input.down", "input.axis2", "position", "alive"]) assert.ok(names.includes(n), n);
  assert.ok(STDLIB_COMPLETIONS.find(c => c.name === "move")!.detail.includes("vec"));
  assert.ok(STDLIB_COMPLETIONS.every(c => c.detail));
});

test("formatSource 由入口再导出", () => {
  assert.equal(formatSource("game g 3d").ok, true);
});

test("editor.ts 以 platform=browser 打包且无 typescript 依赖", async () => {
  let esbuild: typeof import("esbuild");
  try {
    esbuild = await import("esbuild");
  } catch {
    return; // esbuild 仅在需要时安装
  }
  const out = await esbuild.build({
    entryPoints: [join(here, "..", "src", "editor.ts")],
    bundle: true,
    platform: "browser",
    format: "esm",
    write: false,
    logLevel: "silent",
  });
  const text = out.outputFiles.map(f => f.text).join("\n");
  assert.ok(!text.includes("typescript"), "产物不应引用 typescript 包");
});
