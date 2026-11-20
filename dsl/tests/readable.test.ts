import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compileProject } from "../src/api.ts";
import { decodeMap, lookup } from "../src/sourcemap.ts";
import { webTrace } from "../src/trace.ts";

const SOURCE = `game Readable 2d
state score: int = 0
fn bonus(value: int): int {
  if value > 0 {
    return value + 5
  } else {
    return 6
  }
}
entity Player {
  prop speed: float = 4
  on update {
    for i in 0..2 {
      if i == 1 {
        continue
      } else {
        score += 11
      }
    }
  }
  on input("action") { score += 22 }
  on input("action") { score += 33 }
  on collide(other: Coin) { destroy(other) }
}
entity Coin { }
spawn Player at (0, 0)
ui {
  button "Bonus" at topRight {
    score = bonus(44)
  }
}
when score > 100 {
  end(win, "done")
}`;

const TARGETS = {
  web: "src/main.js", godot: "scripts/main.gd", cocos: "assets/scripts/main.ts",
  unreal: "Source/Readable/RjGame.cpp",
} as const;

for (const [target, path] of Object.entries(TARGETS)) {
  test(`${target} emits named handlers, binds duplicates, and keeps precise locations after annotations`, () => {
    const result = compileProject([{ path: "main.rj", source: SOURCE }], target);
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
    const code = result.files.find(f => f.path === path)!.content;
    for (const name of ["Player_InitProperties", "Player_OnUpdate", "Player_OnInput_action", "Player_OnInput_action_2", "Player_OnCollide_Coin"]) {
      assert.ok(code.includes(name), name);
    }
    const map = decodeMap(result.files.find(f => f.path === path + ".map")!.content);
    const statements = target === "unreal" ? [
      ["return RJAdd", "return value + 5"], ["return RJNum(6.0)", "return 6"],
      ["continue;", "continue"], ["RJNum(11.0)", "score += 11"],
      ["RJNum(22.0)", 'on input("action") { score += 22 }'],
      ["RJNum(33.0)", 'on input("action") { score += 33 }'],
      ["u_bonus(R, RJNum(44.0))", "score = bonus(44)"], ["R->EndGame", 'end(win, "done")'],
    ] : target === "godot" ? [
      ["return rj_add", "return value + 5"], ["return 6.0", "return 6"],
      ["l_i += 1.0", "continue"], [", 11.0)", "score += 11"], ["u_bonus(44.0)", "score = bonus(44)"],
      ['end_game("win", "done")', 'end(win, "done")'],
    ] : [
      ["return add", "return value + 5"], ["return 6;", "return 6"],
      ["continue;", "continue"], [", 11);", "score += 11"], ["u_bonus(44)", "score = bonus(44)"],
      ['endGame("win", "done")', 'end(win, "done")'],
    ];
    const lines = code.split("\n");
    for (const [generated, original] of statements) {
      const line = lines.findIndex(l => l.includes(generated!)) + 1;
      assert.ok(line > 0, generated);
      const hit = lookup(map, line);
      assert.equal(hit?.source, "main.rj", generated);
      assert.equal(hit?.line, SOURCE.split("\n").findIndex(l => l.includes(original!)) + 1, generated);
      assert.match(lines[line - 2]!, /Source: "main\.rj":\d+:\d+/, generated);
      assert.equal(lookup(map, line - 1), null, "provenance comments are not executable source locations");
    }
    assert.ok(result.files.find(f => f.path === "README.md")!.content.includes(`native/${target}/reportScore`));

    const extraEvent = compileProject([{ path: "main.rj", source: SOURCE.replace("  on update", "  on start { }\n  on update") }], target);
    assert.ok(extraEvent.ok);
    assert.ok(extraEvent.files.find(f => f.path === path)!.content.includes("Player_OnUpdate"));
  });
}

