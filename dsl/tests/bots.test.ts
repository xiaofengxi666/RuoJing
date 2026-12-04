import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { compileProject } from "../src/api.ts";
import { inferRoles, runBots } from "../src/bots.ts";
import type { BotOptions, BotPersona, BotReport } from "../src/bots.ts";
import { DEFAULT_SCRIPT, webTrace, withWebGame } from "../src/trace.ts";

async function bots(source: string, options: BotOptions = {}): Promise<BotReport> {
  const result = compileProject([{ path: "main.rj", source }]);
  assert.ok(result.ok && result.ir, JSON.stringify(result.diagnostics));
  return runBots(result.ir, result.files.map(f => [f.path, f.content] as [string, string]), { runs: 2, seconds: 12, ...options });
}
const codes = (report: BotReport) => report.diagnostics.map(d => d.code);

const COINS = `game Coins 2d
state score: int = 0
entity Player {
  collider box { width 0.9 height 0.9 }
  prop speed: float = 4
  on update { move(input.axis2("move") * speed) }
  on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin { collider sphere { radius 0.35 trigger } }
spawn Player at (0, 0)
spawn Coin at (3, 2)
spawn Coin at (-4, -3)
spawn Coin at (6, -5)
when score >= 3 { end(win, "done") }`;

test("a healthy game passes, the seek bot wins it and doing nothing does not", async () => {
  const report = await bots(COINS);
  assert.deepEqual(report.diagnostics, []);
  assert.ok(report.ok);
  assert.deepEqual(report.roles, { player: ["Player"], goals: ["Coin"], hazards: [] });
  assert.equal(report.strategies.seek.win, 2);
  assert.equal(report.strategies.idle.win, 0);
  assert.equal(report.strategies.idle.unfinished, 2);
  assert.deepEqual(report.states.score, { min: 0, max: 3 });
  assert.deepEqual(report.entityProperties["Player.speed"], { min: 4, max: 4 });
  assert.deepEqual({ ...report.endings }, { win: 2 });
  assert.equal(report.settledSeconds.length, Object.values(report.strategies).reduce((n, s) => n + s.win + s.lose, 0));
  assert.ok(report.settledSeconds.every(value => value > 0 && value <= 12));
  assert.ok(report.strategies.seek.firstWinSeconds! > 0.5 && report.strategies.seek.firstWinSeconds! < 12);
});

test("endings count each terminal snapshot once and preserve the exact result key", async () => {
  const result = compileProject([{ path: "main.rj", source: `game Ending 2d
when time >= 0.1 { end(lose, "done") }` }]);
  assert.ok(result.ok && result.ir, JSON.stringify(result.diagnostics));
  const files = result.files.map(f => [f.path, f.content] as [string, string]);
  const standard = await runBots(result.ir, files, { runs: 2, seconds: 0.5 });
  assert.deepEqual({ ...standard.endings }, { lose: 6 });
  assert.equal(standard.settledSeconds.length, 6);
  assert.deepEqual({ ...(await runBots(result.ir, files, { runs: 2, seconds: 0.05 })).endings }, {});

  // The language currently exposes win/lose, but the observer counts any runtime result key.
  const custom = files.map(([path, code]): [string, string] => [path,
    path === "src/main.js" ? code.replace("G.result = result", 'G.result = "__proto__"') : code]);
  const report = await runBots(result.ir, custom, { runs: 2, seconds: 0.5 });
  assert.deepEqual({ ...report.endings }, { ["__proto__"]: 6 });
  assert.ok(Object.values(report.strategies).every(stats => stats.lose === 2));
});

