// 无头试玩（rjc bots）：在 Node 里执行 Web 生成物，用几种输入策略、多个随机种子批量试玩，
// 报告运行期才会暴露、编译检查发现不了的问题（异常、NaN、开局即结束、输入无效、实体失控）。
// 不开浏览器、不调用模型；渲染、真实输入设备与模型资源加载不在范围内。
// 借鉴 KBEngine bots 进程「批量假客户端按脚本游玩」的思路，只参考设计，未复制代码。
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import type { Diagnostic, Pos } from "./diag.ts";
import { diag, warn } from "./diag.ts";
import { callsAny, closure, endsWith, inferRoles, type Roles } from "./roles.ts";
export { inferRoles } from "./roles.ts";
import type { Ir } from "./ir.ts";
import { decodeMap, lookup } from "./sourcemap.ts";
import type { DecodedMap } from "./sourcemap.ts";
import { GameLoadError, withWebGame } from "./trace.ts";
import { WEB_PERSPECTIVE, web2dExtents } from "./gen/web.ts";
import { reduceBotRoute, replayBotRoute, type BotInput as Input, type BotRoute } from "./bot-replay.ts";

type PersonaPreset = "novice" | "casual" | "skilled" | "explorer";

export type BotPersona = {
  preset?: PersonaPreset;
  reactionDelayMs?: number;
  mistakeRate?: number;
  exploreRate?: number;
  firstScreenOnly?: boolean;
};

type ResolvedBotPersona = Required<Omit<BotPersona, "preset">>;
type PersonaNumber = "reactionDelayMs" | "mistakeRate" | "exploreRate";

const BASE_PERSONA: ResolvedBotPersona = {
  reactionDelayMs: 0, mistakeRate: 0, exploreRate: 0, firstScreenOnly: false,
};
const PERSONA_PRESETS: Record<PersonaPreset, ResolvedBotPersona> = {
  novice: { reactionDelayMs: 300, mistakeRate: 0.18, exploreRate: 0.12, firstScreenOnly: true },
  casual: { reactionDelayMs: 150, mistakeRate: 0.07, exploreRate: 0.10, firstScreenOnly: false },
  skilled: { reactionDelayMs: 50, mistakeRate: 0, exploreRate: 0, firstScreenOnly: false },
  explorer: { reactionDelayMs: 120, mistakeRate: 0.04, exploreRate: 0.45, firstScreenOnly: false },
};

export function resolveBotPersona(value: unknown): ResolvedBotPersona {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("玩家画像须为对象");
  const data = value as Record<string, unknown>;
  for (const field of Object.keys(data)) {
    if (field !== "preset" && !Object.hasOwn(BASE_PERSONA, field)) throw Error("未知画像字段 " + field);
  }
  const preset = data.preset;
  if (preset !== undefined && (typeof preset !== "string" || !Object.hasOwn(PERSONA_PRESETS, preset))) {
    throw Error("未知画像 preset，可选 novice、casual、skilled、explorer");
  }
  const base = preset === undefined ? BASE_PERSONA : PERSONA_PRESETS[preset as PersonaPreset];
  const number = (field: PersonaNumber, max: number): number => {
    const current = data[field];
    if (current === undefined) return base[field];
    if (typeof current !== "number" || !Number.isFinite(current) || current < 0 || current > max) {
      throw Error(field + " 须为 0 到 " + max + " 之间的有限数字");
    }
    return current;
  };
  const firstScreenOnly = data.firstScreenOnly;
  if (firstScreenOnly !== undefined && typeof firstScreenOnly !== "boolean") {
    throw Error("firstScreenOnly 须为布尔值");
  }
  return {
    reactionDelayMs: number("reactionDelayMs", 2000),
    mistakeRate: number("mistakeRate", 1),
    exploreRate: number("exploreRate", 1),
    firstScreenOnly: firstScreenOnly ?? base.firstScreenOnly,
  };
}

