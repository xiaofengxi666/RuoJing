// 模型常见写错方式的诊断：每个用例取自真实模型运行（.validation/dsl-live-*）或其他语言的惯用写法。
// 断言完整诊断列表——除了码和位置，还要求只报一条、不连带出误导性的后续错误，并且提示能直接照着改。
import { test } from "node:test";
import assert from "node:assert/strict";
import { compileProject } from "../src/api.ts";
import { formatSource } from "../src/format.ts";
import { closest } from "../src/suggest.ts";
import { behaviorFiles } from "./source-helpers.ts";

function diagnostics(source: string) {
  return compileProject([{ path: "main.rj", source }], "web").diagnostics
    .map(d => ({ code: d.code, line: d.line, hint: d.hint ?? "" }));
}

function only(source: string, code: string, line: number, ...hintParts: string[]) {
  const list = diagnostics(source);
  assert.equal(list.length, 1, JSON.stringify(list));
  assert.equal(list[0]!.code, code);
  assert.equal(list[0]!.line, line);
  for (const part of hintParts) assert.ok(list[0]!.hint.includes(part), `hint ${JSON.stringify(list[0]!.hint)} lacks ${JSON.stringify(part)}`);
}

const entity = (body: string, head = "game Demo 2d\n") => `${head}entity P {\n  ${body}\n}\nspawn P at (0, 0)\n`;

test("a hyphenated game name is accepted as the title, like the quoted form", () => {
  // 第 0、1 阶段 6 次运行里有 4 次首次检查只因 game collect-three 2d 失败
  for (const name of ["collect-three", "weighted-coins-2"]) {
    const result = compileProject([{ path: "main.rj", source: `game ${name} 2d\nstate score: int = 0\n` }], "web");
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
    assert.equal(result.ir?.name, name);
  }
  assert.deepEqual(diagnostics('game "collect-three" 2d\n'), []);
  // 名字与减号之间有空格时不是连字符名字，按缺少维度报
  assert.ok(diagnostics("game a - b 2d\n").some(d => d.code === "RJD1100" && d.line === 1));
  // 格式化保持名字紧凑，结果仍能编译出同一个名字
  const formatted = formatSource("game collect-three 2d\nstate  score: int=0\n", "main.rj");
  assert.ok(formatted.ok, JSON.stringify(formatted.diagnostics));
  assert.equal(formatted.text, "game collect-three 2d\nstate score: int = 0\n");
});

test("elif is reported once and the rest of the chain is still checked", () => {
  const fn = (tail: string) => `game Demo 2d\nfn f(x: float): float {\n  if x > 1 { return 1 } elif x < 0 { ${tail} }\n  return x\n}\nwhen f(time) > 2 { end(win, "x") }\n`;
  only(fn("return 0"), "RJD1100", 3, "else if");
  // elif 分支内的错误照常报出
  const list = diagnostics(fn("return nope"));
  assert.deepEqual(list.map(d => d.code), ["RJD1100", "RJD2003"]);
  only(fn("return 0").replace("elif", "elsif"), "RJD1100", 3, "else if");
});

test("action functions accept vector components and generate the same code as the vector form", () => {
  const three = (call: string) => entity(`on update { ${call} }`, "game Demo 3d\n").replace("(0, 0)", "(0, 0, 0)");
  const pairs = [["spin(0, -90, 0)", "spin((0, -90, 0))"], ["spin (0, 0, 90)", "spin((0, 0, 90))"],
    ["move(1, 0)", "move((1, 0))"], ["impulse(0, 5, 0)", "impulse((0, 5, 0))"], ["face(1, 0, 0)", "face((1, 0, 0))"]] as const;
  for (const [loose, strict] of pairs) {
    const a = compileProject([{ path: "main.rj", source: three(loose) }], "web");
    const b = compileProject([{ path: "main.rj", source: three(strict) }], "web");
    assert.ok(a.ok, `${loose}: ${JSON.stringify(a.diagnostics)}`);
    assert.deepEqual(behaviorFiles(a.files), behaviorFiles(b.files), loose);
  }
  // 分量个数不够时报需要的维度
  only(three("impulse(0, 5)"), "RJD2105", 3, "impulse((x, y, z))");
  // 其他接收向量的函数不放宽，给出改法
  only(entity("on update { log(len(3, 4)) }"), "RJD2105", 3, "len((3, 4))");
  // 不是拆分向量的错误不给这条提示
  const other = diagnostics(three('spin("fast")'));
  assert.ok(!other[0]!.hint.includes("接收一个向量"), other[0]!.hint);
});

test("a scalar argument mismatch does not suggest a vector repair", () => {
  const result = diagnostics(entity("on update { log(max(1)) }"));
  assert.equal(result.length, 1);
  assert.equal(result[0]!.code, "RJD2105");
  assert.match(result[0]!.hint, /签名/);
  assert.doesNotMatch(result[0]!.hint, /向量|attach/);
});

test("dt and time are explained where models misuse them", () => {
  const called = 'when step(time) > 2 { end(win, "x") }\n';
  only("game Demo 2d\nfn step(dt: float): float { return dt * 2 }\n" + called, "RJD2001", 2, "delta", "传入 dt");
  only("game Demo 2d\nfn step(): float { return dt * 2 }\n" + called.replace("step(time)", "step()"), "RJD2003", 2, "只在实体处理器里可读");
  only(entity("on update { time += dt }"), "RJD2103", 3, "state elapsed");
  only("game Demo 2d\nstate time: float = 0\n", "RJD2001", 2, "elapsed");
});