test("reports are deterministic for the same options", async () => {
  const source = COINS.replace("state score: int = 0", "state score: int = 0\nstate roll: float = rand()");
  const [a, b] = await Promise.all([bots(source, { seed: 7, runs: 1 }), bots(source, { seed: 8, runs: 1 })]);
  assert.equal(a.states.roll!.min, a.states.roll!.max, "all three policies start with the same roll");
  assert.notEqual(a.states.roll!.min, b.states.roll!.min);
  assert.deepEqual(a, await bots(source, { seed: 7, runs: 1 }));
  const batch = await bots(source, { seed: 7, runs: 2 });
  assert.deepEqual(batch.states.roll, { min: Math.min(a.states.roll!.min, b.states.roll!.min),
    max: Math.max(a.states.roll!.max, b.states.roll!.max) });
});

test("persona decisions and episode reports are deterministic for the same seed", async () => {
  const options: BotOptions = {
    seed: 17, runs: 2, seconds: 6,
    experience: {
      strategy: "seek", rewardState: "score",
      persona: { reactionDelayMs: 150, mistakeRate: 0.21, exploreRate: 0.35, firstScreenOnly: true },
    },
  };
  const first = await bots(COINS, options);
  assert.equal(first.truncated, false);
  assert.deepEqual(await bots(COINS, options), first);
  assert.notDeepEqual(first, await bots(COINS, {
    ...options, experience: { strategy: "seek", rewardState: "score" },
  }));
});

test("novice and skilled personas have distinct outcomes in the same short course", async () => {
  const source = COINS.replace("spawn Coin at (-4, -3)\nspawn Coin at (6, -5)\n", "")
    .replace("when score >= 3", "when score >= 1");
  const options = { seed: 17, runs: 2, seconds: 0.85 };
  const novice = await bots(source, {
    ...options, experience: { strategy: "seek", rewardState: "score", persona: { preset: "novice" } },
  });
  const skilled = await bots(source, {
    ...options, experience: { strategy: "seek", rewardState: "score", persona: { preset: "skilled" } },
  });

  assert.deepEqual(novice.episodes!.map(e => [e.outcome, e.firstReward]), [["unfinished", null], ["unfinished", null]]);
  assert.equal(skilled.strategies.seek.win, 2);
  assert.ok(skilled.episodes!.every(e => e.firstReward !== null && e.firstReward < options.seconds));
});

test("persona reaction timing, mistakes and exploration affect inputs independently", async () => {
  const source = [
    "game Actions 2d",
    "state score: int = 0",
    "state reversed: int = 0",
    "entity Player {",
    '  on update { let x = input.axis2("move").x; if x > 0 { score += 1 } else if x < 0 { score += 1; reversed += 1 } }',
    "  on collide(pickup: Coin) { destroy(pickup) }",
    "}",
    "entity Coin { collider sphere { radius 0.35 trigger } }",
    "spawn Player at (0, 0)",
    "spawn Coin at (3, 0)",
  ].join("\n");
  const withPersona = (persona: BotPersona) => bots(source, {
    seed: 17, runs: 1, hz: 20, seconds: 1,
    experience: { strategy: "seek", rewardState: "score", persona },
  });
  const delayed = await withPersona({ reactionDelayMs: 250 });
  assert.equal(delayed.states.score!.max, 15);
  assert.equal(delayed.episodes![0]!.firstReward, 0.3);
  const mistaken = await withPersona({ mistakeRate: 1 });
  assert.equal(mistaken.states.score!.max, 0);
  const exploring = await withPersona({ exploreRate: 1 });
  assert.ok(exploring.states.reversed!.max > 0);
});

test("omitting a persona preserves the full pre-persona seeded report", async () => {
  const source = COINS.replace("state score: int = 0", "state score: int = 0\nstate movement: int = 0")
    .replace('move(input.axis2("move") * speed)',
      'let direction = input.axis2("move"); move(direction * speed); if direction.x > 0 { movement += 2 } else if direction.x < 0 { movement -= 1 }');
  const report = await bots(source, { seed: 17, runs: 2, seconds: 6 });
  assert.deepEqual(JSON.parse(JSON.stringify(report)), {
    ok: true, diagnostics: [],
    states: { score: { min: 0, max: 3 }, movement: { min: -44, max: 291 } },
    entityProperties: { "Player.speed": { min: 4, max: 4 } },
    endings: { win: 2 },
    settledSeconds: [4.533, 4.533], frames: 1984, truncated: false,
    strategies: {
      idle: { runs: 2, win: 0, lose: 0, unfinished: 2, crashed: 0 },
      random: { runs: 2, win: 0, lose: 0, unfinished: 2, crashed: 0 },
      seek: { runs: 2, win: 2, lose: 0, unfinished: 0, crashed: 0, firstWinSeconds: 4.533 },
    },
    roles: { player: ["Player"], goals: ["Coin"], hazards: [] },
  });
});

