// Unreal 后端：生成物结构、诊断、C++ 关键代码形态与种子工程文件。
// 真实 Build.bat 编译由 core 侧验收脚本完成（需要本机安装 UE5），这里验证编译器输出本身。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compileProject } from "../src/api.ts";
import { ueModule } from "../src/gen/ue.ts";

const coin = readFileSync(new URL("../test-data/coin.rj", import.meta.url), "utf8");
const trace2d = readFileSync(new URL("../test-data/trace-2d.rj", import.meta.url), "utf8");
const traceAnim = readFileSync(new URL("../test-data/trace-anim.rj", import.meta.url), "utf8");

function compile(source: string, natives: Set<string> = new Set()) {
  return compileProject([{ path: "main.rj", source }], "unreal", natives);
}

test("ueModule produces valid C++ identifiers like the unreal adapter", () => {
  assert.equal(ueModule("CoinRun"), "CoinRun");
  assert.equal(ueModule("金币收集"), "RuoJingGame");
  assert.equal(ueModule("3d game"), "RuoJing3dgame");
  assert.equal(ueModule("my-game 2"), "mygame2");
});

test("unreal emits a UBT project with runtime sources and seed files", () => {
  const result = compile(coin);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const paths = result.files.map(f => f.path);
  for (const name of ["RjValue.h", "RjRuntime.h", "RjRuntime.cpp", "RjGame.h", "RjGame.cpp", "RjGame.cpp.map", "RjGameData.cpp", "RjGameData.cpp.map", "RjGameLogic.h"]) {
    assert.ok(paths.includes(`Source/RuoJingGame/${name}`), `missing ${name}`);
  }
  const seeds = result.seeds.map(f => f.path);
  for (const name of ["RuoJingGame.uproject", "Source/RuoJingGame.Target.cs", "Source/RuoJingGameEditor.Target.cs",
    "Source/RuoJingGame/RuoJingGame.Build.cs", "Source/RuoJingGame/RuoJingGame.cpp", "Config/DefaultEngine.ini"]) {
    assert.ok(seeds.includes(name), `missing seed ${name}`);
  }
  const ini = result.seeds.find(f => f.path === "Config/DefaultEngine.ini")!.content;
  assert.match(ini, /GlobalDefaultGameMode=\/Script\/RuoJingGame\.RjGameMode/);
  const main = result.files.find(f => f.path.endsWith("RjGame.cpp"))!.content;
  const data = result.files.find(f => f.path.endsWith("RjGameData.cpp"))!.content;
  assert.match(data, /void ARjGame::SetupData\(\)/);
  assert.match(data, /ARjRuntime\* R = this;/);
  assert.match(main, /ARjRuntime\* SpawnRjGame\(UWorld\* World\)/);
  const runtime = result.files.find(f => f.path.endsWith("RjRuntime.cpp"))!.content;
  assert.ok(runtime.includes("StepPhysics"), "AABB 物理必须随工程导出");
  assert.ok(runtime.includes("RjAnimDef") || runtime.includes("StepAnims"), "动画支持必须随工程导出");
});

test("unreal handlers compile to RJValue functions with proper call shapes", () => {
  const result = compile(coin);
  const main = result.files.find(f => f.path.endsWith("RjGame.cpp"))!.content;
  assert.match(main, /RJValue Player_OnUpdate\(ARjRuntime\* R, RJEntity\* E, double dt, RJEntity\* O\)/);
  assert.match(main, /R->InAxis2\(RJStr\(TEXT\("move"\)\)\)/);
  assert.match(main, /R->ActMove\(E, RJMul\(/);
  assert.match(main, /RJGet\(R->S, TEXT\("score"\)\) = RJAdd/);
  assert.match(main, /R->EndGame\(RJStr\(TEXT\("win"\)\)/);
  // 向量分量读取与赋值都是左值形式
  assert.doesNotMatch(main, /\+==/);
});

test("unreal 2d and animation declarations keep track data and physics flavour", () => {
  const flat = compile(trace2d);
  assert.ok(flat.ok, JSON.stringify(flat.diagnostics));
  const main2d = flat.files.find(f => f.path.endsWith("RjGameData.cpp"))!.content;
  assert.match(main2d, /DIM = TEXT\("2d"\)/);
  assert.match(main2d, /EXT\.W = /);
  const anim = compile(traceAnim);
  assert.ok(anim.ok, JSON.stringify(anim.diagnostics));
  const main = anim.files.find(f => f.path.endsWith("RjGameData.cpp"))!.content;
  assert.match(main, /FRJAnimDef A;/);
  assert.match(main, /A\.HasRot = true;/);
  assert.match(main, /A\.Rot\.T = \{/);
  assert.match(anim.files.find(f => f.path.endsWith("RjGame.cpp"))!.content, /R->AnimPlay/);
});

test("unreal rejects unsupported shapes and missing externs with clear diagnostics", () => {
  const torus = compile(`game X 3d
entity Coin { mesh torus { radius 0.5 tube 0.1 } }
spawn Coin at (0, 0, 0)`);
  assert.equal(torus.ok, false);
  assert.equal(torus.diagnostics[0]!.code, "RJD4003");
  const sprite = compile(`game X 2d
entity Tree { mesh sprite { path "assets/t.png" size 2 } }
spawn Tree at (0, 0)`);
  assert.equal(sprite.ok, false);
  assert.equal(sprite.diagnostics[0]!.code, "RJD4003");
  const extern = compile(`game X 2d
extern fn shake(amount: float)
entity Player { mesh box { width 1 height 1 } on update { shake(1) } }
spawn Player at (0, 0)`);
  assert.equal(extern.ok, false);
  assert.equal(extern.diagnostics[0]!.code, "RJD4001");
  const present = compile(`game X 2d
extern fn shake(amount: float)
entity Player { mesh box { width 1 height 1 } on update { shake(1) } }
spawn Player at (0, 0)`, new Set(["shake"]));
  assert.ok(present.ok, JSON.stringify(present.diagnostics));
  assert.match(present.files.find(f => f.path.endsWith("RjGameLogic.h"))!.content,
    /extern RJValue n_shake\(ARjRuntime\* R, const TArray<RJValue>& Args\);/);
});

test("unreal binds generated texture materials and warns about model import requirements", () => {
  const result = compile(`game X 3d
material Rock { color #888 texture "assets/rock.png" }
entity Ground { mesh plane { width 10 height 10 material Rock } }
entity Tree { mesh model { path "assets/tree.glb" } }
spawn Ground at (0, 0, 0)
spawn Tree at (1, 0, 0)`);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const codes = result.diagnostics.filter(d => d.severity !== "error").map(d => d.code);
  assert.ok(codes.includes("RJD4004"), "model 应说明导入要求");
  assert.ok(!result.diagnostics.some(d => d.message.includes("按纯色渲染")));
  const data = result.files.find(f => f.path.endsWith("RjGameData.cpp"))!.content;
  assert.match(data, /M\.Asset = TEXT\("\/Game\/RuoJing\/Materials\/M_Rock_[a-f0-9_]+\.M_Rock_[a-f0-9_]+"\)/);
});
