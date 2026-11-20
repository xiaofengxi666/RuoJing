import { test } from "node:test";
import assert from "node:assert/strict";
import { outline } from "../src/api.ts";
import { parseSource } from "../src/parse.ts";
import { parseTypeScript } from "../src/typescript.ts";
import { planPropertyEdit } from "../src/property-edit.ts";

const parser: typeof parseSource = (source, file, diagnostics) =>
  file.endsWith(".rj.ts") ? parseTypeScript(source, file, diagnostics) : parseSource(source, file, diagnostics);
const main = `game Trial 2d
entity Player {
  prop speed: float = 6
  prop jump: float = +9.5 // 起跳
  prop reach: float = 2 * 3
  prop tag: string = "p1"
}
`;
const actors = `prefab Drift { prop drift: float = (-2) }\r\nentity Rival { prop speed: float = 6 }\r\n`;
const inputs = [{ path: "main.rj", source: main }, { path: "actors.rj", source: actors }];
const apply = (source: string, edits: { offset: number; before: string; after: string }[]) => {
  let bytes = Buffer.from(source);
  for (const edit of edits) {
    assert.equal(bytes.subarray(edit.offset, edit.offset + edit.before.length).toString(), edit.before);
    bytes = Buffer.concat([bytes.subarray(0, edit.offset), Buffer.from(edit.after), bytes.subarray(edit.offset + edit.before.length)]);
  }
  return bytes.toString();
};

test("outline shows numeric literal values and marks props that need text editing", () => {
  const text = outline([...inputs, { path: "extra.rj.ts", source: "class Probe { range = 4; }\n" }], parser).text;
  assert.match(text, /^entity Player \{ prop speed = 6 \| prop jump = 9\.5 \| prop reach \[文本编辑\] \| prop tag \[文本编辑\] \}$/m);
  assert.match(text, /^prefab Drift \{ prop drift = -2 \}$/m);
  assert.match(text, /^entity Probe \{ prop range \[文本编辑\] \}$/m);
});

test("a batch is planned against one snapshot and compiled once across files", () => {
  const plan = planPropertyEdit({ inputs, natives: [], edits: [
    { target: "Player.speed", expected: 6, value: 7.5 }, { target: "Player.jump", expected: 9.5, value: -3 },
    { target: "Drift.drift", expected: -2, value: 3 },
  ] }, parser);
  assert.equal(plan.ok, true);
  const files = Object.fromEntries(plan.files!.map(file => [file.path, file.edits]));
  assert.deepEqual(Object.keys(files).sort(), ["actors.rj", "main.rj"]);
  assert.equal(apply(main, files["main.rj"]!), main.replace("= 6\n", "= 7.5\n").replace("+9.5", "-3"));
  assert.equal(apply(actors, files["actors.rj"]!), actors.replace("(-2)", "(3)"));
});

test("one bad item rejects the whole batch and names every failing item", () => {
  const edits = [
    { target: "Player.speed", expected: 6, value: 7 }, { target: "Player.reach", expected: 6, value: 5 },
    { target: "Rival.speed", expected: 5, value: 4 }, { target: "Player.speed", expected: 6, value: 8 },
  ];
  assert.throws(() => planPropertyEdit({ inputs, natives: [], edits }, parser), (error: Error) => {
    assert.match(error.message, /第 2 项：Player\.reach 不是数值字面量/);
    assert.match(error.message, /第 3 项：Rival\.speed 旧值不符：实际 6，预期 5/);
    assert.match(error.message, /第 4 项：Player\.speed 在同一次调用里出现了多次/);
    assert.match(error.message, /全部未写入$/);
    return true;
  });
  assert.throws(() => planPropertyEdit({ inputs, natives: [], edits: [] }, parser), /至少需要一项/);
  // 单项时不加序号，保持原有的报错文字
  assert.throws(() => planPropertyEdit({ inputs, natives: [], edits: [edits[2]!] }, parser), /^Error: Rival\.speed 旧值不符：实际 6，预期 5$/);
});

test("a batch whose combined result does not compile yields no usable plan", () => {
  const guarded = [{ path: "main.rj", source: `game Trial 2d\nentity Coin { prop value: int = 1 prop bonus: int = 2 }\n` }];
  const plan = planPropertyEdit({ inputs: guarded, natives: [], edits: [
    { target: "Coin.value", expected: 1, value: 3 }, { target: "Coin.bonus", expected: 2, value: 2.5 },
  ] }, parser);
  assert.equal(plan.ok, false);
  assert.ok(plan.diagnostics.some(item => item.severity === "error"));
});

test("global state initial values are listed and edited by bare name alongside props", () => {
  const source = `state lives: int = 3
state drift: float = (-1.5)
state spawnRate: float = 0.5 * 2
state origin: vec2 = (0, 0)
state ticks: int
entity state { prop lives: float = 9 }
`;
  const files = [{ path: "state.rj", source }, ...inputs];
  const text = outline(files, parser).text;
  assert.match(text, /^state lives: int = 3$/m);
  assert.match(text, /^state drift: float = -1\.5$/m);
  assert.match(text, /^state spawnRate: float \[文本编辑\]$/m);
  assert.match(text, /^state origin: vec2 \[文本编辑\]$/m);
  assert.match(text, /^state ticks: int$/m);
  assert.match(outline([{ path: "extra.rj.ts", source: `game("T", "2d");\nlet bonus: number = 4;\n` }], parser).text, /^state bonus: float \[文本编辑\]$/m);
  // 一段是全局状态，两段是实体属性；名为 state 的实体不会和状态混淆
  const plan = planPropertyEdit({ inputs: files, natives: [], edits: [
    { target: "lives", expected: 3, value: 5 }, { target: "drift", expected: -1.5, value: 2 },
    { target: "state.lives", expected: 9, value: 8 }, { target: "Player.speed", expected: 6, value: 7 },
  ] }, parser);
  assert.equal(plan.ok, true, JSON.stringify(plan.diagnostics));
  const edits = Object.fromEntries(plan.files!.map(file => [file.path, file.edits]));
  assert.deepEqual(Object.keys(edits).sort(), ["main.rj", "state.rj"]);
  assert.equal(apply(source, edits["state.rj"]!),
    source.replace("int = 3", "int = 5").replace("(-1.5)", "(2)").replace("float = 9", "float = 8"));
  assert.equal(apply(main, edits["main.rj"]!), main.replace("= 6\n", "= 7\n"));
  assert.throws(() => planPropertyEdit({ inputs: files, natives: [], edits: [{ target: "spawnRate", expected: 1, value: 2 }] }, parser), /不是数值字面量/);
  assert.throws(() => planPropertyEdit({ inputs: files, natives: [], edits: [{ target: "ghost", expected: 1, value: 2 }] }, parser), /找不到唯一的状态 ghost/);
  // int 状态改成小数由编译器拒绝，不产生可用计划
  const rejected = planPropertyEdit({ inputs: files, natives: [], edits: [{ target: "lives", expected: 3, value: 2.5 }] }, parser);
  assert.equal(rejected.ok, false);
  assert.ok(rejected.diagnostics.some(item => item.code === "RJD2100"));
});