test("explicit zeroes and false override every corresponding persona preset field", async () => {
  const options: BotOptions = { seed: 17, runs: 2, seconds: 6, experience: { strategy: "seek", rewardState: "score" } };
  const overridden: BotOptions = {
    ...options, experience: {
      strategy: "seek", rewardState: "score",
      persona: { preset: "novice", reactionDelayMs: 0, mistakeRate: 0, exploreRate: 0, firstScreenOnly: false },
    },
  };
  assert.deepEqual(await bots(COINS, overridden), await bots(COINS, options));
});

for (const dimension of ["2d", "3d"]) {
  test(dimension + " persona first-screen visibility stays at the opening camera", async () => {
    const movedX = dimension === "2d" ? 28 : 11;
    const farX = dimension === "2d" ? 30 : 12;
    const source = [
      "game FirstScreen " + dimension,
      "state score: int = 0",
      "state steering: float = -2",
      "state farX: float = " + farX,
      "entity Player {",
      "  collider box { width 0.9 height 0.9 }",
      '  on update { let direction = input.axis2("move"); steering = direction.x; self.position.x = ' + movedX + " }",
      "  on collide(pickup: Coin) { score += 1; destroy(pickup) }",
      "}",
      "entity Coin { collider sphere { radius 0.35 trigger } }",
      "spawn Player at (0, 0)",
      "spawn Coin at (-5, 0)",
      "spawn Coin at (farX, 0)",
      dimension === "3d" ? "camera follow { target Player height 1 distance 10 }" : "",
    ].join("\n");
    const options: BotOptions = {
      runs: 1, seconds: 2 / 60, seed: 17,
      experience: { strategy: "seek", rewardState: "score" },
    };
    const full = await bots(source, options);
    const limited = await bots(source, {
      ...options, experience: { strategy: "seek", rewardState: "score", persona: { firstScreenOnly: true } },
    });
    assert.equal(full.states.steering!.max, 1);
    assert.equal(limited.states.steering!.max, -1);
  });
}

test("persona validation rejects invalid types, ranges, presets and unknown fields", async () => {
  for (const [persona, field] of [
    [{ reactionDelayMs: 2001 }, "reactionDelayMs"],
    [{ mistakeRate: -0.1 }, "mistakeRate"],
    [{ exploreRate: Infinity }, "exploreRate"],
    [{ firstScreenOnly: "false" }, "firstScreenOnly"],
    [{ preset: "expert" }, "preset"],
    [{ mistakes: 1 }, "mistakes"],
  ] as const) {
    await assert.rejects(bots(COINS, {
      experience: { strategy: "seek", rewardState: "score", persona },
    } as BotOptions), new RegExp(field));
  }
});

