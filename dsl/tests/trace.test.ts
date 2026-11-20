import { test } from "node:test";
import assert from "node:assert/strict";
import { compileProject } from "../src/api.ts";
import { compareTraces, webTrace } from "../src/trace.ts";
import type { Trace, TraceScript } from "../src/trace.ts";

type Frame = { t: number; phase: string; result: string; S: Record<string, unknown>; E: { type: string; p: number[] }[] };

async function trace(source: string, script: TraceScript): Promise<{ frames: Frame[]; main: string; raw: Trace }> {
  const result = compileProject([{ path: "main.rj", source }]);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const raw = await webTrace(result.files.map(f => [f.path, f.content] as [string, string]), script);
  return { frames: raw.frames as Frame[], main: result.files.find(f => f.path === "src/main.js")!.content, raw };
}

const COINS = `game Coins 2d
state score: int = 0
entity Player {
  collider box { width 0.9 height 0.9 }
  on update { move(input.axis2("move") * 4) }
  on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin { collider sphere { radius 0.35 trigger } }
spawn Player at (0, 0)
spawn Coin at (2, 0)
spawn Coin at (4, 0)
when score >= 2 { end(win, "done") }`;

test("a scripted trace covers pickup, ending and restart, and replays identically", async () => {
  const script: TraceScript = { steps: [{ frames: 5 }, { move: [1, 0], frames: 80 }, { frames: 5, restart: true }, { move: [1, 0], frames: 40 }] };
  const first = await trace(COINS, script);
  const second = await trace(COINS, script);
  assert.deepEqual(first.raw, second.raw);
  const frames = first.frames;
  assert.equal(frames.length, 130);
  assert.deepEqual(frames[4]!.S, { score: 0 });
  const won = frames.findIndex(f => f.phase === "over");
  assert.ok(won > 5 && won < 85, `expected a natural win, got frame ${won}`);
  assert.equal(frames[won]!.result, "win");
  assert.equal(frames[84]!.E.length, 1, "both coins are gone after the win");
  // 结算后逻辑冻结；重开后状态、时间和金币都恢复
  assert.deepEqual(frames[84]!.E[0]!.p, frames[won]!.E[0]!.p);
  assert.deepEqual(frames[85]!.S, { score: 0 });
  assert.equal(frames[85]!.phase, "playing");
  assert.equal(frames[85]!.E.length, 3);
  assert.ok(frames[85]!.t < 0.05);
  assert.equal(frames.at(-1)!.S.score, 1);
});

test("runtime semantics that the first backend got wrong stay fixed", async () => {
  const { frames, main } = await trace(`game Fix 3d
state base: int = 3
state derived: int = base * 2
state v: vec3 = (1, 2, 3)
state hits: int = 0
state height: float = 0
entity A {
  collider box { width 1 height 1 depth 1 }
  rigidbody { gravity false }
  on update { v.x += 1; height = position.y }
  on collide(o: entity) { if o != self { hits += 1 } }
}
entity B { collider box { width 1 height 1 depth 1 trigger } }
spawn A at (0, 0, 0)
spawn B at (0.5, 0, 0)
ui { text "x {v.x}" at topLeft }`, { steps: [{ frames: 5 }, { frames: 3, restart: true }] });
  // 后面的 state 可以引用前面的 state
  assert.equal(frames[0]!.S.derived, 6);
  // `o: entity` 匹配任意实体；实体按引用比较，不同实体不相等
  assert.equal(frames[0]!.S.hits, 1);
  // gravity false 关闭重力
  assert.equal(frames[4]!.S.height, 0);
  // 改过分量的向量状态在重开后回到初值
  assert.deepEqual(frames[4]!.S.v, [6, 2, 3]);
  assert.deepEqual(frames[7]!.S.v, [4, 2, 3]);
  // UI 插值里的向量成员按向量访问，而不是当成实体属性
  assert.match(main, /\(S\.v\.x\)/);
  assert.doesNotMatch(main, /props\.x/);
});

test("fixed seeds make runtime randomness reproducible and seed-dependent", async () => {
  const source = `game Rand 2d
state roll: float = 0
state pick: int = 0
entity Dice { on update { roll = rand(); pick = randi(1, 6) } }
spawn Dice at (0, 0)`;
  const one = await trace(source, { seed: 7, steps: [{ frames: 6 }] });
  const same = await trace(source, { seed: 7, steps: [{ frames: 6 }] });
  const other = await trace(source, { seed: 8, steps: [{ frames: 6 }] });
  assert.deepEqual(one.raw, same.raw);
  assert.notDeepEqual(one.frames.map(f => f.S.roll), other.frames.map(f => f.S.roll));
  assert.equal(new Set(one.frames.map(f => f.S.roll)).size, 6);
  for (const f of one.frames) assert.ok(Number.isInteger(f.S.pick) && (f.S.pick as number) >= 1 && (f.S.pick as number) <= 6);
});

test("trace comparison pinpoints the first divergence and tolerates last-bit rounding", () => {
  const frame = (x: number, extra: object = {}) => ({ t: 0.1, phase: "playing", S: { score: 1 }, E: [{ id: 1, type: "P", p: [x, 0, 0] }], ...extra });
  const base: Trace = { runtime: "a", frames: [frame(1), frame(2)] };
  assert.deepEqual(compareTraces(base, { runtime: "b", frames: [frame(1), frame(2)] }), { ok: true, frames: 2, maxDelta: 0 });
  const rounded = compareTraces(base, { runtime: "b", frames: [frame(1), frame(2 + 4e-16)] });
  assert.ok(rounded.ok && rounded.maxDelta > 0 && rounded.maxDelta < 1e-15);
  const moved = compareTraces(base, { runtime: "b", frames: [frame(1), frame(2.001)] });
  assert.equal(moved.ok, false);
  assert.deepEqual(moved.mismatch, { frame: 1, path: ".E[0].p[0]", a: 2, b: 2.001 });
  const phase = compareTraces(base, { runtime: "b", frames: [frame(1, { phase: "over" }), frame(2)] });
  assert.deepEqual(phase.mismatch, { frame: 0, path: ".phase", a: "playing", b: "over" });
  const missing = compareTraces(base, { runtime: "b", frames: [frame(1), { ...frame(2), E: [] }] });
  assert.deepEqual(missing.mismatch, { frame: 1, path: ".E.length", a: 1, b: 0 });
  assert.equal(compareTraces(base, { runtime: "b", frames: [frame(1)] }).mismatch?.path, "frames.length");
  // 数字与同值字符串不算相同
  assert.equal(compareTraces({ runtime: "a", frames: [{ v: 1 }] }, { runtime: "b", frames: [{ v: "1" }] }).ok, false);
});
