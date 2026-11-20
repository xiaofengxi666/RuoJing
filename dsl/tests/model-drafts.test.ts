// 真实模型运行里首次检查失败的源码（test-data/model-drafts/*.rj，原样保存）。
// 每份配一个 .fixed.rj：只按第一次检查给出的诊断提示修改。断言三件事：
// 1. 第一次检查把每个问题都报出来，且每条都带提示；
// 2. 按提示改一轮后没有任何错误和警告；
// 3. 改好的游戏真的能玩到胜利，重开后恢复——提示没有把人引向能编译但玩不了的写法。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compileProject } from "../src/api.ts";
import { webTrace } from "../src/trace.ts";

const read = (name: string) => readFileSync(new URL(`../test-data/model-drafts/${name}`, import.meta.url), "utf8");
const compile = (source: string) => compileProject([{ path: "main.rj", source }], "web");

type Frame = { phase: string; S: Record<string, unknown>; E: { type: string }[] };

const drafts: { name: string; expected: string[] }[] = [
  // 第 1 阶段：把 material Ground 当实体 spawn
  { name: "stage1-collect-three", expected: ["error RJD2003 L16"] },
  // 预跑：自己维护 time/phase、函数从不调用、ui 里写 if、重复生成玩家
  { name: "preflight3-collect-three", expected: [
    "error RJD2001 L7", "error RJD2103 L62", "error RJD2103 L76", "error RJD1100 L87",
    "warning RJD3021 L50", "warning RJD3020 L60", "warning RJD3020 L66", "warning RJD3020 L74",
  ] },
];

for (const { name, expected } of drafts) {
  test(`${name}: the first check reports every problem with a hint`, () => {
    const result = compile(read(`${name}.rj`));
    assert.equal(result.ok, false);
    assert.deepEqual(result.diagnostics.map(d => `${d.severity} ${d.code} L${d.line}`).sort(), [...expected].sort());
    for (const d of result.diagnostics) assert.ok(d.hint, `${d.code} L${d.line} has no hint`);
  });

  test(`${name}: applying the hints once compiles cleanly and plays to a win`, async () => {
    const result = compile(read(`${name}.fixed.rj`));
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
    assert.deepEqual(result.diagnostics, []);
    const files = result.files.map(f => [f.path, f.content] as [string, string]);
    const frames = (await webTrace(files, { seed: 1, hz: 60, steps: [
      { frames: 5 },
      { move: [1, 0], frames: 150 },
      { frames: 5, restart: true },
    ] })).frames as Frame[];
    const won = frames.find(f => f.phase === "over");
    assert.ok(won, "never reached the end screen");
    assert.equal(won.S.score, 3);
    assert.equal(won.E.filter(e => e.type === "Player").length, 1, "exactly one player");
    const last = frames[frames.length - 1]!;
    assert.equal(last.phase, "playing");
    assert.equal(last.S.score, 0);
  });
}