test("RJ-Env reset reproduces the seeded opening and timed input events", async () => {
  const source = `game Episode 2d
state score: int = 0
state roll: float = rand()
entity Player {
  on input("action") {
    score += 1
    if score >= 2 { destroy(self); end(lose, "over") }
  }
}
spawn Player at (0, 0)`;
  const result = compileProject([{ path: "main.rj", source }]);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  await withWebGame(result.files.map(f => [f.path, f.content]), page => {
    const env = page.__rj as {
      version: number;
      observe(): { states: Record<string, unknown>; events: unknown[]; time: number; players: number[] };
      reset(seed: number): ReturnType<typeof env.observe>;
      step(input: { press: string[] }): ReturnType<typeof env.observe>;
    };
    const play = () => [env.reset(7), env.step({ press: ["action"] }), env.step({ press: ["action"] })] as const;
    assert.equal(env.version, 1);
    const opening = env.observe();
    const [reset, reward, death] = play();
    assert.deepEqual(opening, reset);
    assert.deepEqual(reward.events, [{ type: "state.changed", time: 1 / 60, state: "score", before: 0, value: 1 }]);
    assert.deepEqual(death.events, [
      { type: "game.ended", time: 2 / 60, outcome: "lose" },
      { type: "player.died", time: 2 / 60, id: 1, entity: "Player" },
      { type: "state.changed", time: 2 / 60, state: "score", before: 1, value: 2 },
    ]);
    assert.deepEqual(death.players, []);
    assert.deepEqual(play(), [reset, reward, death]);
    assert.notEqual(env.reset(9).states.roll, reset.states.roll);
  }, 7);
});

test("a runtime exception is mapped back to the .rj line and fails the report", async () => {
  const report = await bots(`game Crash 2d
state score: int = 0
state target: entity
entity Player {
  collider box { width 1 height 1 }
  on update {
    move(input.axis2("move") * 4)
    if time > 1 { score = int(target.position.x) }
  }
}
spawn Player at (0, 0)
when score >= 5 { end(win, "ok") }`);
  assert.equal(report.ok, false);
  const crash = report.diagnostics.find(d => d.code === "RJD5001")!;
  assert.equal(crash.severity, "error");
  assert.equal(crash.file, "main.rj");
  assert.equal(crash.line, 8);
  assert.match(crash.message, /idle 策略、种子 1、第 6\d 帧/);
  assert.equal(report.strategies.idle.crashed, 2);
  assert.ok(!codes(report).includes("RJD5004"), "a crash is not also reported as ignored input");
});

test("an exception in an initial start handler is reported with its location", async () => {
  const report = await bots(`game LoadCrash 2d
state boss: entity
entity Player {
  collider box { width 1 height 1 }
  on start { boss.position.x = 3 }
  on update { move(input.axis2("move") * 4) }
}
spawn Player at (0, 0)`);
  assert.deepEqual(codes(report), ["RJD5001"]);
  assert.equal(report.diagnostics[0]!.line, 5);
  assert.match(report.diagnostics[0]!.message, /开局生成初始实例时/);
  assert.equal(report.frames, 0);
});

test("settlement observes start handlers and uses the same subsequent ticks as the browser", async () => {
  const source = `game AtStart 2d
state points: int = 0
entity Hero {
  collider none
  on start { end(win, "done"); points += 1 }
  on update { points += 1 }
}
spawn Hero at (0, 0)`;
  assert.ok(codes(await bots(source)).includes("RJD5008"));
  const healthy = source.replace('end(win, "done"); points += 1', 'points += 1; end(win, "done")');
  const compiled = compileProject([{ path: "main.rj", source: healthy }]);
  assert.ok(compiled.ok && compiled.ir);
  const fault = "if (!G.paused && !G.over) tick(dt);";
  const files = compiled.files.map(f => {
    if (f.path !== "src/main.js") return [f.path, f.content] as [string, string];
    assert.ok(f.content.includes(fault));
    return [f.path, f.content.replace(fault, "if (!G.paused) tick(dt);")] as [string, string];
  });
  assert.ok(!codes(await bots(healthy)).includes("RJD5008"));
  const broken = await runBots(compiled.ir, files, { runs: 1, seconds: 0.5 });
  assert.ok(codes(broken).includes("RJD5008"));
});

