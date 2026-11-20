import { test } from "node:test";
import assert from "node:assert/strict";
import { compileProject } from "../src/api.ts";
import { parseTypeScript } from "../src/typescript.ts";
import { behaviorFiles } from "./source-helpers.ts";

test("TypeScript and DSL emit the same game behavior through the shared AST", () => {
  const typescript = `game("Pilot", "2d");
let score = 0;
material("Gold", {color:"#ff0"});
class Player {
  mesh = box({width:0.9,height:0.9});
  collider = box({width:0.9,height:0.9});
  update() { move(mul(input.axis2("move"), 4)); }
  collide_coin(pickup: Coin) { score += 1; destroy(pickup); }
}
class Coin { mesh=sphere({radius:0.35,material:"Gold"}); collider=trigger(sphere({radius:0.35})); }
spawn(Player,vec2(0,0)); spawn(Coin,vec2(2,0));
text("得分 {score}", {at:"topLeft",size:18,color:"#fff"});
when(score >= 1, () => { end(win,"完成"); });`;
  const dsl = `game Pilot 2d
state score: int = 0
material Gold { color #ff0 }
entity Player {
 mesh box { width 0.9 height 0.9 }
 collider box { width 0.9 height 0.9 }
 on update { move(mul(input.axis2("move"),4)) }
 on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin { mesh sphere { radius 0.35 material Gold } collider sphere { radius 0.35 trigger } }
spawn Player at (0,0)
spawn Coin at (2,0)
ui { text "得分 {score}" at topLeft size 18 color #fff }
when score >= 1 { end(win,"完成") }`;
  const a = compileProject([{ path:"a.rj.ts",source:typescript }], "web", new Set(), parseTypeScript);
  const b = compileProject([{ path:"b.rj",source:dsl }]);
  assert.ok(a.ok, JSON.stringify(a.diagnostics));
  assert.ok(b.ok, JSON.stringify(b.diagnostics));
  // 来源注释和 source map 携带文件名、行列；两种语法的行为代码仍须逐字节一致。
  assert.deepEqual(behaviorFiles(a.files), behaviorFiles(b.files));
  assert.equal(a.files.find(f => f.path.endsWith(".map"))?.content.includes('"a.rj.ts"'), true);
  assert.equal(b.files.find(f => f.path.endsWith(".map"))?.content.includes('"b.rj"'), true);
});

test("unsupported TS code is rejected without executing it and diagnoses the original line", () => {
  const result = compileProject([{ path:"bad.rj.ts",source:'game("Pilot","2d");\nfetch("https://example.com");\nasync function bad() {}' }], "web", new Set(), parseTypeScript);
  assert.equal(result.ok, false);
  assert.equal(result.files.length, 0);
  assert.ok(result.diagnostics.some(d => d.code === "RJD1201" && d.file === "bad.rj.ts" && d.line === 2));
  assert.ok(result.diagnostics.some(d => d.line === 3));
});