export type BotOptions = {
  runs?: number;         // 随机种子个数；每个种子三种策略各玩一局
  seconds?: number;      // 每局最长游戏时间（秒）
  hz?: number;
  seed?: number;
  budgetMs?: number;     // 总耗时上限，超出后停止开新局并标记 truncated
  maxGrowth?: number;    // 存活实体比开局多出的上限，超出即报 RJD5005 并结束该局
  persona?: BotPersona;   // 批量试玩中三种策略共用的画像；体验测量可为所选策略单独覆盖
  experience?: { strategy: StrategyName; rewardState: string; persona?: BotPersona };
  reproduce?: boolean;
};
export type StrategyName = "idle" | "random" | "seek";
export type Episode = {
  seed: number;
  firstReward: number | null;
  firstDeath: number | null;
  elapsed: number;
  outcome: "win" | "lose" | "unfinished";
};
export type StrategyStats = { runs: number; win: number; lose: number; unfinished: number; crashed: number; firstWinSeconds?: number };
export type BotReport = {
  ok: boolean;
  diagnostics: Diagnostic[];
  strategies: Record<StrategyName, StrategyStats>;
  /** 数值状态在所有对局里出现过的范围，用来判断玩法有没有推进（如得分从未增加）。 */
  states: Record<string, { min: number; max: number }>;
  entityProperties: Record<string, { min: number; max: number }>;
  /** Exact terminal result keys from the played episodes, excluding restarts and probes. */
  endings: Record<string, number>;
  /** Elapsed simulation time for wins and losses only, excluding post-game probes. */
  settledSeconds: number[];
  /** seek 策略据源码推断的角色：读取输入的实体、要去碰的目标、要躲开的危险。 */
  roles: { player: string[]; goals: string[]; hazards: string[] };
  frames: number;
  truncated: boolean;
  episodes?: Episode[];
  reproduction?: { route: BotRoute; originalInputs: number; diagnostic: Diagnostic };
};

export const BOT_DEFAULTS = { runs: 6, seconds: 30, hz: 60, seed: 1, budgetMs: 20000, maxGrowth: 500 };
const STRATEGIES: StrategyName[] = ["idle", "random", "seek"];
const INSTANT_END_SECONDS = 1;
const MAX_PER_CODE = 3;

type Ent = { id: number; type: string; p: number[]; r: number[]; s: number[]; yaw: number; g?: boolean; props: Record<string, unknown> };
type Snap = { t: number; phase: "playing" | "over"; result: string; msg: string; S: Record<string, unknown>; E: Ent[] };
type Sim = {
  snapshot(): Snap;
  step(input: Input, dt: number): Snap;
  restart(): Snap;
  restart(button: number): Snap | null;
  observe(onEnd: (state: Snap["S"]) => void, onFall: (type: string, y: number) => void): void;
};
type Policy = (snap: Snap, frame: number) => Input;
type ObservationEvent = { time: number } & (
  { type: "state.changed"; state: string; before: number; value: number }
  | { type: "player.died"; id: number; entity: string }
  | { type: "game.ended"; outcome: "win" | "lose" }
);
type Observation = { time: number; phase: Snap["phase"]; result: string; message: string; states: Snap["S"]; entities: Ent[]; events: ObservationEvent[] };
type Environment = { version: number; observe(): Observation; step(input: Input, dt: number): Observation };

function botFrame(state: Observation): Snap {
  return { t: state.time, phase: state.phase, result: state.result, msg: state.message, S: state.states, E: state.entities };
}

/** files 须是同一份 ir 编译出的 Web 生成物（含 src/main.js.map，用于把异常位置映射回源码）。 */
export async function runBots(ir: Ir, files: Iterable<[string, string | Uint8Array]>, options: BotOptions = {}): Promise<BotReport> {
  const o = { ...BOT_DEFAULTS, ...options };
  const { persona: requestedPersona = o.persona } = o.experience ?? {};
  const persona = requestedPersona === undefined ? undefined : resolveBotPersona(requestedPersona);
  const entries = [...files];
  const map = gameMap(entries);
  const roles = inferRoles(ir);
  const findings = new Findings();
  const report: BotReport = {
    ok: true, diagnostics: [], states: Object.create(null), entityProperties: Object.create(null),
    endings: Object.create(null), settledSeconds: [], frames: 0, truncated: false,
    strategies: Object.fromEntries(STRATEGIES.map(s => [s, { runs: 0, win: 0, lose: 0, unfinished: 0, crashed: 0 }])) as BotReport["strategies"],
    roles: { player: [...roles.players].sort(), goals: [...roles.goals].sort(), hazards: [...roles.hazards].sort() },
  };
  if (o.experience) report.episodes = [];
  await play(entries, ir, roles, o, map, findings, report, persona);
  report.diagnostics = findings.list;
  report.ok = !report.diagnostics.some(d => d.severity === "error");
  if (findings.reproduction) {
    const { route, diagnostic, signature } = findings.reproduction;
    try {
      const reduced = await reduceBotRoute(entries, route, error => crashSignature(error, map) === signature);
      if (reduced && reduced.inputs.length <= 32) {
        report.reproduction = { route: reduced, originalInputs: route.inputs.length, diagnostic };
      }
    } catch {
      // The original diagnostic still applies if the optional replay fails to load.
    }
  }
  return report;
}