test("restart replays random initial spawns and entity references after state initialization", async () => {
  const source = `game Replay 2d
state offset: float = rand()
state leader: entity
entity Hero {
  collider none
  prop speed: float = rand(2, 6)
  on start { leader = self }
  on update { move(input.axis2("move") * speed) }
}
spawn Hero at (0, 0)`;
  assert.deepEqual(codes(await bots(source)), []);
  const repairedInitial = `game RepairInitial 2d
state value: float = sqrt(-1)
entity P { collider none
  on start { if value != value { value = 1 } }
}
spawn P at (0, 0)`;
  assert.ok(!codes(await bots(repairedInitial)).includes("RJD5009"));
});

test("bounds include intentional distant spawns and catch players removed below the 3D floor", async () => {
  assert.ok(!codes(await bots(COINS.replace("spawn Coin at (6, -5)", "spawn Coin at (3000, -5)"))).includes("RJD5006"));
  const report = await bots(`game Fall 3d
entity Hero {
  collider none
  on update { move(input.axis2("move")); position.y = -100 }
}
spawn Hero at (0, 0, 0)`);
  assert.ok(report.diagnostics.some(d => d.code === "RJD5006" && d.message.includes("-80")));
});

test("NaN and infinity in states and entity fields are errors", async () => {
  const report = await bots(`game Nan 2d
state count: float = 0
state avg: float = 0
state initial: float = sqrt(-1)
entity Player {
  collider box { width 1 height 1 }
  prop wobble: float = 0
  on update {
    move(input.axis2("move") * 4)
    if time > 0.5 { avg = 10 / count; wobble = sqrt(-1) }
  }
}
spawn Player at (0, 0)`);
  assert.equal(report.ok, false);
  const messages = report.diagnostics.filter(d => d.code === "RJD5002").map(d => d.message);
  assert.ok(messages.some(m => m.startsWith("全局状态 initial 变为 NaN") && m.includes("第 0 帧")), messages.join("\n"));
  assert.ok(messages.some(m => m.startsWith("全局状态 avg 变为 Infinity")), messages.join("\n"));
  assert.ok(messages.some(m => m.startsWith("实体 Player 的 wobble 变为 NaN")), messages.join("\n"));
});

test("held action affects the game and distinct failing source lines are retained", async () => {
  const source = `game Actions 2d
state score: int = 0
state target: entity
entity Hero {
  collider none
  on update {
    if input.down("action") { score += 1 }
  }
}
spawn Hero at (0, 0)`;
  const healthy = await bots(source);
  assert.ok(healthy.states.score!.max > 0);
  assert.deepEqual(codes(healthy), []);
  const broken = await bots(source.replace("score += 1", "score = int(target.position.x)")
    .replace("  }\n}", "    if time > 2 { score = int(target.position.y) }\n  }\n}"));
  assert.deepEqual(broken.diagnostics.filter(d => d.code === "RJD5001").map(d => d.line).sort(), [7, 8]);
});

test("a game that ends on its own within a second points at the when that ended it", async () => {
  const report = await bots(`game Instant 2d
state score: int = 0
state total: int = 0
entity Player {
  collider box { width 1 height 1 }
  on update { move(input.axis2("move") * 4) }
}
spawn Player at (0, 0)
when score >= total { end(win, "收齐了") }`);
  assert.ok(report.ok, "a warning does not fail the report");
  assert.deepEqual(codes(report), ["RJD5003"]);
  assert.equal(report.diagnostics[0]!.line, 9);
  assert.match(report.diagnostics[0]!.message, /第 1 帧.*胜利.*收齐了/);
});

test("input that never changes anything is a warning, including a player that is only a prefab", async () => {
  const still = await bots(COINS.replace("prop speed: float = 4", "prop speed: float = 0"));
  assert.deepEqual(codes(still), ["RJD5004"]);
  const unspawned = await bots(`game Prefab 2d
state score: int = 0
prefab Player {
  collider box { width 1 height 1 }
  on update { move(input.axis2("move") * 4) }
}
entity Coin { collider sphere { radius 0.3 trigger } at (2, 0) }
when score >= 1 { end(win, "ok") }`);
  assert.deepEqual(codes(unspawned), ["RJD5004"]);
});

