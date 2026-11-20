import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { compileProject } from "../src/api.ts";
import { transform } from "esbuild";
import { webTrace } from "../src/trace.ts";

test("generated input remains callable after several frames", async () => {
  const result = compileProject([{ path: "input.rj", source: `game Input 2d
entity Player { on input("jump") { log("jump") } }
spawn Player at (0,0)` }]);
  assert.ok(result.ok);
  const source = result.files.find(file => file.path === "src/rj.js")!.content;
  const runtime = await import("data:text/javascript," + encodeURIComponent(source));
  runtime.In.pressedKeys.jump = true;
  assert.equal(runtime.In.pressed("jump"), true);
  runtime.afterFrame();
  runtime.afterFrame();
  assert.equal(runtime.In.pressed("jump"), false);
  assert.equal(typeof runtime.In.pressed, "function");
  assert.match(result.files.find(file => file.path === "src/main.js")!.content, /mkPad\("jump"/);
});

test("2d face uses the same degree convention as rotate", async () => {
  const result = compileProject([{ path: "turn.rj", source: "game Turn 2d" }]);
  const runtime = await import("data:text/javascript," + encodeURIComponent(result.files.find(file => file.path === "src/rj.js")!.content));
  const entity = { rot: { z: 0 } };
  runtime.act.face(entity, { x: 0, y: 1 });
  assert.equal(entity.rot.z, 90);
});

test("custom collision parameters and extern imports compile into valid modules", () => {
  const result = compileProject([{ path: "collision.rj", source: `game Collision 2d
state score: int = 0
extern fn shake(amount: float)
entity Player { on collide(pickup: Coin) { score += pickup.value; destroy(pickup); shake(1) } }
entity Coin { prop value: int = 2 }
spawn Player at (0,0)` }], "web", new Set(["shake"]));
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const main = result.files.find(file => file.path === "src/main.js")!.content;
  assert.match(main, /O\.props\.value/);
  assert.doesNotMatch(main, /pickup\.props/);
  assert.match(main, /import \{ shake as n_shake \}/);
  for (const file of result.files.filter(file => file.path.endsWith(".js"))) {
    const syntax = spawnSync(process.execPath, ["--input-type=module", "--check"], { input: file.content, encoding: "utf8", windowsHide: true });
    assert.equal(syntax.status, 0, syntax.stderr);
  }
});

test("typed collision handlers still filter entities after release minification", async () => {
  const result = compileProject([{ path: "minify.rj", source: `game Minified 2d
state score: int = 0
state hits: int = 0
entity Player {
  collider box { width 1 height 1 }
  on collide(c: Coin) { score += c.value; destroy(c) }
  on collide(h: Hazard) { hits += 1 }
}
entity Coin { collider sphere { radius 0.2 trigger } prop value: int = 7 }
entity Hazard { collider sphere { radius 0.2 trigger } }
spawn Player at (0, 0)
spawn Coin at (0.1, 0)
spawn Hazard at (-0.1, 0)` }]);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const files: [string, string][] = [];
  for (const file of result.files) {
    files.push([file.path, file.path === "src/main.js"
      ? (await transform(file.content, { minify: true, keepNames: false, format: "esm" })).code : file.content]);
  }
  const trace = await webTrace(files, { steps: [{ frames: 1 }] });
  const frame = trace.frames[0] as { S: { score: number; hits: number }; E: { type: string }[] };
  assert.deepEqual(frame.S, { score: 7, hits: 1 });
  assert.deepEqual(frame.E.map(e => e.type), ["Player", "Hazard"]);
});
