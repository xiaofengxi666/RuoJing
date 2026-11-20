// v1 语言补全部分：枚举、repeat、子实体层级、关键帧动画、attach/detach、空实体引用。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compileProject, outline } from "../src/api.ts";
import { checkSources, formatSource } from "../src/editor.ts";
import { parseSource } from "../src/parse.ts";
import { parseTypeScript } from "../src/typescript.ts";
import { behaviorFiles, withoutSourceComments } from "./source-helpers.ts";
import { webTrace } from "../src/trace.ts";
import type { TraceScript } from "../src/trace.ts";

type Ent = { id: number; type: string; p: number[]; r: number[]; s: number[]; props: Record<string, unknown>; c?: string; par?: number; o?: number[] };
type Frame = { t: number; phase: string; S: Record<string, unknown>; E: Ent[] };

const data = (name: string) => readFileSync(new URL(`../test-data/${name}`, import.meta.url), "utf8");

function compile(source: string, target = "web") {
  return compileProject([{ path: "main.rj", source }], target);
}

function built(source: string, target = "web") {
  const result = compile(source, target);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  return { result, file: (path: string) => result.files.find(f => f.path === path)!.content };
}

async function trace(source: string, script: TraceScript): Promise<Frame[]> {
  const { result } = built(source);
  return (await webTrace(result.files.map(f => [f.path, f.content] as [string, string]), script)).frames as Frame[];
}

/** 这段源码应当报出的诊断码（含警告）。 */
function codes(source: string, target = "web"): string[] {
  return compile(source, target).diagnostics.map(d => d.code);
}

const near = (a: number, b: number, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);
const of = (f: Frame, type: string, nth = 0) => f.E.filter(e => e.type === type)[nth]!;

// ---------- 枚举 ----------

const ENUMS = `game E 2d
enum Phase { idle, chase, done }
state phase: Phase
state next: Phase = Phase.chase
state same: bool = false
fn isDone(p: Phase): bool { return p == Phase.done }
entity A {
  prop mode: Phase = Phase.idle
  on start {
    mode = next
    same = mode == Phase.chase && !isDone(mode)
    if phase == Phase.idle { phase = Phase.done }
  }
}
spawn A at (0, 0)
ui { text "{phase}" at top }`;

test("enum members are compile-time constants shared by state, prop, parameter and comparison", async () => {
  const frames = await trace(ENUMS, { steps: [{ frames: 1 }] });
  // 没写初值的枚举状态取第一个成员；start 里把它改成 done
  assert.deepEqual(frames[0]!.S, { phase: "done", next: "chase", same: true });
  assert.equal(of(frames[0]!, "A").props.mode, "chase");
  for (const [target, path] of [["web", "src/main.js"], ["godot", "scripts/main.gd"]] as const) {
    const main = built(ENUMS, target).file(path);
    assert.match(main, /S\["next"\] = "chase"/);
    // 枚举不进运行时：生成物里没有 Phase 这个对象
    assert.doesNotMatch(main, /\bPhase\b/);
  }
});

test("enum misuse is diagnosed with the author's type names", () => {
  const head = `game E 2d\nenum Phase { idle, done }\nenum Other { a }\nstate phase: Phase\n`;
  const first = (body: string) => compile(head + body).diagnostics[0]!;
  assert.deepEqual([first(`when time > 1 { phase = "idle" }`).code, first(`when time > 1 { phase = "idle" }`).message],
    ["RJD2100", "不能把 string 赋给 Phase"]);
  assert.equal(first(`when time > 1 { phase = Other.a }`).message, "不能把 Other 赋给 Phase");
  assert.deepEqual([first(`when phase == Phase.nope { }`).code, first(`when phase == Phase.nope { }`).hint], ["RJD2005", "成员：idle/done"]);
  assert.equal(first(`when time > 1 { Phase.idle = Phase.done }`).code, "RJD2103");
  assert.equal(first(`when time > 1 { let p = Phase }`).code, "RJD2005");
  assert.equal(first(`when phase == 1 { }`).message, "不能比较 Phase 与 int");
  assert.deepEqual(codes(`game E 2d\nstate x: Missing = 0`), ["RJD2004"]);
  assert.deepEqual(codes(`game E 2d\nenum P { a, a }`), ["RJD2002"]);
  assert.deepEqual(codes(`game E 2d\nenum P { }`), ["RJD1100"]);
  assert.deepEqual(codes(`game E 2d\nenum P { a }\nentity P { }`), ["RJD2002"]);
  // 写了类型的 state 现在也核对初值
  assert.equal(compile(`game E 2d\nstate n: int = "x"`).diagnostics[0]!.message, "状态 n 声明为 int，初始值是 string");
});

