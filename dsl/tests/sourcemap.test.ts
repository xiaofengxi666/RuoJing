import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compileProject } from "../src/api.ts";
import { parseTypeScript } from "../src/typescript.ts";
import { decodeMap, encodeMap, lookup, vlqDecode, vlqEncode } from "../src/sourcemap.ts";

test("vlq encode/decode round-trips", () => {
  for (const values of [[0], [1], [-1], [63], [-63], [8192], [-8192], [0, -1, 5, -7, 3], [123456789]]) {
    assert.deepEqual(vlqDecode(vlqEncode(values)), values);
  }
});

test("encodeMap/decodeMap round-trips segments", () => {
  const json = encodeMap([
    { line: 0, pos: { file: "a.rj", line: 1, col: 1 } },
    { line: 3, pos: { file: "b.rj", line: 12, col: 5 } },
    { line: 3, pos: { file: "a.rj", line: 9, col: 2 } },
  ], "main.js", "../../../");
  const map = decodeMap(json);
  assert.equal(map.version, 3);
  assert.equal(map.file, "main.js");
  assert.deepEqual(lookup(map, 1), { source: "a.rj", line: 1, col: 1 });
  assert.deepEqual(lookup(map, 4), { source: "a.rj", line: 9, col: 2 });
  assert.equal(lookup(map, 2), null);
});

const SRC = `game MapTest 2d
state score: int = 0

entity Player {
  on start {
    score += 1
  }
  on update {
    if score > 2 {
      end(win, "done")
    }
  }
}

spawn Player at (0, 0)
`;

test("web backend source map points back to .rj lines", () => {
  const r = compileProject([{ path: "main.rj", source: SRC }], "web", new Set());
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  const main = r.files.find(f => f.path === "src/main.js")!.content;
  const mapFile = r.files.find(f => f.path === "src/main.js.map");
  assert.ok(mapFile, "emits src/main.js.map");
  assert.match(main, /\/\/# sourceMappingURL=main\.js\.map/);
  const raw = JSON.parse(mapFile!.content);
  assert.equal(raw.version, 3);
  assert.equal(raw.file, "main.js");
  assert.equal(raw.sourceRoot, "../../../");
  assert.deepEqual(raw.sources, ["main.rj"]);
  const map = decodeMap(mapFile!.content);
  const lines = main.split("\n");
  const at = (needle: string) => lines.findIndex(l => l.includes(needle)) + 1;

  // state 鍒濆€?鈫?state 澹版槑琛岋紙SRC 绗?2 琛岋級
  assert.deepEqual(lookup(map, at('S["score"]')), { source: "main.rj", line: 2, col: 20 });
  // 澶勭悊鍣ㄥ唴璇彞 鈫?璇彞琛岋紙score += 1 鍦?SRC 绗?6 琛岋級
  assert.deepEqual(lookup(map, at("S.score = add(S.score, 1);")), { source: "main.rj", line: 6, col: 5 });
  // 澶勭悊鍣ㄥご 鈫?on start 澹版槑琛岋紙SRC 绗?5 琛岋級
  assert.deepEqual(lookup(map, at("function Player_OnStart")), { source: "main.rj", line: 5, col: 3 });
  // if 鍐呭眰璇彞 鈫?end(...) 鍦?SRC 绗?10 琛?
  assert.deepEqual(lookup(map, at('endGame("win", "done");')), { source: "main.rj", line: 10, col: 7 });
  // 瀹炰綋瀹炰緥鏉＄洰 鈫?spawn 琛岋紙SRC 绗?15 琛岋級
  const instLine = at('{ type: "Player"');
  assert.deepEqual(lookup(map, instLine), { source: "main.rj", line: 15, col: 1 });
  // 鏀寔搴?妯℃澘琛屼笉鏄犲皠
  assert.equal(lookup(map, at("const MATS")), null);
});

test("godot backend source map points back to .rj lines", () => {
  const r = compileProject([{ path: "main.rj", source: SRC }], "godot", new Set());
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  const gd = r.files.find(f => f.path === "scripts/main.gd")!.content;
  const mapFile = r.files.find(f => f.path === "scripts/main.gd.map");
  assert.ok(mapFile, "emits scripts/main.gd.map");
  assert.doesNotMatch(gd, /sourceMappingURL/);
  const raw = JSON.parse(mapFile!.content);
  assert.equal(raw.sourceRoot, "../../../");
  const map = decodeMap(mapFile!.content);
  const lines = gd.split("\n");
  const at = (needle: string) => lines.findIndex(l => l.includes(needle)) + 1;
  assert.deepEqual(lookup(map, at('S["score"]')), { source: "main.rj", line: 2, col: 20 });
  assert.deepEqual(lookup(map, at("S[\"score\"] = rj_add")), { source: "main.rj", line: 6, col: 5 });
  assert.deepEqual(lookup(map, at("func Player_OnStart")), { source: "main.rj", line: 5, col: 3 });
  assert.deepEqual(lookup(map, at('end_game("win", "done")')), { source: "main.rj", line: 10, col: 7 });
});

test(".rj.ts sources map back to TypeScript positions", () => {
  const ts = `game("MapTest", "2d");
let score = 0;
class Player {
  update() { score += 1; }
}
spawn(Player, vec2(0, 0));`;
  const r = compileProject([{ path: "x.rj.ts", source: ts }], "web", new Set(), parseTypeScript);
  assert.ok(r.ok, JSON.stringify(r.diagnostics));
  const mapFile = r.files.find(f => f.path === "src/main.js.map")!;
  const map = decodeMap(mapFile.content);
  const lines = r.files.find(f => f.path === "src/main.js")!.content.split("\n");
  const stmtLine = lines.findIndex(l => l.includes("S.score = add(S.score, 1);")) + 1;
  assert.ok(stmtLine > 0);
  const hit = lookup(map, stmtLine);
  assert.equal(hit?.source, "x.rj.ts");
  assert.equal(hit?.line, 4);
});