test("UI buttons count as input, but restart buttons are never pressed", async () => {
  const report = await bots(`game Clicker 2d
state clicks: int = 0
entity Lamp { collider none }
spawn Lamp at (0, 0)
fn again() { restart() }
ui {
  button "点我" at bottom { clicks += 1 }
  button "重开" at topRight { again() }
}
when clicks >= 1000 { end(win, "ok") }`, { runs: 3 });
  assert.ok(!codes(report).includes("RJD5004"), JSON.stringify(report.diagnostics));
  assert.ok(report.states.clicks!.max > 0);
});

test("runaway spawning stops the session early with a warning", async () => {
  const started = Date.now();
  const report = await bots(`game Flood 2d
entity Player {
  collider box { width 1 height 1 }
  on update { move(input.axis2("move") * 4); spawn(Bullet, position) }
}
prefab Bullet { collider none }
spawn Player at (0, 0)`, { maxGrowth: 100 });
  assert.deepEqual(codes(report), ["RJD5005"]);
  assert.match(report.diagnostics[0]!.message, /从开局的 1 个增加到 102 个，其中 Bullet 有 101 个/);
  assert.equal(report.strategies.idle.runs, 1);
  assert.equal(report.strategies.random.runs, 0);
  assert.equal(report.strategies.seek.runs, 0);
  assert.ok(Date.now() - started < 10000);
});

test("the time budget truncates the session instead of running past it", async () => {
  const report = await bots(COINS, { runs: 50, seconds: 60, budgetMs: 1 });
  assert.equal(report.truncated, true);
  assert.ok(report.strategies.idle.runs < 50);
});

test("seek avoids hazards, picks goals from collision handlers and adapts to a flipped axis", async () => {
  const report = await bots(`game Lava 3d
state score: int = 0
state lives: int = 1
entity Player {
  mesh box { width 1 height 1 depth 1 }
  collider box { width 1 height 1 depth 1 }
  rigidbody { gravity false }
  on update { let v = input.axis2("move"); move((v.x * 5, 0, v.y * 5)) }
  on trigger(c: Coin) { score += 1; destroy(c) }
}
entity Coin { mesh sphere { radius 0.3 } collider sphere { radius 0.3 trigger } }
entity Lava {
  mesh box { width 1 height 1 depth 1 }
  collider box { width 1 height 1 depth 1 trigger }
  on trigger(p: Player) { lives = lives - 1 }
}
spawn Player at (0, 0, 0)
spawn Coin at (3, 0, 4)
spawn Coin at (-4, 0, 6)
spawn Coin at (5, 0, 9)
spawn Lava at (-6, 0, -6)
when score >= 3 { end(win, "ok") }
when lives <= 0 { end(lose, "烫") }`);
  assert.deepEqual(report.roles, { player: ["Player"], goals: ["Coin"], hazards: ["Lava"] });
  assert.equal(report.strategies.seek.win, 2, JSON.stringify(report.strategies));
});

test("role inference follows user functions that read input or end the game", () => {
  const result = compileProject([{ path: "main.rj", source: `game Roles 2d
state hp: int = 3
fn steer(): vec2 { return input.axis2("move") }
fn hurt() { hp -= 1 }
entity Hero {
  collider box { width 1 height 1 }
  on update { move(steer() * 3) }
  on collide(s: Spike) { hurt() }
  on collide(g: Gem) { destroy(g) }
}
entity Spike { collider box { width 1 height 1 } }
entity Gem { collider sphere { radius 0.3 trigger } }
entity Bat {
  collider sphere { radius 0.3 }
  on collide(h: Hero) { end(lose, "被咬") }
}
spawn Hero at (0, 0)
spawn Spike at (3, 0)
spawn Gem at (0, 3)
spawn Bat at (-3, 0)
when hp <= 0 { end(lose, "倒下") }` }]);
  assert.ok(result.ok && result.ir);
  const roles = inferRoles(result.ir);
  assert.deepEqual([...roles.players], ["Hero"]);
  assert.deepEqual([...roles.goals], ["Gem"]);
  assert.deepEqual([...roles.hazards].sort(), ["Bat", "Spike"]);
});