function gameMap(files: [string, string | Uint8Array][]): DecodedMap | undefined {
  const text = files.find(([path]) => path === "src/main.js.map")?.[1];
  return text === undefined ? undefined : decodeMap(typeof text === "string" ? text : new TextDecoder().decode(text));
}

export async function replayBotCrash(files: [string, string | Uint8Array][], route: BotRoute) {
  const result = await replayBotRoute(files, route, performance.now() + BOT_DEFAULTS.budgetMs);
  if (result === undefined) throw Error("无头试玩重放超时");
  if (!result) return { ok: true, diagnostics: [] };
  const diagnostic = crashDiagnostic(result.error, gameMap(files), undefined, result.frame, route.seed);
  if (result.frame === 0 && !diagnostic.file) throw result.error;
  return { ok: false, diagnostics: [diagnostic], frame: result.frame };
}

async function play(files: [string, string | Uint8Array][], ir: Ir, roles: Roles, o: typeof BOT_DEFAULTS & Pick<BotOptions, "experience" | "reproduce">,
  map: DecodedMap | undefined, findings: Findings, report: BotReport, persona?: ResolvedBotPersona): Promise<void> {
  const dt = 1 / o.hz, maxFrames = Math.max(1, Math.round(o.seconds * o.hz));
  const deadline = performance.now() + o.budgetMs;
  const endsOrRestarts = closure(ir, body => callsAny(body, ["restart", "end"]));
  const clickable = ir.ui.flatMap((item, i) => item.kind === "button" && !endsOrRestarts(item.body) ? [i] : []);
  const restarts = closure(ir, body => callsAny(body, ["restart"]));
  const restartButtons = ir.ui.flatMap((item, i) => item.kind === "button" && restarts(item.body) ? [i] : []);
  const instantEnd = instantEndPositions(ir);
  // 输入是否改变过游戏：与同一种子下完全不操作的那一局逐帧比较，出现过任何差异即为 true
  let inputMatters = false, compared = false, seekUnfinished = 0, allSeekStalled = true;
  let firstStall: { seed: number; seconds: number } | undefined;
  for (let i = 0; i < o.runs; i++) {
    const gameSeed = (o.seed + i) >>> 0;
    const idle: string[] = [];
    for (const [index, strategy] of STRATEGIES.entries()) {
      if (o.experience && strategy !== o.experience.strategy) continue;
      if (performance.now() >= deadline) { report.truncated = true; return; }
      const stats = report.strategies[strategy];
      stats.runs++;
      const rng = mulberry32(mix(gameSeed, index + 1));
      const policy = makePolicy(strategy, ir.dimension, roles, clickable, rng);
      const inputs: BotRoute["inputs"] | undefined = o.reproduce && !findings.reproduction ? [] : undefined;
      // 只保留基线快照的摘要；大量实体、多帧的对局也只占每帧固定大小的空间。
      const compareFrame = (snap: Snap, frame: number) => {
        if (inputMatters) return;
        const digest = createHash("sha256").update(JSON.stringify(snap)).digest("hex");
        if (strategy === "idle") idle.push(digest);
        else if (frame <= idle.length) {
          compared = true;
          inputMatters = digest !== idle[frame - 1];
        }
      };
      try {
        // 每局从模块加载开始运行，让 state 初值和首批实体的 on start 也使用本局种子。
        await withWebGame(files, page => {
          const sim = page.__ruojingSim as Sim | undefined;
          const env = page.__rj as Environment | undefined;
          if (!sim || env?.version !== 1) throw Error("生成物缺少 RJ-Env v1 试玩接口");
          let observation = env.observe();
          const opening = botFrame(observation);
          let decide = policy;
          if (persona) {
            const view = persona.firstScreenOnly && strategy === "seek"
              ? firstScreenVisibility(ir, opening, page.innerWidth as number, page.innerHeight as number)
              : undefined;
            decide = personaPolicy(policy, persona, strategy, roles, rng, o.hz, view);
          }
          const rewardKey = o.experience?.rewardState;
          const initialReward = rewardKey === undefined ? undefined : opening.S[rewardKey];
          if (rewardKey !== undefined && (typeof initialReward !== "number" || !Number.isFinite(initialReward))) {
            throw Error(`开局缺少有限数值奖励状态 ${rewardKey}`);
          }
          let firstReward: number | null = null, firstDeath: number | null = null;
          const recordExperience = () => {
            for (const event of observation.events) {
              if (event.type === "state.changed" && event.state === rewardKey && event.value > event.before) firstReward ??= event.time;
              if (event.type === "player.died") firstDeath ??= event.time;
            }
          };
          if (o.experience) recordExperience();
          let snap = opening;
          let atEnd = (page.__ruojingBotEvents as { openingEnd?: Snap["S"] }).openingEnd;
          sim.observe(states => { atEnd = states; }, (type, y) => {
            if (roles.players.has(type)) findings.add(`fall:${type}`, warn("RJD5006",
              `${type} 在 ${strategy} 策略、种子 ${gameSeed} 跌至 y=${round(y)}，触发 3D 场地的 -80 米清理线`));
          });
          const limit = { opening: snap.E.length, growth: o.maxGrowth, bounds: openingBounds(opening) };
          observe(snap, 0, strategy, gameSeed, limit, findings, report);
          let frame = 0;
          let lastChange = 0, lastSample = JSON.stringify([snap.S, snap.E]);
          let attempted = false;
          while (snap.phase !== "over" && frame < maxFrames) {
            if (performance.now() >= deadline) { report.truncated = true; break; }
            const input = decide(snap, ++frame);
            if (inputs && Object.keys(input).length) inputs.push({ frame, input });
            if (strategy === "seek" && Object.keys(input).length) attempted = true;
            try {
              observation = env.step(input, dt);
              snap = botFrame(observation);
            } catch (error) {
              findings.crash(error, map, strategy, frame, gameSeed,
                inputs && { seed: gameSeed, hz: o.hz, frames: frame, inputs });
              stats.crashed++;
              return;
            }
            report.frames++;
            if (o.experience) recordExperience();
            if (!observe(snap, frame, strategy, gameSeed, limit, findings, report)) {
              stats.unfinished++;
              return;
            }
            compareFrame(snap, frame);
            if (strategy === "seek") {
              const sample = JSON.stringify([snap.S, snap.E]);
              if (sample !== lastSample) { lastChange = frame; lastSample = sample; }
            }
          }
          report.episodes?.push({ seed: gameSeed, firstReward, firstDeath, elapsed: snap.t,
            outcome: snap.phase === "over" ? (snap.result === "win" ? "win" : "lose") : "unfinished" });
          if (snap.phase !== "over") {
            stats.unfinished++;
            if (strategy === "seek") {
              seekUnfinished++;
              const seconds = (frame - lastChange) * dt;
              if (attempted && lastChange > 0 && seconds >= 5) firstStall ??= { seed: gameSeed, seconds };
              else allSeekStalled = false;
            }
          } else {
            if (snap.result) report.endings[snap.result] = (report.endings[snap.result] ?? 0) + 1;
            report.settledSeconds.push(round(frame * dt));
            if (snap.result === "win") {
              stats.win++;
              stats.firstWinSeconds = Math.min(stats.firstWinSeconds ?? Infinity, round(snap.t));
            } else stats.lose++;
            if (strategy === "idle" && snap.t <= INSTANT_END_SECONDS + 1e-9) {
              findings.add(`instant:${snap.result}`, warn("RJD5003",
                `不做任何操作，第 ${frame} 帧（${snap.t.toFixed(2)} 秒）就以「${snap.result === "win" ? "胜利" : "失败"}」结束：${snap.msg || "（无结算文字）"}`,
                instantEnd.get(snap.result) ?? {}));
            }
          }
          if (!report.truncated) {
            try {
              const button = snap.phase === "playing" && strategy !== "idle" && restartButtons.length
                ? restartButtons[(i * 2 + index - 1) % restartButtons.length] : undefined;
              checkRoundEnd(sim, opening, snap, atEnd, dt, gameSeed, strategy, findings, deadline, report, button);
            } catch (error) {
              findings.crash(error, map, strategy, frame + 1, gameSeed);
            }
          }
        }, gameSeed);
      } catch (error) {
        if (!(error instanceof GameLoadError) || error.original instanceof SyntaxError) throw error;
        // 缺少模块等加载故障交给调用方，仅把可映射到 DSL 源码的初始化异常记为游戏错误。
        if (!findings.crash(error.original, map, strategy, 0, gameSeed,
          inputs && { seed: gameSeed, hz: o.hz, frames: 0, inputs })) throw error;
        stats.crashed++;
      }
      if (report.truncated || findings.has("entities")) return;
    }
  }
  // 开局即结束或运行出错时输入来不及起作用，先修那些问题，不再叠加「输入无效」
  if (compared && !inputMatters && !findings.has("instant:") && !findings.list.some(d => d.severity === "error")) {
    findings.add("input", warn("RJD5004", "方向、跳跃、动作、点按和界面按钮都没有改变任何实体或状态：每一局都与不操作时逐帧相同"));
  } else if (firstStall && allSeekStalled && seekUnfinished === o.runs && !findings.list.some(d => d.severity === "error")) {
    findings.add("stall", warn("RJD5007", `寻找目标策略在所有种子中均中途停滞，种子 ${firstStall.seed} 的状态与实体已连续 ${round(firstStall.seconds)} 秒没有变化`));
  }
}

