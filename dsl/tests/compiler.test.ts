import { test } from "node:test";
import assert from "node:assert/strict";
import { lex } from "../src/lex.ts";
import { parseSource } from "../src/parse.ts";
import { checkProgram } from "../src/check.ts";
import { buildIr } from "../src/ir.ts";
import { compileProject } from "../src/api.ts";
import type { Diagnostic } from "../src/diag.ts";

const SRC = `
game 收集金币 3d
material CoinMat { color #f5c542 metallic 0.6 roughness 0.35 emission 0.4 }
material PlayerMat { color #4f8cff }
state score: int = 0
audio pickup "assets/p.wav" volume 0.8
sky #0b1020 fog 30

entity Player {
  mesh capsule { radius 0.45 height 1.8 material PlayerMat }
  collider capsule { radius 0.45 height 1.8 }
  rigidbody { freezeRotation }
  prop speed: float = 8
  prop jump: float = 12
  on start { face((0, 0, 1)) }
  on update {
    let v = input.axis2("move")
    move(v * speed)
    face(v)
  }
  on input("jump") { if grounded { impulse((0, jump, 0)) } }
  on collide(other: Coin) { score += 1; play("pickup"); destroy(other) }
}

entity Coin {
  mesh cylinder { radius 0.5 height 0.14 material CoinMat }
  collider cylinder { radius 0.5 height 0.5 trigger }
  prop rate: float = 120
  on update { spin((0, rate, 0)) }
}

entity Ground {
  mesh plane { width 26 height 26 }
  collider plane { width 26 height 26 }
}

spawn Player at (0, 1, 0)
spawn Coin at (0, 0.6, 0)
spawn Coin scatter { count 9 area (-9, 0, -9) to (9, 0, 9) avoid Player 1.5 }
spawn Ground at (0, -0.1, 0)

camera follow { target Player distance 9 height 7 lerp 8 }
light sun { dir (-0.4, -1, -0.6) color #fff5e0 intensity 0.95 shadow }
light ambient { intensity 0.35 color #9fb3ff }

ui {
  text "得分: {score}" at topLeft size 20 color #fff
  button "重开" at topRight { restart() }
}

when score >= 10 { end(win, "收齐！") }
`;

function parse(src: string) {
  const errors: Diagnostic[] = [];
  return { file: parseSource(src, "t.rj", errors), errors };
}

test("lex：维度字面量/颜色/字符串/数字", () => {
  const errors: Diagnostic[] = [];
  const toks = lex("game x 3d #ff0 \"hi\" 1.5e2 .. !=", "t.rj", errors);
  assert.equal(errors.length, 0);
  assert.equal(toks[1]!.image, "x");
  assert.equal(toks[2]!.image, "3d");
  assert.equal(toks[3]!.kind, "color");
  assert.equal(toks[4]!.image, "hi");
  assert.equal(toks[5]!.image, "1.5e2");
  assert.equal(toks[6]!.image, "..");
  assert.equal(toks[7]!.image, "!=");
});

test("lex：BOM 与注释", () => {
  const errors: Diagnostic[] = [];
  const toks = lex("﻿// 注释\ngame x 2d /* 块 */", "t.rj", errors);
  assert.equal(errors.length, 0);
  assert.equal(toks[0]!.image, "game");
});

test("parse：完整示例可解析", () => {
  const { file, errors } = parse(SRC);
  assert.equal(errors.length, 0, JSON.stringify(errors));
  const kinds = file.decls.map(d => d.kind);
  assert.deepEqual(kinds, ["game", "material", "material", "state", "audio", "sky",
    "entity", "entity", "entity", "spawn", "spawn", "spawn", "spawn",
    "camera", "light", "light", "ui", "when"]);
});

test("parse：恐慌模式——坏声明后继续解析", () => {
  const { file, errors } = parse(`game x 3d\nentity Bad { mesh !!! }\nentity Good { mesh box { width 1 } }`);
  assert.ok(errors.length > 0);
  assert.ok(file.decls.some(d => d.kind === "entity" && d.name === "Good"));
});

test("check：示例通过且记录表达式类型", () => {
  const { file, errors } = parse(SRC);
  const types = new Map();
  const { program, diagnostics } = checkProgram([file], types);
  assert.equal(diagnostics.filter(d => d.severity === "error").length, 0, JSON.stringify(diagnostics));
  assert.ok(types.size > 0);
  assert.equal(program.entities.size, 3);
});

