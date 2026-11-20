// 确定性轨迹：同一串脚本化输入分别驱动各引擎的生成物，逐帧比较逻辑状态。
// Web 一侧直接在 Node 里执行生成的 src/main.js——页面与 three.js 用空壳替身，
// 执行的仍是同一份游戏逻辑与支持库；渲染、真实输入设备不在比较范围内。
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

export type TraceStep = {
  frames?: number;
  move?: [number, number];      // 逻辑摇杆（右, 前），等价于方向键/触屏摇杆
  down?: string[];              // 按住的输入名
  press?: string[];             // 本步第一帧按下的输入名
  tap?: boolean;
  pointer?: [number, number];
  restart?: boolean;
};
export type TraceScript = { seed?: number; hz?: number; steps: TraceStep[] };
export type Trace = { runtime: string; frames: unknown[] };

/** 没有专门脚本时使用：四个方向、斜向、跳跃/动作键、点按，再重开一次。 */
export const DEFAULT_SCRIPT: TraceScript = {
  seed: 1, hz: 60, steps: [
    { frames: 20 },
    { move: [1, 0], frames: 90 },
    { move: [0, 1], frames: 60, press: ["jump"] },
    { move: [-1, 0], frames: 120, press: ["action"] },
    { move: [0, -1], frames: 60, down: ["jump"] },
    { move: [0.6, 0.8], frames: 60, tap: true },
    { frames: 30, restart: true },
    { move: [1, 0], frames: 60, press: ["jump"] },
  ],
};

// 任何属性、调用、构造都返回自身的空壳：生成代码对页面与 three.js 的访问全部成为空操作。
const SHELL = `const handler = {
  get(_, key) { return key === Symbol.toPrimitive ? () => 0 : key === "then" ? undefined : shell; },
  set() { return true; }, apply() { return shell; }, construct() { return shell; },
};
const shell = new Proxy(function () {}, handler);
export { shell };
export const page = {
  document: shell, Audio: shell, Image: shell,
  addEventListener() {}, requestAnimationFrame() { return 0; },
  innerWidth: 1280, innerHeight: 720, devicePixelRatio: 1,
};
`;

/** 在当前 Node 进程里执行 Web 生成物并跑完脚本。 */
export async function webTrace(files: Iterable<[string, string | Uint8Array]>, script: TraceScript): Promise<Trace> {
  return withWebGame(files, page => {
    const run = page.__ruojingTrace as ((script: TraceScript) => Trace) | undefined;
    if (!run) throw Error("生成物没有提供 __ruojingTrace");
    // 经一次 JSON 往返，与其他引擎写文件再读回的数值形态一致
    return JSON.parse(JSON.stringify(run(script)));
  });
}

/** 生成物顶层（初始实例的 start 处理器）抛出的异常；与加载失败等环境问题区分开。 */
export class GameLoadError extends Error {
  readonly original: unknown;
  constructor(original: unknown) {
    super(String((original as Error)?.message ?? original));
    this.name = "GameLoadError";
    this.original = original;
  }
}

/**
 * 把 Web 生成物写进临时目录，用空壳页面在当前进程里执行 src/main.js，再把页面对象交给 use。
 * 每次调用都是全新的模块实例；use 结束（含抛错）后删除临时目录。
 */
export async function withWebGame<T>(files: Iterable<[string, string | Uint8Array]>,
  use: (page: Record<string, unknown>) => T | Promise<T>, seed?: number): Promise<T> {
  const root = mkdtempSync(join(tmpdir(), "rjc-trace-"));
  try {
    writeFileSync(join(root, "package.json"), '{"type":"module"}');
    writeFileSync(join(root, "shell.js"), SHELL);
    for (const [name, content] of files) {
      const path = join(root, name);
      mkdirSync(dirname(path), { recursive: true });
      if (name === "src/main.js" || name === "src/rj.js") {
        // 注入模块自己的页面，保留生成代码的行号，让同进程内的并行试玩也能独立执行。
        const bindings = "import { page as window } from '../shell.js';" +
          "const {document, Audio, Image, addEventListener, requestAnimationFrame, innerWidth, innerHeight, devicePixelRatio} = window;";
        const source = typeof content === "string" ? content : new TextDecoder().decode(content);
        writeFileSync(path, bindings + source.replace("import * as THREE from 'three';", "import { shell as THREE } from '../shell.js';"));
      } else writeFileSync(path, content);
    }
    const { page } = await import(pathToFileURL(join(root, "shell.js")).href);
    if (seed !== undefined) {
      // on start 也可能结算；在载入 main.js 之前就开始记录当时的状态。
      page.__ruojingBotEvents = { end(states: unknown) { this.openingEnd = states; }, openingEnd: undefined as unknown };
      const runtime = await import(pathToFileURL(join(root, "src", "rj.js")).href);
      runtime.setSeed(seed);
    }
    try {
      await import(pathToFileURL(join(root, "src", "main.js")).href);
    } catch (error) {
      throw new GameLoadError(error);
    }
    return await use(page);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

export type TraceComparison = {
  ok: boolean;
  frames: number;
  maxDelta: number;             // 所有数值字段中的最大绝对差；0 表示逐位相同
  mismatch?: { frame: number; path: string; a: unknown; b: unknown };
};

/**
 * 逐帧比较两条轨迹。字符串、布尔、结构（实体数量、编号、类型、键）必须完全相同；
 * 数值允许 tolerance 以内的相对差——不同引擎的 sin/atan2/exp 末位舍入可能不同。
 */
export function compareTraces(a: Trace, b: Trace, tolerance = 1e-9): TraceComparison {
  let maxDelta = 0;
  let mismatch: TraceComparison["mismatch"];
  const fail = (frame: number, path: string, x: unknown, y: unknown) => { mismatch ??= { frame, path, a: x, b: y }; };
  const walk = (frame: number, path: string, x: unknown, y: unknown): void => {
    if (mismatch) return;
    if (typeof x === "number" && typeof y === "number") {
      const delta = Math.abs(x - y);
      if (!(delta <= tolerance * Math.max(1, Math.abs(x), Math.abs(y)))) return fail(frame, path, x, y);
      maxDelta = Math.max(maxDelta, delta);
      return;
    }
    if (Array.isArray(x) && Array.isArray(y)) {
      if (x.length !== y.length) return fail(frame, path + ".length", x.length, y.length);
      x.forEach((item, i) => walk(frame, `${path}[${i}]`, item, y[i]));
      return;
    }
    if (x && y && typeof x === "object" && typeof y === "object" && !Array.isArray(x) && !Array.isArray(y)) {
      const kx = Object.keys(x).sort(), ky = Object.keys(y).sort();
      if (kx.join("\0") !== ky.join("\0")) return fail(frame, path + ".keys", kx, ky);
      for (const k of kx) walk(frame, `${path}.${k}`, (x as Record<string, unknown>)[k], (y as Record<string, unknown>)[k]);
      return;
    }
    if (x !== y) fail(frame, path, x, y);
  };
  if (a.frames.length !== b.frames.length) fail(-1, "frames.length", a.frames.length, b.frames.length);
  for (let i = 0; i < a.frames.length && !mismatch; i++) walk(i, "", a.frames[i], b.frames[i]);
  return { ok: !mismatch, frames: a.frames.length, maxDelta, ...(mismatch ? { mismatch } : {}) };
}