/** 检查同帧的结算尾部、后续逻辑帧和真正的重开；这些探针不计入胜率或正常玩法的数值范围。 */
function checkRoundEnd(sim: Sim, opening: Snap, last: Snap, atEnd: Snap["S"] | undefined, dt: number,
  seed: number, strategy: StrategyName, findings: Findings, deadline: number, report: BotReport, button?: number): void {
  if (last.phase === "over") {
    const frozen = atEnd ?? last.S;
    const check = (snap: Snap) => {
      for (const key of Object.keys(frozen)) {
        if (typeof frozen[key] === "number" && !Object.is(frozen[key], snap.S[key])) {
          findings.add(`end:${key}`, diag("RJD5008", `结算后数值状态 ${key} 从 ${frozen[key]} 变为 ${snap.S[key]}（${strategy} 策略、种子 ${seed}）`));
        }
      }
    };
    check(last);
    const input: Input = { move: [1, 0], press: ["jump", "action"], down: ["jump", "action"], tap: true };
    for (let i = 0; i < Math.ceil(1 / dt); i++) {
      if (performance.now() >= deadline) { report.truncated = true; return; }
      check(sim.step(input, dt));
    }
  }
  const reset = (button === undefined ? null : sim.restart(button)) ?? sim.restart();
  for (const key of Object.keys(opening) as (keyof Snap)[]) {
    if (!isDeepStrictEqual(opening[key], reset[key])) {
      let field: string = key;
      if (key === "E") field = "实体列表或属性";
      if (key === "S") {
        const names = new Set([...Object.keys(opening.S), ...Object.keys(reset.S)]);
        field = "state " + [...names].find(name => !isDeepStrictEqual(opening.S[name], reset.S[name]));
      }
      findings.add(`restart:${field}`, diag("RJD5009", `同一种子重开后，${field} 与第 0 帧不一致（${strategy} 策略、种子 ${seed}）`));
      break;
    }
  }
}