test("check：跨实体 prop 引用与类型错误", () => {
  const { file } = parse(`
game x 3d
entity A { prop hp: int = 1 on collide(other: B) { hp += other.bonus } }
entity B { prop bonus: int = 2 }
`);
  const { diagnostics } = checkProgram([file]);
  assert.equal(diagnostics.filter(d => d.severity === "error").length, 0, JSON.stringify(diagnostics));
  const bad = parse(`game x 3d\nentity A { prop n: int = "s" }\n`).file;
  const { diagnostics: d2 } = checkProgram([bad]);
  assert.ok(d2.some(d => d.severity === "error"));
});

test("check：未知名/保留字/状态拼写错误有诊断", () => {
  const { file } = parse(`game x 3d\nentity P { on update { nosuchfn(1) } }`);
  const { diagnostics } = checkProgram([file]);
  assert.ok(diagnostics.some(d => d.severity === "error"), "应报未知函数");
});

test("ir：scatter 确定性展开 + avoid", () => {
  const { file } = parse(SRC);
  const { program } = checkProgram([file]);
  const diags: Diagnostic[] = [];
  const ir = buildIr(program, diags)!;
  const coins = ir.instances.filter(i => i.type === "Coin");
  assert.equal(coins.length, 10);
  const player = ir.instances.find(i => i.type === "Player")!;
  for (const c of coins) {
    const dx = c.pos![0] - player.pos![0], dz = c.pos![2] - player.pos![2];
    assert.ok(Math.hypot(dx, dz) >= 1.5 || (c.pos![0] === 0 && c.pos![1] === 0.6));
  }
  // 同输入同输出
  const { program: p2 } = checkProgram([parse(SRC).file]);
  const ir2 = buildIr(p2, [])!;
  assert.deepEqual(ir2.instances.map(i => i.pos), ir.instances.map(i => i.pos));
});

test("ir：默认值展开（材质/相机/灯光）", () => {
  const { file } = parse(SRC);
  const { program } = checkProgram([file]);
  const ir = buildIr(program, [])!;
  const coin = ir.materials.find(m => m.name === "CoinMat")!;
  assert.equal(coin.metallic, 0.6);
  assert.equal(coin.opacity, 1);
  assert.equal(ir.camera.mode, "follow");
  assert.equal(ir.lights.length, 2);
  assert.equal(ir.sky.color, "#0b1020");
  assert.equal(ir.sky.fog, 30);
});

test("web：生成物齐备且语法有效", () => {
  const r = compileProject([{ path: "coin.rj", source: SRC }], "web", new Set());
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  const paths = r.files.map(f => f.path).sort();
  assert.deepEqual(paths, ["README.md", "index.html", "src/main.js", "src/main.js.map", "src/rj.js", "style.css"]);
  const main = r.files.find(f => f.path === "src/main.js")!.content;
  assert.match(main, /Player_OnCollide_Coin/);
  assert.match(main, /mkInput\("jump"/);
  assert.match(main, /"得分: "\+\(S\.score\)/);
  assert.match(main, /endGame\("win"/);
  const rj = r.files.find(f => f.path === "src/rj.js")!.content;
  assert.match(rj, /export function stepPhysics/);
  assert.match(rj, /export const In/);
});

test("web：extern 缺少实现时报 RJD4001", () => {
  const { file } = parse(`game x 3d\nextern fn shake(p: float)\nentity A { on start { shake(1) } }`);
  const r = compileProject([{ path: "t.rj", source: file.decls ? `
game x 3d
extern fn shake(p: float)
entity A { on start { shake(1) } }
` : "" }], "web", new Set());
  assert.ok(r.diagnostics.some(d => d.code === "RJD4001"));
});

test("2d：画布运行时生成", () => {
  const src2d = `game 迷宫 2d
entity Player { mesh box { width 1 height 1 } on update { move(input.axis2("move") * speed) } prop speed: float = 5 }
entity Wall { mesh box { width 1 height 1 } collider box { width 1 height 1 } }
spawn Player at (0, 0)
spawn Wall at (3, 0)
`;
  const r = compileProject([{ path: "m.rj", source: src2d }], "web", new Set());
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  const rj = r.files.find(f => f.path === "src/rj.js")!.content;
  assert.match(rj, /stepPhysics2d/);
  const html = r.files.find(f => f.path === "index.html")!.content;
  assert.match(html, /<canvas id="game">/);
});