test("unreal data mappings follow the split and boxing is removed only for known literals and entity pointers", () => {
  const result = compileProject([{ path: "main.rj", source: SOURCE }], "unreal");
  const data = result.files.find(f => f.path.endsWith("RjGameData.cpp"))!.content;
  const map = decodeMap(result.files.find(f => f.path.endsWith("RjGameData.cpp.map"))!.content);
  const line = data.split("\n").findIndex(l => l.includes('RJGet(S, TEXT("score"))')) + 1;
  assert.deepEqual(lookup(map, line), { source: "main.rj", line: 2, col: 20 });
  assert.ok(data.includes("T.Update = &Player_OnUpdate"));
  assert.ok(data.includes("U.On = &Game_OnButton_1"));
  assert.ok(data.includes("WhensFn = [R]() { Game_CheckConditions(R); }"));
  assert.ok(!data.includes("score +=") && !data.includes("u_bonus(R"));

  const vector = compileProject([{ path: "v.rj", source: `game V 3d
entity Player {
  prop speed: float = 4
  on update { move((1, speed, 3)); face(vec3(0, 0, 1)) }
}` }], "unreal").files.find(f => f.path.endsWith("RjGame.cpp"))!.content;
  assert.ok(vector.includes('RJVec3(1.0, RJAsNum(RJGet(E->Props, TEXT("speed"))), 3.0)'));
  assert.ok(vector.includes("RJVec3(0.0, 0.0, 1.0)"));
  assert.ok(!vector.includes("(RJEnt(E)).E") && !vector.includes("RJAsNum(RJNum("));
});

test("encoded name collisions and duplicate input handlers retain their runtime behavior", async () => {
  const source = `game Collision 2d
state score: int = 0
entity 猫 { on start { score += 1 } }
entity _u732b { on start { score += 10 } }
entity Player {
  on input("action") { score += 100 }
  on input("action") { score += 1000 }
  on input("a-b") { score += 10000 }
  on input("a_u2db") { score += 100000 }
}
spawn 猫 at (0, 0)
spawn _u732b at (2, 0)
spawn Player at (4, 0)`;
  const result = compileProject([{ path: "names.rj", source }]);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const trace = await webTrace(result.files.map(f => [f.path, f.content]), {
    steps: [{ frames: 1 }, { frames: 1, press: ["action"] }, { frames: 1, press: ["a-b"] }, { frames: 1, press: ["a_u2db"] }],
  });
  assert.equal((trace.frames[0] as { S: { score: number } }).S.score, 11);
  assert.equal((trace.frames[1] as { S: { score: number } }).S.score, 1111);
  assert.equal((trace.frames[2] as { S: { score: number } }).S.score, 11111);
  assert.equal((trace.frames[3] as { S: { score: number } }).S.score, 111111);
});

for (const [target, extension, output] of [
  ["web", "js", "src/native/reportScore.js"], ["godot", "gd", "native/reportScore.gd"],
  ["cocos", "ts", "assets/scripts/native/reportScore.ts"], ["unreal", "cpp", "Source/NativeExtension/native/reportScore.cpp"],
]) {
  test(`${target} native example survives editing its source and rebuilding, with drift protection on the exported copy`, () => {
    const prefix = join(tmpdir(), "rj-native-");
    const root = mkdtempSync(prefix);
    const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
    try {
      cpSync(fileURLToPath(new URL("../examples/native-extension/", import.meta.url)), root, { recursive: true });
      const build = () => spawnSync(process.execPath, [cli, "build", root, "--target", target!], { encoding: "utf8", windowsHide: true });
      const first = build();
      assert.equal(first.status, 0, first.stdout + first.stderr);
      const originalPath = join(root, "native", target!, `reportScore.${extension}`);
      const edited = readFileSync(originalPath, "utf8") + "\n// updated in the original project\n";
      writeFileSync(originalPath, edited);
      const out = join(root, "export", target!);
      writeFileSync(join(out, "manual.txt"), "handwritten extension notes");
      const second = build();
      assert.equal(second.status, 0, second.stdout + second.stderr);
      assert.equal(readFileSync(join(out, output!), "utf8"), edited);
      assert.equal(readFileSync(originalPath, "utf8"), edited);
      assert.equal(readFileSync(join(out, "manual.txt"), "utf8"), "handwritten extension notes");
      assert.ok(existsSync(join(out, "README.md")));
      writeFileSync(join(out, output!), edited + "\n// edited generated copy\n");
      const refused = build();
      assert.equal(refused.status, 1);
      assert.match(refused.stdout, /RJD4002/);
    } finally {
      assert.ok(resolve(root).startsWith(resolve(prefix)), "cleanup stays in its allocated temporary directory");
      rmSync(root, { recursive: true, force: true });
    }
  });
}