function openingBounds(snap: Snap): { min: number[]; max: number[] } {
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const e of snap.E) {
    e.p.forEach((v, i) => {
      if (Number.isFinite(v)) { min[i] = Math.min(min[i]!, v); max[i] = Math.max(max[i]!, v); }
    });
  }
  for (let i = 0; i < 3; i++) {
    if (!Number.isFinite(min[i])) min[i] = max[i] = 0;
    const margin = Math.max(1000, 10 * (max[i]! - min[i]!));
    min[i] = min[i]! - margin;
    max[i] = max[i]! + margin;
  }
  return { min, max };
}

function observeNumber(ranges: BotReport["states"], name: string, value: unknown): void {
  if (typeof value !== "number" || !Number.isFinite(value)) return;
  const range = ranges[name] ??= { min: value, max: value };
  range.min = Math.min(range.min, value);
  range.max = Math.max(range.max, value);
}

/** 检查一帧的快照；返回 false 表示该局不能继续（实体失控）。 */
function observe(snap: Snap, frame: number, strategy: StrategyName, seed: number,
  limit: { opening: number; growth: number; bounds: ReturnType<typeof openingBounds> }, findings: Findings, report: BotReport): boolean {
  const where = `${strategy} 策略、种子 ${seed}、第 ${frame} 帧（${snap.t.toFixed(2)} 秒）`;
  const { bounds } = limit;
  for (const [name, value] of Object.entries(snap.S)) {
    observeNumber(report.states, name, value);
    if (nonFinite(value)) findings.add(`nan:state:${name}`, diag("RJD5002", `全局状态 ${name} 变为 ${show(value)}（${where}）`));
  }
  for (const e of snap.E) {
    const properties = Object.entries(e.props);
    for (const [name, value] of properties) {
      observeNumber(report.entityProperties, `${e.type}.${name}`, value);
    }
    const axis = e.p.findIndex((v, i) => Number.isFinite(v) && (v < bounds.min[i]! || v > bounds.max[i]!));
    if (axis !== -1) findings.add(`bounds:${e.type}`, warn("RJD5006",
      `实体 ${e.type} 的 ${"xyz"[axis]}=${round(e.p[axis]!)} 超出开场布局的试玩警戒范围 [${round(bounds.min[axis]!)}, ${round(bounds.max[axis]!)}]（${where}）`));
    const fields: [string, unknown][] = [["position", e.p], ["rotation", e.r], ["scale", e.s], ["朝向", e.yaw],
      ...properties];
    for (const [field, value] of fields) {
      if (nonFinite(value)) findings.add(`nan:${e.type}.${field}`, diag("RJD5002", `实体 ${e.type} 的 ${field} 变为 ${show(value)}（${where}）`));
    }
  }
  if (snap.E.length > limit.opening + limit.growth) {
    const counts = new Map<string, number>();
    for (const e of snap.E) counts.set(e.type, (counts.get(e.type) ?? 0) + 1);
    const [type, count] = [...counts].sort((a, b) => b[1] - a[1])[0]!;
    findings.add("entities", warn("RJD5005",
      `同时存活的实体从开局的 ${limit.opening} 个增加到 ${snap.E.length} 个，其中 ${type} 有 ${count} 个（${where}），该局提前结束`));
    return false;
  }
  return true;
}

