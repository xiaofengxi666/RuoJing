import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { compileProject, TARGETS } from "../src/api.ts";
import { writeOutputs } from "../src/output.ts";
import { withoutSourceComments } from "./source-helpers.ts";

const data = (name: string) => readFileSync(new URL(`../test-data/${name}`, import.meta.url), "utf8");
const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));

function godot(name: string) {
  const result = compileProject([{ path: name, source: data(name) }], "godot");
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  return { result, file: (path: string) => withoutSourceComments(result.files.find(f => f.path === path)!.content) };
}

test("the godot backend emits a complete project whose behaviour is compiled GDScript", () => {
  const { result, file } = godot("trace-3d.rj");
  assert.deepEqual(result.files.map(f => f.path).sort(), ["README.md", "scenes/main.tscn", "scripts/main.gd", "scripts/main.gd.map", "scripts/rj.gd"]);
  assert.deepEqual(result.seeds.map(f => f.path), ["project.godot"]);
  assert.match(result.seeds[0]!.content, /run\/main_scene="res:\/\/scenes\/main\.tscn"/);
  assert.match(file("scenes/main.tscn"), /path="res:\/\/scripts\/main\.gd"/);
  const main = file("scripts/main.gd");
  assert.match(main, /^extends "res:\/\/scripts\/rj\.gd"$/m);
  // 处理器、函数、胜负条件都是方法；没有把 .rj 源文本带进工程
  assert.match(main, /^func Player_OnUpdate\(E, dt\) -> void:\n\tvar l_v = rj_in_axis2\("move"\)\n\trj_move\(E, rj_mul\(l_v, E\.props\["speed"\]\)\)/m);
  assert.match(main, /^func Player_OnCollide_Coin\(E, dt, O\) -> void:\n\tS\["score"\] = rj_add\(S\["score"\], O\.props\["value"\]\)\n\trj_destroy\(O\)/m);
  assert.match(main, /^func u_bonus\(p_base, p_k\):\n\treturn rj_add\(rj_mul\(p_base, p_k\), 0\.5\)/m);
  assert.match(main, /^func whens_tick\(\) -> void:\n\tif not W\[0\] and \(S\["score"\] >= 14\.0\):/m);
  assert.doesNotMatch(main, /on update|input\.axis2|when score/);
  // 类型过滤、定时器与输入绑定进类型表
  assert.match(main, /"collide": \[\[Player_OnCollide_Coin, "Coin"\], \[Player_OnCollide_Lava, "Lava"\]\]/);
  assert.match(main, /"timer": \[\[0\.5, Spawner_OnTimer\]\]/);
  assert.match(main, /"input": \[\["jump", Player_OnInput_jump\], \["action", Player_OnInput_action\]\]/);
  assert.match(main, /PADS = \["jump", "action"\]/);
  // GDScript 只用制表符缩进
  for (const line of main.split("\n")) assert.doesNotMatch(line, /^ /, line);
  assert.match(file("scripts/rj.gd"), /^func run_trace\(script\):/m);
});