// ---------- repeat ----------

test("repeat unrolls spawns at compile time, nests, and substitutes its variable into runtime positions", async () => {
  const { result } = built(`game R 2d
state base: int = 10
entity Dot { collider none }
repeat i in 0..2 {
  spawn Dot at (i * 2, 1)
  repeat j in 1..2 { spawn Dot at (i, -j) }
}
repeat k in 0..1 { spawn Dot at (base + k, 0) }`);
  const instances = result.ir!.instances;
  assert.deepEqual(instances.slice(0, 9).map(i => i.pos), [
    [0, 1, 0], [0, -1, 0], [0, -2, 0],
    [2, 1, 0], [1, -1, 0], [1, -2, 0],
    [4, 1, 0], [2, -1, 0], [2, -2, 0],
  ]);
  // 位置引用了 state：留到运行时求值，循环变量已经换成字面量
  assert.equal(instances.length, 11);
  assert.equal(instances[9]!.pos, undefined);
  const main = result.files.find(f => f.path === "src/main.js")!.content;
  assert.match(main, /at: \(\) => \(\{x:add\(S\.base, 1\),y:0\}\)/);
  const frames = await trace(`game R 2d
state base: int = 10
entity Dot { collider none }
repeat k in 0..1 { spawn Dot at (base + k, 0) }`, { steps: [{ frames: 1 }] });
  assert.deepEqual(frames[0]!.E.map(e => e.p), [[10, 0, 0], [11, 0, 0]]);
});

test("repeat rejects runtime bounds, foreign declarations and runaway expansion", () => {
  const head = `game R 2d\nstate n: int = 3\nentity Dot { collider none }\n`;
  assert.deepEqual(codes(head + `repeat i in 0..n { spawn Dot at (i, 0) }`), ["RJD3013"]);
  assert.deepEqual(codes(head + `repeat i in 0..2 { state x: int = 0 }`), ["RJD1100"]);
  assert.deepEqual(codes(head + `repeat i in 0..9999 { spawn Dot at (i, 0) }`), ["RJD3019"]);
  // 循环变量只在体内可见
  assert.deepEqual(codes(head + `repeat i in 0..2 { spawn Dot at (i, 0) }\nspawn Dot at (i, 0)`), ["RJD2003"]);
  assert.deepEqual(codes(head + `repeat i in 0..2 { spawn Nope at (i, 0) }`), ["RJD2003"]);
});

test("each repeat iteration scatters with its own seed", () => {
  const { result } = built(`game R 2d
entity Dot { collider none }
repeat i in 0..1 { spawn Dot scatter { count 3 area (i * 10, 0, 0) to (i * 10 + 5, 5, 0) } }`);
  const pos = result.ir!.instances.map(i => i.pos!);
  assert.equal(pos.length, 6);
  for (const p of pos.slice(3)) assert.ok(p[0] >= 10 && p[0] <= 15);
  assert.notDeepEqual(pos.slice(0, 3).map(p => p[0]), pos.slice(3).map(p => p[0] - 10));
  // 同一份源码两次编译结果一致
  assert.deepEqual(built(`game R 2d
entity Dot { collider none }
repeat i in 0..1 { spawn Dot scatter { count 3 area (i * 10, 0, 0) to (i * 10 + 5, 5, 0) } }`).result.ir!.instances.map(i => i.pos), pos);
});

// ---------- 子实体层级 ----------