// ---------- 输入策略 ----------

function makePolicy(strategy: StrategyName, dimension: "2d" | "3d", roles: Roles, clickable: number[], rng: () => number): Policy {
  if (strategy === "idle") return () => ({});
  if (strategy === "random") return randomPolicy(rng, clickable);
  return seekPolicy(rng, dimension, roles);
}

function personaPolicy(policy: Policy, persona: ResolvedBotPersona, strategy: StrategyName, roles: Roles, rng: () => number,
  hz: number, visible?: (position: number[]) => boolean): Policy {
  const delayFrames = Math.round(persona.reactionDelayMs * hz / 1000);
  const pending: Input[] = [];
  return (snap, frame) => {
    const seen = visible ? { ...snap, E: snap.E.filter(e => roles.players.has(e.type) || visible(e.p)) } : snap;
    let input = policy(seen, frame);
    if (strategy === "seek" && persona.exploreRate > 0 && rng() < persona.exploreRate) {
      const angle = rng() * 2 * Math.PI;
      input = { ...input, move: [Math.cos(angle), Math.sin(angle)] };
    }
    if (delayFrames > 0) {
      pending.push(input);
      if (pending.length <= delayFrames) return {};
      input = pending.shift()!;
    }
    if (persona.mistakeRate > 0 && rng() < persona.mistakeRate) {
      const choice = rng();
      if (choice < 1 / 3) return {};
      const key = choice < 2 / 3 ? "jump" : "action";
      return { press: [key], down: [key] };
    }
    return input;
  };
}

/** Freeze the renderer's opening view; only the policy's perception uses this geometry. */
function firstScreenVisibility(ir: Ir, opening: Snap, width: number, height: number): (position: number[]) => boolean {
  if (ir.dimension === "2d") {
    const [extentX, extentY] = web2dExtents(ir);
    const scale = Math.min(width / (2 * extentX), height / (2 * extentY));
    const halfWidth = width / (2 * scale), halfHeight = height / (2 * scale);
    return ([x, y]) => Math.abs(x!) <= halfWidth && Math.abs(y!) <= halfHeight;
  }
  const camera = ir.camera;
  let eye: number[], target: number[], fov = WEB_PERSPECTIVE.fov;
  if (camera.mode === "fixed") {
    eye = camera.at;
    target = camera.look;
    fov = camera.fov || fov;
  } else {
    const follow = opening.E.find(e => e.type === camera.target) ?? opening.E[0];
    const [x, y, z] = follow?.p ?? [0, 0, 0];
    eye = follow ? [x!, y! + camera.height, z! + camera.distance] : [0, 0, 0];
    target = follow ? [x!, y! + 1, z!] : [0, 0, -1];
  }
  const dx = target[0]! - eye[0]!, dy = target[1]! - eye[1]!;
  // Match the Web camera's stable orientation for a vertical look direction.
  const dz = dx === 0 && target[2] === eye[2] ? -0.0001 * Math.abs(dy || 1) : target[2]! - eye[2]!;
  const length = Math.hypot(dx, dy, dz);
  const fx = dx / length, fy = dy / length, fz = dz / length;
  const horizontal = Math.hypot(fx, fz);
  const rx = -fz / horizontal, rz = fx / horizontal;
  const ux = -rz * fy, uy = rz * fx - rx * fz, uz = rx * fy;
  const tangent = Math.abs(Math.tan(fov * Math.PI / 360)), aspect = width / height;
  return point => {
    const x = point[0]! - eye[0]!, y = point[1]! - eye[1]!, z = point[2]! - eye[2]!;
    const depth = x * fx + y * fy + z * fz;
    const halfHeight = depth * tangent;
    return depth >= WEB_PERSPECTIVE.near && depth <= WEB_PERSPECTIVE.far
      && Math.abs(x * rx + z * rz) <= halfHeight * aspect
      && Math.abs(x * ux + y * uy + z * uz) <= halfHeight;
  };
}