test("the simulation hook leaves the scripted trace unchanged", async () => {
  const result = compileProject([{ path: "main.rj", source: COINS }]);
  const files = result.files.map(f => [f.path, f.content] as [string, string]);
  const first = await webTrace(files, DEFAULT_SCRIPT);
  await runBots(result.ir!, files, { runs: 1, seconds: 2 });
  assert.deepEqual(await webTrace(files, DEFAULT_SCRIPT), first);
});

test("rjc bots writes the JSON report and skips projects with native code", () => {
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  const dir = mkdtempSync(join(tmpdir(), "rjc-bots-"));
  try {
    writeFileSync(join(dir, "main.rj"), COINS);
    const ok = spawnSync(process.execPath, [cli, "bots", dir, "--runs", "1", "--seconds", "5"], { encoding: "utf8" });
    assert.equal(ok.status, 0, ok.stderr);
    const report = JSON.parse(ok.stdout);
    assert.equal(report.ok, true);
    assert.equal(report.strategies.seek.runs, 1);

    writeFileSync(join(dir, "main.rj"), COINS + `\nextern fn shake(amount: float)`);
    const skipped = spawnSync(process.execPath, [cli, "bots", dir], { encoding: "utf8" });
    assert.equal(skipped.status, 0, skipped.stderr);
    assert.equal(JSON.parse(skipped.stdout).skipped, "extern");

    const bad = spawnSync(process.execPath, [cli, "bots", dir, "--runs", "0"], { encoding: "utf8" });
    assert.equal(bad.status, 1);
    assert.match(JSON.parse(bad.stdout).error, /--runs/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("rjc bots shortens a seeded crash and replays the same source location", () => {
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  const fixture = readFileSync(new URL("../test-data/diagnostics/bots-runtime-error.rj", import.meta.url), "utf8");
  const dir = mkdtempSync(join(tmpdir(), "rjc-replay-"));
  const main = join(dir, "main.rj");
  const saved = join(dir, "report.json");
  const source = fixture.replace("time > 1", 'input.down("action")');
  const run = (...args: string[]) => spawnSync(process.execPath, [cli, "bots", dir, ...args], { encoding: "utf8" });
  try {
    writeFileSync(main, source);
    const failed = run("--runs", "1", "--seconds", "2");
    assert.equal(failed.status, 1, failed.stderr);
    const report = JSON.parse(failed.stdout);
    const { route, diagnostic, originalInputs } = report.reproduction;
    assert.ok(originalInputs > 1);
    assert.equal(route.inputs.length, 1);
    assert.deepEqual(route.inputs[0].input, { down: ["action"] });
    assert.equal(diagnostic.line, 8);

    writeFileSync(saved, failed.stdout);
    const replay = run("--replay", saved);
    assert.equal(replay.status, 1, replay.stderr);
    const result = JSON.parse(replay.stdout);
    assert.equal(result.frame, route.frames);
    assert.equal(result.diagnostics[0].file, diagnostic.file);
    assert.equal(result.diagnostics[0].line, diagnostic.line);
    assert.equal(result.diagnostics[0].col, diagnostic.col);
    assert.equal(result.diagnostics[0].code, "RJD5001");

    writeFileSync(main, source.replace("int(target.position.x)", "1"));
    const fixed = run("--replay", saved);
    assert.equal(fixed.status, 0, fixed.stdout || fixed.stderr);
    assert.equal(JSON.parse(fixed.stdout).ok, true);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("the instant-win fixture shipped with the compiler is caught", async () => {
  const source = readFileSync(new URL("../test-data/coin.rj", import.meta.url), "utf8");
  const report = await bots(source, { runs: 1 });
  assert.deepEqual(codes(report), ["RJD5003"]);
});