const ARM = `game C 2d
state seen: int = 0
state tipDist: float = 0
entity Arm {
  mesh box { width 1 height 1 }
  collider box { width 1 height 1 }
  scale (2, 1, 1)
  child tip: Tip { at (1, 0, 0) }
  child Tip { at (0, 1, 0) rotate (0, 0, 30) scale 0.5 }
  on update {
    move(input.axis2("move") * 3)
    tipDist = dist(tip.position, position)
    if input.down("jump") { rotation.z = 90 }
  }
  on input("action") { destroy(self) }
}
prefab Tip {
  mesh sphere { radius 0.2 }
  collider sphere { radius 0.2 }
  on collide(o: entity) { seen += 1 }
}
entity Wall { collider box { width 1 height 6 } }
spawn Arm at (0, 0)
spawn Wall at (5, 0)`;

test("children spawn with their parent, follow its transform, and die with it", async () => {
  const frames = await trace(ARM, { steps: [
    { frames: 2 }, { down: ["jump"], frames: 2 }, { frames: 1, restart: true },
    { move: [1, 0], frames: 100 }, { press: ["action"], frames: 2 },
  ] });
  const first = frames[0]!;
  assert.deepEqual(first.E.map(e => [e.type, e.id, e.par]), [["Arm", 1, undefined], ["Tip", 2, 1], ["Tip", 3, 1], ["Wall", 4, undefined]]);
  // 相对位置按父实体的缩放放大；rotate / scale 覆盖子类型自己的值
  assert.deepEqual(of(first, "Tip", 0).p, [2, 0, 0]);
  assert.deepEqual([of(first, "Tip", 1).p, of(first, "Tip", 1).r, of(first, "Tip", 1).s, of(first, "Tip", 1).o],
    [[0, 1, 0], [0, 0, 30], [0.5, 0.5, 0.5], [0, 1, 0]]);
  // 同一棵树里的碰撞体互不阻挡、互不触发事件
  assert.equal(first.S.seen, 0);
  assert.deepEqual(of(first, "Arm").p, [0, 0, 0]);
  // 父实体转 90 度：(2, 0) 处的子实体转到 (0, 2)
  const turned = of(frames[3]!, "Tip", 0).p;
  near(turned[0]!, 0); near(turned[1]!, 2);
  near(frames[3]!.S.tipDist as number, 2);
  // 重开后向右走：子实体的碰撞体碰到墙会触发事件，但只有根实体参与阻挡
  const walked = frames[104]!;
  assert.equal(walked.S.seen, 1);
  near(of(walked, "Arm").p[0]!, 3.5);
  near(of(walked, "Tip", 0).p[0]!, 5.5);
  // 父实体销毁：子孙同一帧消失
  assert.deepEqual(frames.at(-1)!.E.map(e => e.type), ["Wall"]);
});

test("child declarations are checked for unknown types, cycles, name clashes and constant transforms", () => {
  const head = `game C 3d\nstate base: float = 1\nprefab T { collider none }\n`;
  assert.deepEqual(codes(head + `entity A { child x: Nope }`), ["RJD2003"]);
  assert.deepEqual(codes(head + `entity A { child A }`), ["RJD3016"]);
  const loop = compile(head + `entity A { child B }\nprefab B { child A }`).diagnostics;
  assert.deepEqual([loop.length, loop[0]!.code, loop[0]!.message], [1, "RJD3016", "child 声明成环：A → B → A"]);
  assert.deepEqual(codes(head + `entity A { prop t: int = 0\n child t: T }`), ["RJD2002"]);
  assert.deepEqual(codes(head + `entity A { child t: T\n on start { t = none } }`), ["RJD2103"]);
  assert.deepEqual(codes(head + `entity A { child T { at (1, 2) } }`), ["RJD2100"]);
  assert.deepEqual(codes(head + `entity A { child T { at (base, 0, 0) } }`), ["RJD3017"]);
  assert.deepEqual(codes(head + `entity A { child T { color #fff } }`), ["RJD1100"]);
  // 具名子实体在属性初值里还不存在
  assert.deepEqual(codes(head + `entity A { child t: T\n prop p: vec3 = t.position }`), ["RJD2003"]);
});

// ---------- 关键帧动画 ----------