/** 分段随机：每段 15–45 帧保持一个方向，段首可能按跳跃/动作、点按屏幕或点界面按钮。 */
function randomPolicy(rng: () => number, clickable: number[]): Policy {
  let until = 0;
  let move: [number, number] | undefined;
  let hold: string[] = [];
  return (_snap, frame) => {
    const input: Input = {};
    if (frame >= until) {
      until = frame + 15 + Math.floor(rng() * 31);
      const angle = rng() * Math.PI * 2, speed = 0.5 + rng() * 0.5;
      move = rng() < 0.15 ? undefined : [Math.cos(angle) * speed, Math.sin(angle) * speed];
      hold = rng() < 0.15 ? ["jump"] : [];
      const press = [...(rng() < 0.35 ? ["jump"] : []), ...(rng() < 0.25 ? ["action"] : [])];
      if (press.length) { input.press = press; hold = [...new Set([...hold, ...press])]; }
      if (rng() < 0.2) { input.tap = true; input.pointer = [rng() * 2 - 1, rng() * 2 - 1]; }
      if (clickable.length && rng() < 0.15) input.click = clickable[Math.floor(rng() * clickable.length)]!;
    }
    if (move) input.move = move;
    if (hold.length) input.down = hold;
    return input;
  };
}

/**
 * 朝最近的目标走：目标是与玩家实体有碰撞处理、且处理里不判负的实体类型；靠近危险时绕开。
 * 1.5 秒没有更接近目标就换一个目标并随机绕行半秒；没有目标时在附近随机找点走。
 * 方向先按标准写法 move(input.axis2("move") * speed) 换算（2d 为 xy，3d 为 (x, -z)）；
 * 作者自己换算了轴向（如 3d 写 move((v.x, 0, v.y))）时，按实际位移与输入方向的符号统计翻转该轴。
 */
function seekPolicy(rng: () => number, dimension: "2d" | "3d", roles: Roles): Policy {
  const plane = (from: number[], to: number[]): [number, number] =>
    dimension === "3d" ? [to[0]! - from[0]!, -(to[2]! - from[2]!)] : [to[0]! - from[0]!, to[1]! - from[1]!];
  let target: number | undefined, best = Infinity, since = 0, detour = 0;
  let detourDir: [number, number] = [1, 0];
  let waypoint: number[] | undefined, waypointUntil = 0;
  const skip = new Map<number, number>();
  const sign: [number, number] = [1, 1], agree: [number, number] = [0, 0];
  let last: { id: number; p: number[]; move: [number, number] } | undefined;
  return (snap, frame) => {
    const player = snap.E.find(e => roles.players.has(e.type));
    if (!player) return {};
    if (last && last.id === player.id) {
      const moved = plane(last.p, player.p);
      for (const axis of [0, 1] as const) {
        const intended = last.move[axis];
        if (Math.abs(intended) < 0.3 || Math.abs(moved[axis]) < 1e-4) continue;
        agree[axis] += Math.sign(intended) === Math.sign(moved[axis]) ? 1 : -1;
        if (agree[axis] <= -12) { sign[axis] = -sign[axis]; agree[axis] = 0; }
      }
    }
    const input: Input = {};
    // 记下翻转前的期望方向，下一帧用实际位移校准
    const finish = (): Input => {
      last = { id: player.id, p: player.p, move: input.move ?? [0, 0] };
      if (input.move) input.move = [input.move[0] * sign[0], input.move[1] * sign[1]];
      if (input.press) input.down = input.press;
      return input;
    };
    if (frame % 30 === 0) input.press = ["action"];
    if (detour > 0) {
      detour--;
      input.move = detourDir;
      if (detour % 15 === 0) input.press = [...(input.press ?? []), "jump"];
      return finish();
    }
    let goal = undefined as number[] | undefined;
    let goalId = -1;
    let nearest = Infinity;
    for (const e of snap.E) {
      if (!roles.goals.has(e.type) || (skip.get(e.id) ?? 0) > frame) continue;
      const d = Math.hypot(...plane(player.p, e.p));
      if (d < nearest) { nearest = d; goal = e.p; goalId = e.id; }
    }
    if (!goal) {
      if (!waypoint || frame >= waypointUntil) {
        const angle = rng() * Math.PI * 2, r = 3 + rng() * 5;
        const [dx, dy] = [Math.cos(angle) * r, Math.sin(angle) * r];
        waypoint = dimension === "3d" ? [player.p[0]! + dx, player.p[1]!, player.p[2]! - dy] : [player.p[0]! + dx, player.p[1]! + dy, 0];
        waypointUntil = frame + 120;
      }
      goal = waypoint;
      nearest = Math.hypot(...plane(player.p, goal));
    }
    if (goalId !== target) { target = goalId; best = nearest; since = frame; }
    if (nearest < best - 0.2) { best = nearest; since = frame; }
    else if (frame - since > 90) {
      if (goalId >= 0) skip.set(goalId, frame + 180);
      const angle = rng() * Math.PI * 2;
      detourDir = [Math.cos(angle), Math.sin(angle)];
      detour = 30;
      since = frame;
      waypoint = undefined;
    }
    let [mx, my] = plane(player.p, goal);
    const length = Math.hypot(mx, my);
    if (length > 1e-6) { mx /= length; my /= length; }
    for (const e of snap.E) {
      if (!roles.hazards.has(e.type)) continue;
      const [hx, hy] = plane(e.p, player.p);
      const d = Math.hypot(hx, hy);
      if (d > 1e-6 && d < 2.5) { const k = (2.5 - d) / 2.5 * 2 / d; mx += hx * k; my += hy * k; }
    }
    const l = Math.hypot(mx, my);
    if (l > 1e-6) input.move = [mx / l, my / l];
    if (goal[1]! - player.p[1]! > 0.6 && frame % 20 === 0) input.press = [...(input.press ?? []), "jump"];
    return finish();
  };
}

