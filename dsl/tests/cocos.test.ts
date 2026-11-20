// Cocos 后端：生成物结构、语法可编译性（TypeScript transpile）、诊断与种子文件。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
import { compileProject } from "../src/api.ts";

const coin = readFileSync(new URL("../test-data/coin.rj", import.meta.url), "utf8");
const trace2d = readFileSync(new URL("../test-data/trace-2d.rj", import.meta.url), "utf8");

function compile(source: string, target = "cocos", natives: Set<string> = new Set()) {
  return compileProject([{ path: "main.rj", source }], target, natives);
}

function assertTsSyntax(files: { path: string; content: string }[]) {
  for (const f of files.filter(f => f.path.endsWith(".ts"))) {
    const out = ts.transpileModule(f.content, {
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, experimentalDecorators: true },
      reportDiagnostics: true, fileName: f.path,
    });
    const errors = (out.diagnostics ?? []).filter(d => d.category === ts.DiagnosticCategory.Error);
    assert.deepEqual(errors.map(d => `${f.path}: ${ts.flattenDiagnosticMessageText(d.messageText, " ")}`), []);
  }
}

test("cocos emits a Creator project with deterministic metas and seed files", () => {
  const result = compile(coin);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const paths = result.files.map(f => f.path);
  for (const name of ["assets/scripts/rjcore.ts", "assets/scripts/rj.ts", "assets/scripts/main.ts",
    "assets/scripts/main.ts.map", "assets/scripts/rjcore.ts.meta", "assets/scripts/rj.ts.meta", "assets/scripts/main.ts.meta"]) {
    assert.ok(paths.includes(name), `missing ${name}`);
  }
  const seeds = result.seeds.map(f => f.path);
  for (const name of ["package.json", "tsconfig.json", ".gitignore", "assets/scenes/main.scene", "assets/scenes/main.scene.meta"]) {
    assert.ok(seeds.includes(name), `missing seed ${name}`);
  }
  const scene = result.seeds.find(f => f.path === "assets/scenes/main.scene")!.content;
  // 内置资源锚点：代码动态创建的标准材质/贴图必须被场景静态引用才会打进构建包
  assert.ok(scene.includes("620b6bf3-0369-4560-837f-2a2c00b73c26"), "standard-material missing");
  assert.ok(scene.includes("57520716-48c8-4a19-8acf-41c9f8777fb0@f9941"), "default_sprite missing");
  assert.ok(scene.includes("f0416e68-0200-4b77-a926-4f9d16e494da"), "ui-graphics-material missing");
  const again = compile(coin);
  assert.deepEqual(again.files, result.files, "两次编译的生成物（含 meta uuid）必须一致");
  assertTsSyntax(result.files);
});

test("cocos main.ts bootstraps RjMain and reuses the shared pure-logic runtime", () => {
  const result = compile(coin);
  const main = result.files.find(f => f.path === "assets/scripts/main.ts")!.content;
  assert.match(main, /@ccclass\('RjMain'\)/);
  assert.match(main, /Director\.EVENT_AFTER_SCENE_LAUNCH/);
  assert.match(main, /__ruojingTrace/);
  assert.match(main, /dsl-ready/);
  assert.match(main, /stepPhysics\(G, dt/);
  const core = result.files.find(f => f.path === "assets/scripts/rjcore.ts")!.content;
  assert.ok(core.includes("export function add(a, b)"), "共享数值助手必须原样复用");
  assert.ok(!core.includes("document"), "纯逻辑段不得引用 DOM");
  const rj = result.files.find(f => f.path === "assets/scripts/rj.ts")!.content;
  assert.match(rj, /from 'cc'/);
  assert.match(rj, /primitives\.box/);
});

test("cocos 2d uses the 2d physics and UI canvas", () => {
  const result = compile(trace2d);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const main = result.files.find(f => f.path === "assets/scripts/main.ts")!.content;
  assert.match(main, /stepPhysics2d\(G, dt/);
  assert.match(main, /H\.build2d/);
  assertTsSyntax(result.files);
});

test("cocos rejects a missing extern implementation with RJD4001", () => {
  const source = `game X 2d
extern fn shake(amount: float)
entity Player {
  mesh box { width 1 height 1 }
  on update { shake(1) }
}
spawn Player at (0, 0)`;
  const missing = compile(source);
  assert.equal(missing.ok, false);
  assert.equal(missing.diagnostics[0]!.code, "RJD4001");
  const present = compile(source, "cocos", new Set(["shake"]));
  assert.ok(present.ok, JSON.stringify(present.diagnostics));
  const main = present.files.find(f => f.path === "assets/scripts/main.ts")!.content;
  assert.match(main, /import { shake as n_shake } from '\.\/native\/shake';/);
  assert.match(main, /n_shake\(1\)/);
  assertTsSyntax(present.files);
});

test("cocos rejects sprite meshes in 3d with RJD4003 instead of a broken project", () => {
  const source = `game X 3d
entity Tree {
  mesh sprite { path "assets/tree.png" size 2 }
}
spawn Tree at (0, 0, 0)`;
  const result = compile(source);
  assert.equal(result.ok, false);
  assert.equal(result.diagnostics[0]!.code, "RJD4003");
  assert.equal(result.files.length, 0);
});