const ANIMS = `game An 2d
state sliding: bool = false
state pulsing: bool = false
entity Box {
  mesh box { width 1 height 1 }
  collider none
  scale (2, 2, 1)
  anim slide { key 0.5 { position (3, 0) } key 0 { position (0, 0) } }
  anim pulse loop auto { key 0 { scale 1 } key 0.25 { scale (2, 3) } key 0.5 { scale 1 } }
  anim sway pingpong auto { key 0 { rotation 0 } key 1 { rotation 60 } }
  anim flash { key 0 { color #000000 } key 0.5 { color #ffffff } }
  on update { move((1, 0)); sliding = animating("slide"); pulsing = animating("pulse") }
  on input("action") { animate("slide"); animate("flash") }
  on input("jump") { stopAnim("pulse") }
}
spawn Box at (0, 0)`;

test("keyframe tracks interpolate, loop, ping-pong and layer on top of ordinary movement", async () => {
  const { result } = built(ANIMS);
  // 关键帧按时间排序；轨道只收录写了它的关键帧
  const slide = result.ir!.entityTypes[0]!.anims[0]!;
  assert.deepEqual([slide.mode, slide.auto, slide.d, slide.position, slide.scale], ["once", false, 0.5, { t: [0, 0.5], v: [[0, 0, 0], [3, 0, 0]] }, undefined]);
  const frames = await trace(ANIMS, { steps: [
    { frames: 120 }, { press: ["action"], frames: 15 }, { frames: 45 }, { press: ["action"], frames: 60 },
    { press: ["jump"], frames: 10 }, { frames: 5, restart: true },
  ] });
  const box = (i: number) => of(frames[i]!, "Box");
  // 第 k 帧结束时动画时间为 (k + 1) / 60
  near(box(14).s[0]!, 4, 1e-6); near(box(14).s[1]!, 6, 1e-6);       // pulse 到 0.25 秒：出生缩放 (2, 2) 的 (2, 3) 倍
  near(box(44).s[0]!, 4, 1e-6);                                       // 循环一轮后再到峰值
  near(box(59).r[2]!, 60, 1e-6);                                      // sway 到 1 秒
  near(box(89).r[2]!, 30, 1e-6);                                      // 往回走到一半
  near(box(119).r[2]!, 0, 1e-6);
  assert.equal(box(119).c, undefined);
  // 位置轨道是增量：实体照常以 1 米/秒移动，动画在此之上再加 3 米
  near(box(119).p[0]!, 2, 1e-9);
  assert.equal(frames[125]!.S.sliding, true);
  assert.match(box(134).c!, /^#(?!00|ff)([0-9a-f]{2})\1\1$/);
  near(box(179).p[0]!, 3 + 3, 1e-9);
  assert.equal(frames[179]!.S.sliding, false);
  assert.equal(box(179).c, "#ffffff");
  // 再播一次从头开始，又加 3 米，不会跳回起点
  near(box(239).p[0]!, 4 + 6, 1e-9);
  // stopAnim 停在当前帧
  assert.equal(frames[245]!.S.pulsing, false);
  assert.deepEqual(box(249).s, box(241).s);
  // 重开后是全新的实体：自动动画从头播放，颜色复位
  assert.equal(frames[250]!.S.pulsing, true);
  assert.equal(box(250).c, undefined);
});

test("animation declarations and calls are validated", () => {
  const head = `game An 3d\nstate t: float = 1\n`;
  const entity = (body: string) => codes(head + `entity A { ${body} }`);
  assert.deepEqual(entity(`anim a loop pingpong { key 0 { scale 1 } }`), ["RJD3015"]);
  assert.deepEqual(entity(`anim a { }`), ["RJD3015"]);
  assert.deepEqual(entity(`anim a { key 0 { scale 1 scale 2 } }`), ["RJD3015"]);
  assert.deepEqual(entity(`anim a { key 0 { wobble 1 } }`), ["RJD1100"]);
  assert.deepEqual(entity(`anim a { key t { scale 1 } }`), ["RJD3017"]);
  assert.deepEqual(entity(`anim a { key 0 { scale 1 } key 0 { scale 2 } }`), ["RJD3017"]);
  assert.deepEqual(entity(`anim a { key 0 { position 3 } }`), ["RJD2100"]);
  assert.deepEqual(entity(`anim a { key 0 { position (1, 2) } }`), ["RJD3017"]);
  assert.deepEqual(entity(`anim a { key 0 { rotation 30 } }`), ["RJD3017"]);
  assert.deepEqual(entity(`anim a { key 0 { color 5 } }`), ["RJD2100"]);
  assert.deepEqual(entity(`anim a { key 0 { scale 1 } }\n anim a { key 0 { scale 1 } }`), ["RJD2002"]);
  // 调用：名字写错给警告（附已声明的动画），实体处理器之外要显式给目标
  const typo = compile(head + `entity A { anim hop { key 0 { scale 1 } }\n on start { animate("hpo") } }`).diagnostics;
  assert.deepEqual(typo.map(d => [d.code, d.severity, d.hint]), [["RJD3018", "warning", "已声明：hop"]]);
  assert.deepEqual(codes(head + `when t > 5 { animate("hop") }`), ["RJD3011"]);
  assert.deepEqual(codes(head + `state who: entity = none\nwhen t > 5 { animate(who, "hop") }`), []);
  assert.deepEqual(codes(head + `entity A { on collide(o: B) { animate(o, "nope") } }\nentity B { anim hop { key 0 { scale 1 } } }`), ["RJD3018"]);
});

// ---------- attach / detach 与空引用 ----------

const HOLD = `game At 2d
state held: entity = none
state ok: bool = false
state looped: bool = false
entity Hand {
  collider none
  on update {
    move(input.axis2("move") * 3)
    if input.tap() && held != none { detach(held); held = none }
  }
  on input("action") {
    let b = spawn(Ball, (4, 2))
    attach(b, self)
    attach(self, b)
    attach(self, self)
    looped = attached
    held = b
  }
  on input("jump") {
    if held != none {
      attach(held, self, (0, 1, 0))
      ok = held.attached && held.parent == self && held.offset.y == 1
    }
  }
}
prefab Ball { mesh sphere { radius 0.3 } collider none }
spawn Hand at (1, 0)`;

test("attach keeps the world position unless an offset is given, and detach leaves the entity where it is", async () => {
  const frames = await trace(HOLD, { steps: [
    { press: ["action"], frames: 1 }, { move: [1, 0], frames: 20 }, { press: ["jump"], frames: 1 },
    { move: [0, 1], frames: 20 }, { tap: true, frames: 1 }, { move: [1, 0], frames: 20 },
  ] });
  const ball = (i: number) => of(frames[i]!, "Ball"), hand = (i: number) => of(frames[i]!, "Hand");
  // 不给偏移：留在原地，偏移取当时的相对位置；不能挂成环或挂到自己身上
  assert.deepEqual([ball(0).p, ball(0).par, ball(0).o], [[4, 2, 0], hand(0).id, [3, 2, 0]]);
  assert.equal(frames[0]!.S.looped, false);
  assert.equal(frames[0]!.S.held, "#" + ball(0).id);
  near(ball(20).p[0]! - hand(20).p[0]!, 3); near(ball(20).p[1]!, 2);
  // 给偏移：直接放到父实体的相对位置
  assert.equal(frames[21]!.S.ok, true);
  near(ball(21).p[0]!, hand(21).p[0]!); near(ball(21).p[1]!, hand(21).p[1]! + 1);
  near(ball(41).p[1]!, hand(41).p[1]! + 1);
  // 解除后不再跟随
  const left = ball(42).p;
  assert.deepEqual([ball(42).par, frames[42]!.S.held], [undefined, null]);
  assert.deepEqual(ball(62).p, left);
  assert.ok(hand(62).p[0]! > hand(42).p[0]! + 0.9);
});

test("entity references accept none, and typed members resolve props before built-ins", () => {
  assert.deepEqual(codes(`game N 2d\nstate who: entity\nentity A { prop target: A = none\n on update { if target != none && who == none { target.offset.x = 1 } } }`), []);
  assert.deepEqual(codes(`game N 2d\nstate none: int = 0`), ["RJD2001"]);
  assert.deepEqual(codes(`game N 2d\nentity A { on start { parent = self } }`), ["RJD2103"]);
  assert.deepEqual(codes(`game N 2d\nentity A { on start { attached = true } }`), ["RJD2103"]);
  assert.deepEqual(codes(`game N 3d\nentity A { on collide(o: entity) { attach(o, self, (1, 2)) } }`), ["RJD2105"]);
  // 局部变量可以叫 offset；名为 offset 的属性优先于内置成员
  const main = built(`game N 2d
entity A {
  prop offset: float = 2
  on start { let parent = offset + 1; offset = parent; self.offset += 1 }
  on collide(o: entity) { o.offset.x = 1 }
}
spawn A at (0, 0)`).file("src/main.js");
  assert.match(withoutSourceComments(main), /let l_parent = add\(E\.props\.offset, 1\);\n  E\.props\.offset = l_parent;\n  E\.props\.offset = add\(E\.props\.offset, 1\);/);
  assert.match(main, /O\.off\.x = 1;/);
});

// ---------- 两个后端、两种语法、工具链 ----------

test("the godot backend compiles the same hierarchy and animation calls", () => {
  const main = built(data("trace-anim.rj"), "godot").file("scripts/main.gd");
  assert.match(main, /"kids": \[\{"type": "Hand", "name": "hand", "at": \[0\.9, 0\.0, 0\.0\]\}\]/);
  assert.match(main, /"anims": \[\{"name": "hurt", "mode": "once", "auto": false, "ease": false, "d": 0\.4, "scale": \{"t": \[0\.0, 0\.15, 0\.4\]/);
  assert.match(main, /\trj_anim_play\(E, "hurt"\)/);
  assert.match(main, /\trj_anim_play\(E\.refs\["hand"\], "wave"\)/);
  assert.match(main, /\t\trj_attach\(O, E\.refs\["hand"\], \{"x": 0\.0, "y": 0\.6, "z": 0\.0\}\)/);
  assert.match(main, /E\.refs\["hand"\]\.off\["y"\] = rj_add\(E\.refs\["hand"\]\.off\["y"\], 0\.25\)/);
  assert.match(main, /rj_eq\(O\.parent, E\.refs\["hand"\]\)/);
  assert.match(main, /if \(E\.parent != null\):/);
  assert.match(main, /S\["carried"\] = null/);
  // 嵌套的具名子实体逐级取引用
  const tree = built(data("trace-tree.rj"), "godot").file("scripts/main.gd");
  assert.match(tree, /S\["tip"\] = E\.refs\["turret"\]\.refs\["barrel"\]\.refs\["tip"\]\.pos/);
  assert.match(tree, /\trj_anim_play\(E\.refs\["turret"\]\.refs\["barrel"\], "recoil"\)/);
  for (const text of [main, tree]) for (const line of text.split("\n")) assert.doesNotMatch(line, /^ /, line);
});

test("the TypeScript subset expresses enums, children, animations and repeat with the same output", () => {
  const typescript = `game("Tree", "2d");
enum Phase { idle, armed }
let phase: Phase = Phase.idle;
let held: Entity = null;
class Player {
  collider = box({width: 1, height: 1});
  hand = child(Hand, {at: vec3(0.9, 0, 0), scale: 0.5});
  hurt = anim(key(0, {color: "#4f8cff", scale: 1}), key(0.2, {color: "#ff4040", scale: 1.3}));
  update() { move(mul(input.axis2("move"), 4)); if (animating(this.hand, "wave")) { phase = Phase.armed; } }
  input_jump() { animate("hurt"); }
  collide_crate(c: Crate) { if (held === null) { attach(c, this.hand, vec3(0, 0.6, 0)); held = c; } }
}
class Hand {
  collider = box({width: 0.3, height: 0.3});
  wave = anim({loop: true, auto: true, ease: true}, key(0, {rotation: 0}), key(0.5, {rotation: 40}));
}
class Crate { collider = trigger(box({width: 0.6, height: 0.6})); }
spawn(Player, vec2(0, 0));
for (let i = 0; i <= 2; i++) {
  spawn(Crate, vec2(i * 2, 4));
  for (let j = 0; j < 2; j++) { spawn(Crate, vec2(i, -j)); }
}`;
  const dsl = `game Tree 2d
enum Phase { idle, armed }
state phase: Phase = Phase.idle
state held: entity = none
entity Player {
  collider box { width 1 height 1 }
  child hand: Hand { at (0.9, 0, 0) scale 0.5 }
  anim hurt { key 0 { color #4f8cff scale 1 } key 0.2 { color #ff4040 scale 1.3 } }
  on update { move(mul(input.axis2("move"), 4)); if animating(self.hand, "wave") { phase = Phase.armed } }
  on input("jump") { animate("hurt") }
  on collide(c: Crate) { if held == none { attach(c, self.hand, vec3(0, 0.6, 0)); held = c } }
}
entity Hand {
  collider box { width 0.3 height 0.3 }
  anim wave loop auto ease { key 0 { rotation 0 } key 0.5 { rotation 40 } }
}
entity Crate { collider box { width 0.6 height 0.6 trigger } }
spawn Player at (0, 0)
repeat i in 0..2 {
  spawn Crate at (i * 2, 4)
  repeat j in 0..1 { spawn Crate at (i, -j) }
}`;
  for (const target of ["web", "godot", "cocos", "unreal"]) {
    const a = compileProject([{ path: "a.rj.ts", source: typescript }], target, new Set(), parseTypeScript);
    const b = compileProject([{ path: "b.rj", source: dsl }], target);
    assert.ok(a.ok, JSON.stringify(a.diagnostics));
    assert.ok(b.ok, JSON.stringify(b.diagnostics));
    assert.deepEqual(behaviorFiles(a.files), behaviorFiles(b.files));
  }
  // 子集之外的写法照旧拒绝
  const bad = (source: string) => compileProject([{ path: "bad.rj.ts", source: `game("X", "2d");\n${source}` }], "web", new Set(), parseTypeScript).diagnostics.map(d => d.code);
  assert.deepEqual(bad(`enum P { a = 1 }`), ["RJD1201"]);
  assert.deepEqual(bad(`class A { hop = anim([key(0, {scale: 1})]); }`), ["RJD1201"]);
  assert.deepEqual(bad(`class A {}\nfor (let i = 0; i < 2; i++) { let x = 1; }`), ["RJD1201"]);
});

test("outline, formatter and editor diagnostics understand the new declarations", () => {
  const source = data("trace-anim.rj");
  const text = outline([{ path: "main.rj", source }]).text;
  assert.match(text, /^enum Phase \{ patrol, alert, done \}$/m);
  assert.match(text, /^entity Player \{ .*child hand: Hand \| anim hurt \| on update/m);
  assert.match(text, /^entity Guard \{ .*anim patrol pingpong auto ease \| child Eye \| child Eye/m);
  assert.match(text, /^repeat i \{ spawn Crate \| repeat j \{ spawn Pebble \} \}$/m);
  for (const name of ["trace-anim.rj", "trace-tree.rj"]) {
    const original = data(name);
    const once = formatSource(original, name);
    assert.ok(once.ok, JSON.stringify(once.diagnostics));
    assert.equal(formatSource(once.text, name).text, once.text);
    // 格式化不改变语义：AST 除位置外完全相同
    const strip = (src: string) => JSON.parse(JSON.stringify(parseSource(src, name, []), (k, v) => k === "pos" ? undefined : v));
    assert.deepEqual(strip(once.text), strip(original));
  }
  const squeezed = formatSource(`game F 2d\nentity A {\nanim hop loop auto {\nkey 0 {scale 1}\nkey 0.5 {scale (1.2,0.8)}\n}\nchild t:T {at (1,0,0)}\n}\nprefab T {collider none}\nrepeat i in 0..2 {\nspawn A at (i*2,0)\n}\n`, "f.rj");
  assert.equal(squeezed.text, `game F 2d
entity A {
  anim hop loop auto {
    key 0 { scale 1 }
    key 0.5 { scale (1.2, 0.8) }
  }
  child t: T { at (1, 0, 0) }
}
prefab T { collider none }
repeat i in 0..2 {
  spawn A at (i * 2, 0)
}
`);
  // 编辑器实时诊断走到 IR：动画的常量要求在输入时就提示
  const live = checkSources([{ path: "main.rj", source: `game L 2d\nstate t: float = 1\nentity A { anim a { key t { scale 1 } } }` }]);
  assert.deepEqual(live.map(d => [d.code, d.line]), [["RJD3017", 3]]);
});
