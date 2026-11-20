import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import test from "node:test";
import { compileProject } from "../src/api.ts";
import { writeOutputs } from "../src/output.ts";
import { decodeMap, lookup } from "../src/sourcemap.ts";
import { parseTypeScript } from "../src/typescript.ts";

const sample = readFileSync(new URL("../test-data/unreal-settings/main.rj", import.meta.url), "utf8");

function emit(source: string) {
  const result = compileProject([{ path: "main.rj", source }], "unreal");
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  return {
    files: new Map(result.files.map(file => [file.path, file.content])),
    seeds: new Map(result.seeds.map(file => [file.path, file.content])),
  };
}

const moduleDir = "Source/TuningDemo/";
const headerPath = moduleDir + "RjGameplaySettings.h";
const iniPath = "Config/DefaultGame.ini";

test("UE settings expose typed project defaults and preserve instance initialization order and source locations", () => {
  const { files, seeds } = emit(sample);
  const header = files.get(headerPath)!;
  assert.match(header, /UCLASS\(Config=Game, DefaultConfig, BlueprintType/);
  for (const declaration of ["double Rj_Player_speed = 8.0", "int64 Rj_Player_lives = 3LL", "bool bRj_Player_active = true",
    'FString Rj_Player_label = TEXT("Runner")', "FVector2D Rj_Player_heading = FVector2D(1.0, 0.0)",
    "FVector Rj_Player_axis = FVector(-0.5, -0.5, -0.5)"]) assert.ok(header.includes(declaration), declaration);
  assert.equal(header.match(/UPROPERTY\(Config, EditAnywhere, BlueprintReadOnly/g)?.length, 6);
  assert.doesNotMatch(header, /Player.stride/);
  assert.match(seeds.get(moduleDir + "TuningDemo.Build.cs")!, /"DeveloperSettings"/);
  assert.match(files.get("README.md")!, /Get Class Defaults/);
  const main = files.get(moduleDir + "RjGame.cpp")!.split("\n");
  const map = decodeMap(files.get(moduleDir + "RjGame.cpp.map")!);
  const speed = main.findIndex(line => line.includes('RJGet(E->Props, TEXT("speed")) = RJNum(Defaults->Rj_Player_speed)'));
  const stride = main.findIndex(line => line.includes('RJGet(E->Props, TEXT("stride")) = RJMul(RJGet(E->Props, TEXT("speed")), RJNum(2.0))'));
  assert.ok(speed >= 0 && stride > speed);
  for (const [index, declaration] of [[speed, "prop speed"], [stride, "prop stride"]] as const) {
    assert.equal(lookup(map, index + 1)?.line, sample.split("\n").findIndex(line => line.includes(declaration)) + 1);
  }
  assert.ok(main.some(line => line.includes('RJGet(E->Props, TEXT("speed")) = RJAdd(RJGet(E->Props, TEXT("speed"))')));
  assert.ok(main.some(line => line.includes("RJVec2(Defaults->Rj_Player_heading.X, Defaults->Rj_Player_heading.Y)")));
});

test("computed, random, entity, color and nonrepresentable defaults stay in DSL", () => {
  const { files, seeds } = emit(`game TuningDemo 2d
state base: float = 2
entity Player {
  prop speed: float = base * rand()
  prop heading: vec2 = (1, speed)
  prop target: entity = none
  prop shade: color = #abc
  prop huge: int = 9007199254740992
  prop negativeZero: int = -0
}`);
  assert.ok(!files.has(headerPath) && !seeds.has(iniPath));
  assert.doesNotMatch(files.get(moduleDir + "RjGame.cpp")!, /GameplaySettings|Defaults->/);
  assert.match(files.get(moduleDir + "RjGame.cpp")!, /R->Rand\(/);
  assert.doesNotMatch(files.get("README.md")!, /Get Class Defaults/);
});

test("TypeScript quoted property names and signed literals produce safe UHT metadata", () => {
  const source = String.raw`game("TuningDemo", "2d");
class Player { 'run "speed"': number = +8; active: boolean = false; }`;
  const result = compileProject([{ path: "main.rj.ts", source }], "unreal", new Set(), parseTypeScript);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const header = result.files.find(file => file.path === headerPath)!.content;
  assert.ok(header.includes(String.raw`DisplayName="Player.run \"speed\""`));
  assert.match(header, /double \w+ = 8\.0;/);
  assert.match(header, /bool bRj_Player_active = false;/);
});

test("reflected keys keep case, Unicode and segment boundaries distinct across reorderings", () => {
  const entities = ["Player", "player", "玩家", "_u73a9_u5bb6", "A_B", "A"].map(entity => `entity ${entity} {
    prop speed = 1; prop Speed = 2; prop 速度 = 3; prop _u901f_u5ea6 = 4; prop B_speed = 5
  }`);
  const fields = (body: string[]) => [...emit("game TuningDemo 3d\n" + body.join("\n")).files.get(headerPath)!
    .matchAll(/DisplayName="([^"]+)"[^\n]*\n  int64 (\w+) =/g)].map(match => [match[1]!, match[2]!] as const);
  const forward = fields(entities);
  assert.equal(forward.length, 30);
  assert.equal(new Set(forward.map(([, key]) => key.toLowerCase())).size, forward.length);
  assert.deepEqual(new Map(forward), new Map(fields([...entities].reverse())));
});

test("UE-authored ini overrides survive re-export, changes of DSL defaults, and removal of settings", () => {
  const root = mkdtempSync(join(tmpdir(), "rj-settings-"));
  const rebuild = (source: string) => { const { files, seeds } = emit(source); writeOutputs(root, files, seeds); };
  try {
    rebuild(sample);
    const config = join(root, iniPath);
    const edited = readFileSync(config, "utf8") + "Rj_Player_speed=13.5\n[Other]\nKeep=true\n";
    writeFileSync(config, edited);
    rebuild(sample.replace("speed: float = 8", "speed: float = 9"));
    assert.match(readFileSync(join(root, headerPath), "utf8"), /Rj_Player_speed = 9.0/);
    assert.equal(readFileSync(config, "utf8"), edited);
    rebuild("game TuningDemo 2d\nentity Player {}\nspawn Player");
    assert.equal(readFileSync(config, "utf8"), edited);
  } finally {
    assert.equal(dirname(resolve(root)), resolve(tmpdir()));
    rmSync(root, { recursive: true, force: true });
  }
});