test("int receiving a float suggests an explicit conversion", () => {
  only(entity("on update { score = score + dt }", "game Demo 2d\nstate score: int = 0\n"), "RJD2100", 4, "int(", "round(");
  only("game Demo 2d\nstate n: int = 1.5\n", "RJD2100", 2, "round(");
  only("game Demo 2d\nstate s: string = 3\n", "RJD2100", 2, "str(");
});

test("misspelled names suggest the declared one", () => {
  only("game Demo 2d\nentity Player { }\nspawn Playr at (0, 0)\n", "RJD2003", 3, "是不是 Player");
  only(entity('prop speed: float = 4\n  on update { move(input.axis2("move") * sped) }'), "RJD2003", 4, "是不是 speed");
  only(entity('on update { if input.presed("jump") { log(1) } }'), "RJD2005", 3, "是不是 pressed");
  only("game Demo 2d\nmaterial Gold { color #fc0 }\nentity P { mesh box { width 1 height 1 material Glod } }\n", "RJD2003", 3, "是不是 Gold");
  only("game Demo 2d\nmaterial M { colour #fff }\n", "RJD3004", 2, "是不是 color");
  only(entity("on update { log(position.w) }"), "RJD2005", 3);
  // 拼写相差太远时不猜
  const far = diagnostics(entity("on update { log(banana) }"));
  assert.ok(!far[0]!.hint.includes("是不是"), far[0]!.hint);
});

test("names from other languages point to the .rj spelling", () => {
  only(entity("on update { log(Math.max(1, 2)) }"), "RJD2003", 3, "max(a, b)");
  only(entity('on update { print("hi") }'), "RJD2003", 3, "log(");
  only(entity("on update { log(random()) }"), "RJD2003", 3, "rand()");
  only(entity("on update { log(this) }"), "RJD2003", 3, "self");
  only("game Demo 2d\nstate n: number = 0\n", "RJD2004", 2, "int 或 float");
  only("game Demo 2d\nstate v: Vector3 = (0, 0, 0)\n", "RJD2004", 2, "vec3");
});

test("an argument that already failed does not add a second argument mismatch", () => {
  only(entity('on update { move(input.axis2("move") * missing) }'), "RJD2003", 3);
});

test("closest only answers with a single near candidate", () => {
  assert.equal(closest("sped", ["speed", "spawn"]), "speed");
  assert.equal(closest("player_speed", ["playerSpeed"]), "playerSpeed");
  assert.equal(closest("nope", ["idle", "done"]), undefined);
  assert.equal(closest("ab", ["ac", "ad"]), undefined);   // 并列不猜
  assert.equal(closest("x", ["y"]), undefined);
  assert.equal(closest("Player", ["Player"]), undefined);  // 同名不是建议
});

test("the formatter still refuses rejected spellings without touching the text", () => {
  for (const source of ["game D 2d\nfn f(x: float): float { if x > 1 { return 1 } elif x < 0 { return 0 } return x }\n"]) {
    const result = formatSource(source, "main.rj");
    assert.equal(result.ok, false);
    assert.equal(result.text, source);
  }
});

test("spawning a material explains that only entities can be spawned", () => {
  only("game Demo 2d\nmaterial Ground { color #16203a }\nspawn Ground at (0, 0)\n", "RJD2003", 3, "Ground 是 material", "collider none");
  // 提示里的示例放在角色所在位置也没有问题：collider none 不参与阻挡
  const head = "game Demo 2d\nmaterial Ground { color #16203a }\nentity P { mesh box { width 1 height 1 } }\nspawn P at (0, 0)\n";
  assert.deepEqual(diagnostics(head + "entity Floor { mesh box { width 20 height 0.5 material Ground } collider none }\nspawn Floor at (0, 0)\n"), []);
  // 省略 collider 的大块装饰会按网格得到实心碰撞体，和角色重叠时给出警告
  only(head + "entity Floor { mesh box { width 20 height 20 material Ground } }\nspawn Floor at (0, 0)\n", "RJD3022", 6, "collider none");
  // 只是相邻（边界接触）不算重叠
  assert.deepEqual(diagnostics(head + "entity Wall { mesh box { width 1 height 1 } }\nspawn Wall at (1, 0)\n"), []);
});

test("vector components compile identically on every target", () => {
  const source = (call: string) => `game Demo 3d\nentity P {\n  mesh box { width 1 height 1 depth 1 }\n  on update { ${call} }\n}\nspawn P at (0, 0, 0)\n`;
  for (const target of ["web", "godot", "cocos", "unreal"]) {
    const a = compileProject([{ path: "main.rj", source: source("spin(0, 90, 0)") }], target);
    const b = compileProject([{ path: "main.rj", source: source("spin((0, 90, 0))") }], target);
    assert.ok(a.ok, `${target}: ${JSON.stringify(a.diagnostics)}`);
    assert.deepEqual(behaviorFiles(a.files), behaviorFiles(b.files), target);
  }
});

test("a quoted tag is the same as a bare tag", () => {
  const source = (tag: string) => `game Demo 2d\nentity P {\n  tag ${tag}\n}\nspawn P at (0, 0)\n`;
  const quoted = compileProject([{ path: "main.rj", source: source('"hero"') }], "web");
  const bare = compileProject([{ path: "main.rj", source: source("hero") }], "web");
  assert.ok(quoted.ok, JSON.stringify(quoted.diagnostics));
  assert.deepEqual(behaviorFiles(quoted.files), behaviorFiles(bare.files));
  only(source('"my hero"'), "RJD1100", 3, "tag hero");
});
