import { GameLoadError, withWebGame } from "./trace.ts";

export type BotInput = {
  move?: [number, number];
  down?: string[];
  press?: string[];
  tap?: boolean;
  pointer?: [number, number];
  click?: number;
};
type InputFrame = { frame: number; input: BotInput };
export type BotRoute = { seed: number; hz: number; frames: number; inputs: InputFrame[] };
type Files = [string, string | Uint8Array][];
const MAX_FRAMES = 36_000;

export function parseBotRoute(value: unknown): BotRoute {
  if (!object(value) || !integer(value.seed, 0, 0xffffffff) || !integer(value.hz, 1, 1000)
      || !integer(value.frames, 0, MAX_FRAMES) || !Array.isArray(value.inputs) || value.inputs.length > value.frames) {
    throw Error("无效的无头试玩路线");
  }
  let previousFrame = 0;
  for (const step of value.inputs) {
    if (!object(step) || !integer(step.frame, previousFrame + 1, value.frames) || !validInput(step.input)) {
      throw Error("路线输入须按帧递增，并使用 RJ-Env v1 逻辑输入");
    }
    previousFrame = step.frame;
  }
  return value as BotRoute;
}

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function integer(value: unknown, min: number, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
}

const inputFields: Record<string, (value: unknown) => boolean> = {
  move: pair,
  pointer: pair,
  press: keys,
  down: keys,
  tap: value => typeof value === "boolean",
  click: value => integer(value, 0, Number.MAX_SAFE_INTEGER),
};

function pair(value: unknown): boolean {
  return Array.isArray(value) && value.length === 2 && value.every(Number.isFinite);
}

function keys(value: unknown): boolean {
  return Array.isArray(value) && value.length <= 32 && value.every(key => typeof key === "string" && key.length <= 64);
}

function validInput(value: unknown): boolean {
  return object(value) && Object.entries(value).every(([key, field]) =>
    Object.hasOwn(inputFields, key) && inputFields[key]!(field));
}

export async function replayBotRoute(files: Files, route: BotRoute, deadline: number) {
  try {
    return await withWebGame(files, page => {
      const env = page.__rj as { version: number; step(input: BotInput, dt: number): unknown } | undefined;
      if (env?.version !== 1) throw Error("生成物缺少 RJ-Env v1 试玩接口");
      const dt = 1 / route.hz;
      let next = 0;
      for (let frame = 1; frame <= route.frames; frame++) {
        if (performance.now() >= deadline) return undefined;
        const input = route.inputs[next]?.frame === frame ? route.inputs[next++]!.input : {};
        try {
          env.step(input, dt);
        } catch (error) {
          return { frame, error };
        }
      }
      return null;
    }, route.seed);
  } catch (error) {
    if (error instanceof GameLoadError && !(error.original instanceof SyntaxError)) {
      return { frame: 0, error: error.original };
    }
    throw error;
  }
}

/** Remove active frames, then redundant input fields, keeping frame timing and the original exception. */
export async function reduceBotRoute(files: Files, route: BotRoute, matches: (error: unknown) => boolean) {
  const deadline = performance.now() + 1500;
  let attempts = 0;
  const canReplay = () => attempts < 48 && performance.now() < deadline;
  const reproduce = async (inputs: InputFrame[]) => {
    attempts++;
    const failure = await replayBotRoute(files, { ...route, inputs }, deadline);
    if (!failure || !matches(failure.error)) return undefined;
    return { ...route, frames: failure.frame, inputs: inputs.filter(step => step.frame <= failure.frame) };
  };
  let best = await reproduce(route.inputs);
  if (!best || !best.inputs.length) return best;
  const idle = await reproduce([]);
  if (idle) return idle;
  let partitions = 2;
  while (best.inputs.length > 1 && canReplay()) {
    const chunkSize = Math.ceil(best.inputs.length / partitions);
    let reduced = false;
    for (let i = 0; i < best.inputs.length && canReplay(); i += chunkSize) {
      const candidate = await reproduce([...best.inputs.slice(0, i), ...best.inputs.slice(i + chunkSize)]);
      if (candidate) {
        best = candidate;
        partitions = Math.max(2, partitions - 1);
        reduced = true;
        break;
      }
    }
    if (reduced) continue;
    if (chunkSize === 1) break;
    partitions = Math.min(best.inputs.length, partitions * 2);
  }
  // A bot can move, tap and press a key in one frame. Keep only fields needed to replay this crash.
  let index = 0;
  while (index < best.inputs.length && canReplay()) {
    const original = best.inputs[index]!;
    for (const field of Object.keys(original.input) as (keyof BotInput)[]) {
      if (!canReplay()) return best;
      const step = best.inputs[index];
      if (step?.frame !== original.frame) break;
      const input = { ...step.input };
      delete input[field];
      const inputs = best.inputs.slice();
      if (Object.keys(input).length) inputs[index] = { frame: step.frame, input };
      else inputs.splice(index, 1);
      const candidate = await reproduce(inputs);
      if (candidate) best = candidate;
    }
    if (best.inputs[index]?.frame === original.frame) index++;
  }
  return best;
}