/** 某种结局只由一个 when 触发时，开局即结束的诊断指向那个 when。 */
function instantEndPositions(ir: Ir): Map<string, Pos> {
  const out = new Map<string, Pos>();
  for (const result of ["win", "lose"] as const) {
    const whens = ir.whens.filter(w => endsWith(result)(w.body));
    if (whens.length === 1) out.set(result, whens[0]!.pos);
  }
  return out;
}

// ---------- 工具 ----------

class Findings {
  readonly list: Diagnostic[] = [];
  reproduction?: { route: BotRoute; diagnostic: Diagnostic; signature: string };
  private readonly keys = new Set<string>();
  private readonly perCode = new Map<string, number>();
  add(key: string, d: Diagnostic): void {
    const count = this.perCode.get(d.code) ?? 0;
    if (this.keys.has(key) || count >= MAX_PER_CODE) return;
    this.keys.add(key);
    this.perCode.set(d.code, count + 1);
    this.list.push(d);
  }
  has(prefix: string): boolean { return [...this.keys].some(k => k.startsWith(prefix)); }
  crash(error: unknown, map: DecodedMap | undefined, strategy: string, frame: number, seed: number, route?: BotRoute): boolean {
    const d = crashDiagnostic(error, map, strategy, frame, seed);
    if (frame === 0 && !d.file) return false;
    this.add(`crash:${d.file ?? ""}:${d.line ?? 0}:${d.col ?? 0}`, d);
    if (route && d.file && !this.reproduction && this.list.includes(d)) {
      this.reproduction = { route, diagnostic: d, signature: crashSignature(error, map) };
    }
    return true;
  }
}

/** 取调用栈里第一处生成代码 main.js 的位置，经 source map 指回 .rj；支持库内部的帧跳过。 */
function crashPosition(error: unknown, map: DecodedMap | undefined): Pos {
  const e = error as Error;
  for (const m of String(e?.stack ?? "").matchAll(/[\\/]src[\\/]main\.js:(\d+):(\d+)/g)) {
    const hit = map && lookup(map, Number(m[1]), Number(m[2]));
    if (hit) return { file: hit.source, line: hit.line, col: hit.col };
  }
  return {};
}

function crashMessage(error: unknown): string {
  const e = error as Error;
  return `${e?.name ?? "Error"}: ${e?.message ?? String(error)}`;
}

function crashSignature(error: unknown, map: DecodedMap | undefined): string {
  return JSON.stringify([crashPosition(error, map), crashMessage(error)]);
}

function crashDiagnostic(error: unknown, map: DecodedMap | undefined, strategy: string | undefined, frame: number, seed: number): Diagnostic {
  const origin = strategy ? `${strategy} 策略` : "重放";
  const when = `${origin}、种子 ${seed}、` + (frame === 0 ? "开局生成初始实例时" : `第 ${frame} 帧`);
  return diag("RJD5001", `${when}出错：${crashMessage(error)}`, crashPosition(error, map));
}

function nonFinite(value: unknown): boolean {
  if (typeof value === "number") return !Number.isFinite(value);
  return Array.isArray(value) && value.some(v => typeof v === "number" && !Number.isFinite(v));
}

function show(value: unknown): string {
  return Array.isArray(value) ? `(${value.map(v => typeof v === "number" ? String(round(v)) : String(v)).join(", ")})` : String(value);
}

function round(v: number): number { return Math.round(v * 1000) / 1000; }

function mix(a: number, b: number): number { return (Math.imul(a ^ 0x9e3779b9, 0x85ebca6b) + b * 0xc2b2ae35) >>> 0; }

function mulberry32(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