test("non-ASCII names and repeated block locals become valid, unique GDScript identifiers", () => {
  const main = godot("trace-edge.rj").file("scripts/main.gd");
  const functions = [...main.matchAll(/^func (\S+?)\(/gm)].map(m => m[1]!);
  assert.ok(functions.length > 8);
  for (const name of functions) assert.match(name, /^[A-Za-z0-9_]+$/);
  assert.equal(new Set(functions).size, functions.length);
  // 状态与属性名只出现在字符串键里，原样保留
  assert.match(main, /S\["分数"\] = rj_add\(S\["分数"\], 1\.0\)/);
  assert.match(main, /E\.props\["生命"\] = rj_sub\(E\.props\["生命"\], 1\.0\)/);
  // 三个互不相干的块各自声明 k：GDScript 不允许遮蔽，所以逐个改名
  const nested = main.slice(main.indexOf("var l_r = 0.0"));
  assert.match(nested, /var l_k = /);
  assert.match(nested, /var l_k_2 = /);
  assert.match(nested, /var l_k_3 = /);
  // for 编译成 while：终点每轮重新求值（与 Web 生成的 for 同义），continue 之前先推进循环变量
  assert.match(main, /while l_i <= floor\(p_n\):\n(?:\t+.*\n)*?\t+l_i \+= 1\.0\n\t+continue/);
  assert.match(main, /while l_i <= floor\(l_lim\):\n\t+l_lim = rj_sub\(l_lim, 1\.0\)/);
});

test("godot externs need a native implementation and are preloaded when present", () => {
  const source = `game Ext 2d\nextern fn shake(amount: float)\nentity A { on start { shake(1) } }\nspawn A at (0, 0)`;
  const missing = compileProject([{ path: "main.rj", source }], "godot");
  assert.equal(missing.ok, false);
  assert.ok(missing.diagnostics.some(d => d.code === "RJD4001" && /native\/godot\/shake\.gd/.test(d.hint ?? "")));
  const present = compileProject([{ path: "main.rj", source }], "godot", new Set(["shake"]));
  assert.ok(present.ok, JSON.stringify(present.diagnostics));
  const main = present.files.find(f => f.path === "scripts/main.gd")!.content;
  assert.match(main, /^const N_shake = preload\("res:\/\/native\/shake\.gd"\)$/m);
  assert.match(main, /\tN_shake\.shake\(1\.0\)/);
});

test("an unknown target is rejected with the list of available targets", () => {
  assert.deepEqual(TARGETS, ["web", "godot", "cocos", "unreal"]);
  const result = compileProject([{ path: "main.rj", source: "game X 2d" }], "unity");
  assert.equal(result.ok, false);
  assert.deepEqual(result.diagnostics.map(d => [d.code, d.message]), [["RJD4000", "未知目标 unity（当前支持：web/godot/cocos/unreal）"]]);
  // 原型链上的名字不是目标
  assert.equal(compileProject([{ path: "main.rj", source: "game X 2d" }], "constructor").diagnostics[0]!.code, "RJD4000");
});

test("seed files are written once, survive editor rewrites, and never count as drift", () => {
  const root = mkdtempSync(join(tmpdir(), "rj-seed-"));
  try {
    const seeds = new Map([["project.godot", "seed v1"]]);
    assert.deepEqual(writeOutputs(root, new Map([["scripts/main.gd", "one"]]), seeds), ["scripts/main.gd", "project.godot"]);
    assert.deepEqual(Object.keys(JSON.parse(readFileSync(join(root, ".rj-generated.json"), "utf8")).files), ["scripts/main.gd"]);
    writeFileSync(join(root, "project.godot"), "rewritten by the editor");
    assert.deepEqual(writeOutputs(root, new Map([["scripts/main.gd", "two"]]), new Map([["project.godot", "seed v2"]])), ["scripts/main.gd"]);
    assert.equal(readFileSync(join(root, "project.godot"), "utf8"), "rewritten by the editor");
    assert.equal(readFileSync(join(root, "scripts/main.gd"), "utf8"), "two");
    // 生成文件仍受偏离检测保护
    writeFileSync(join(root, "scripts/main.gd"), "hand edited");
    assert.throws(() => writeOutputs(root, new Map([["scripts/main.gd", "three"]]), seeds), /RJD4002/);
    assert.throws(() => writeOutputs(root, new Map([["project.godot", "x"]]), seeds), /Seed collides/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

function run(args: string[]) {
  const result = spawnSync(process.execPath, [cli, ...args], { encoding: "utf8", windowsHide: true });
  assert.equal(result.error, undefined);
  return { status: result.status, data: JSON.parse(result.stdout) };
}

test("the CLI builds a godot project with native code and traces only compiler-generated code", () => {
  const root = mkdtempSync(join(tmpdir(), "rj-godot-cli-"));
  try {
    writeFileSync(join(root, "main.rj"), `game CLI 2d\nextern fn shake(amount: float)\nentity A { on start { shake(1) } }\nspawn A at (0, 0)`);
    mkdirSync(join(root, "native", "godot"), { recursive: true });
    const native = "static func shake(amount):\n\tpass\n";
    writeFileSync(join(root, "native", "godot", "shake.gd"), native);
    const built = run(["build", root, "--target", "godot"]);
    assert.equal(built.status, 0, JSON.stringify(built.data));
    assert.equal(built.data.target, "godot");
    const out = join(root, "export", "godot");
    assert.equal(readFileSync(join(out, "native", "shake.gd"), "utf8"), native);
    assert.ok(existsSync(join(out, "project.godot")) && existsSync(join(out, "scripts", "rj.gd")));
    // Web 目标没有这个 extern 的实现：照常拒绝
    assert.ok(run(["build", root, "--target", "web"]).data.diagnostics.some((d: { code: string }) => d.code === "RJD4001"));
    // 含 extern 的工程不在 Node 里执行手写代码
    const traced = run(["trace", root, "--out", join(root, "web.json")]);
    assert.equal(traced.status, 1);
    assert.equal(traced.data.skipped, "extern");
    assert.equal(existsSync(join(root, "web.json")), false);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

// 真实引擎一致性：需要 Godot 4（环境变量 GODOT 指向可执行文件），没有时跳过。
const engine = process.env.GODOT;
for (const name of ["trace-2d.rj", "trace-3d.rj", "trace-edge.rj", "trace-anim.rj", "trace-tree.rj"]) {
  test(`real Godot replays ${name} with the same logic trace as the web build`, { skip: !engine || !existsSync(engine) ? "set GODOT to a Godot 4 executable" : false, timeout: 240_000 }, () => {
    const root = mkdtempSync(join(tmpdir(), "rj-godot-real-"));
    try {
      writeFileSync(join(root, "main.rj"), data(name));
      assert.equal(run(["build", root, "--target", "godot"]).status, 0);
      const [web, native, script] = ["web.json", "godot.json", "script.json"].map(file => join(root, file).replaceAll("\\", "/"));
      const traced = run(["trace", root, "--out", web!, "--script-out", script!]);
      assert.equal(traced.status, 0, JSON.stringify(traced.data));
      assert.equal(traced.data.frames, 500);
      const out = join(root, "export", "godot");
      const imported = spawnSync(engine!, ["--headless", "--path", out, "--import"], { encoding: "utf8", windowsHide: true });
      const played = spawnSync(engine!, ["--headless", "--path", out, "--", `--rj-trace=${script}`, `--rj-out=${native}`], { encoding: "utf8", windowsHide: true });
      const log = imported.stdout + imported.stderr + played.stdout + played.stderr;
      assert.doesNotMatch(log, /SCRIPT ERROR|Parse Error|ERROR:/, log);
      assert.equal(played.status, 0, log);
      const compared = run(["compare", web!, native!]);
      assert.equal(compared.status, 0, JSON.stringify(compared.data));
      assert.deepEqual([compared.data.ok, compared.data.frames, compared.data.a, compared.data.b], [true, 500, "dsl-web", "dsl-godot"]);
      assert.ok(compared.data.maxDelta < 1e-12);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });
}
