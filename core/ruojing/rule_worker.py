"""Standalone QuickJS worker. The guest receives JSON and has no host callbacks."""
import hashlib
import json
import math
import sys

import quickjs


_BOOT = """
Object.defineProperty(Math, 'random', {value() { throw Error('Use the supplied seed'); }, configurable:false, writable:false});
Object.defineProperty(globalThis, 'Date', {value:undefined, configurable:false, writable:false});
(() => {
  const stringify = JSON.stringify, finite = Number.isFinite;
  function snapshot(state) {
    if (!state || typeof state !== 'object' || typeof state.then === 'function')
      throw Error('Rules must return a synchronous JSON object');
    const text = stringify(state, (key, v) => {
      if (v === undefined || typeof v === 'function' || typeof v === 'symbol' ||
          (typeof v === 'number' && !finite(v))) throw Error('Non-JSON rule state');
      return v;
    });
    if (typeof text !== 'string' || text.length > 262144) throw Error('Invalid or oversized rule state');
    return text;
  }
  return snapshot;
})()
"""


_REPLAY = """
(create, step, snapshot) => {
  const parse = JSON.parse;
  let state;
  return (seed, data) => {
    state = seed === null ? step(state, parse(data)) : create(seed, parse(data));
    return snapshot(state);
  };
}
"""


_ENV_REPLAY = """
(createEnvironment, snapshot, dt) => {
  const parse = JSON.parse;
  let env;
  return (seed, data) => {
    let view;
    if (seed !== null) {
      env ??= createEnvironment(parse(data));
      if (env?.version !== 1 || [env.reset, env.step, env.observe].some(fn => typeof fn !== 'function'))
        throw Error('createEnvironment must return RJ-Env v1');
      view = env.reset(seed);
    } else {
      view = env.step({action: parse(data)}, dt);
    }
    if (view?.ready !== true || !Number.isFinite(view.time) || view.time < 0
        || !['playing', 'over'].includes(view.phase) || !['', 'win', 'lose'].includes(view.result)
        || (view.phase === 'over') !== (view.result !== '') || typeof view.message !== 'string'
        || (view.score !== null && !Number.isFinite(view.score))
        || !view.states || typeof view.states !== 'object' || Array.isArray(view.states)
        || !Array.isArray(view.entities) || !Array.isArray(view.players) || !Array.isArray(view.events))
      throw Error('Invalid RJ-Env observation');
    return snapshot(view);
  };
}
"""


_EPISODE = """
(create, step, snapshot, bots) => {
  const {chooseAction, outcome} = bots;
  if (typeof chooseAction !== 'function' || typeof outcome !== 'function')
    throw Error('playtests/bots.js must provide chooseAction and outcome functions');
  const {parse, stringify} = JSON;
  const multiply = Math.imul;
  return (seed, config, profile, maxSteps) => {
    let rng = seed ^ 0x9e3779b9;
    function random() {
      rng = (multiply(rng, 1664525) + 1013904223) >>> 0;
      return rng / 4294967296;
    }
    let state = create(seed, parse(config));
    for (let steps = 0; ; steps++) {
      const raw = snapshot(state);
      const view = parse(raw);
      const status = outcome(view, profile);
      if (status === 'win' || status === 'lose')
        return stringify({outcome: status, steps, state: raw});
      if (status !== null) throw Error("outcome must return 'win', 'lose' or null");
      if (steps === maxSteps) return stringify({outcome: 'unfinished', steps, state: raw});
      const action = chooseAction(view, profile, random);
      state = step(state, typeof action === 'string' ? action : parse(snapshot(action)));
    }
  };
}
"""


# Experience episodes record when the reward state first rises and when bots.death first reports a
# setback. Time is counted in logical actions; Python converts it with bots.secondsPerAction.
_EXPERIENCE = """
(create, step, snapshot, bots) => {
  const {chooseAction, outcome, death} = bots;
  if (typeof chooseAction !== 'function' || typeof outcome !== 'function')
    throw Error('playtests/bots.js must provide chooseAction and outcome functions');
  const {parse, stringify} = JSON;
  const multiply = Math.imul;
  return (seed, config, profile, maxSteps, rewardKey) => {
    let rng = seed ^ 0x9e3779b9;
    function random() {
      rng = (multiply(rng, 1664525) + 1013904223) >>> 0;
      return rng / 4294967296;
    }
    const read = view => {
      const value = view !== null && typeof view === 'object' && Object.hasOwn(view, rewardKey) ? view[rewardKey] : null;
      return typeof value === 'number' ? value : null;
    };
    let state = create(seed, parse(config));
    let raw = snapshot(state);
    let current = parse(raw);
    let reward = read(current);
    const rewardSeen = reward !== null;
    let firstReward = null, firstDeath = null;
    for (let steps = 0; ; steps++) {
      const status = outcome(current, profile);
      if (status !== 'win' && status !== 'lose' && status !== null) throw Error("outcome must return 'win', 'lose' or null");
      if (status !== null || steps === maxSteps)
        return stringify({outcome: status ?? 'unfinished', steps, firstReward, firstDeath, rewardSeen});
      const action = chooseAction(parse(raw), profile, random);
      state = step(state, typeof action === 'string' ? action : parse(snapshot(action)));
      raw = snapshot(state);
      const next = parse(raw);
      const value = read(next);
      if (firstReward === null && value !== null && reward !== null && value > reward) firstReward = steps + 1;
      if (value !== null) reward = value;
      if (firstDeath === null && typeof death === 'function' && death(parse(raw), current, profile) === true)
        firstDeath = steps + 1;
      current = next;
    }
  };
}
"""


_DESCRIBE = """
bots => {
  const profiles = bots.profiles, spa = bots.secondsPerAction ?? 1;
  return JSON.stringify({profiles: Array.isArray(profiles) ? profiles : null, secondsPerAction: spa,
                         death: typeof bots.death === 'function'});
}
"""


def describe_bots(bots):
    ctx = quickjs.Context()
    ctx.set_memory_limit(16 * 1024 * 1024)
    ctx.set_time_limit(0.5)
    info = json.loads(ctx.eval(_DESCRIBE)(ctx.eval(bots)))
    profiles, spa = info["profiles"], info["secondsPerAction"]
    if (not isinstance(profiles, list) or not 1 <= len(profiles) <= 8 or len(set(profiles)) != len(profiles)
            or not all(isinstance(p, str) and 0 < len(p) <= 40 for p in profiles)):
        raise ValueError("playtests/bots.js 需要导出 profiles：1–8 个不重复的策略名称")
    if type(spa) not in (int, float) or not 0 < spa <= 60:
        raise ValueError("bots.secondsPerAction 须是 (0, 60] 秒内的数字")
    return dict(profiles=profiles, seconds_per_action=float(spa), death=info["death"])


def experience(payload):
    info = describe_bots(payload["bots"])
    if payload["profile"] not in info["profiles"]:
        raise ValueError(f"bots.js 的 profiles 中没有策略 {payload['profile']}")
    if payload["loss_event"] == "death" and not info["death"]:
        raise ValueError("失败事件选了首次受挫，但 playtests/bots.js 没有提供 death(state, before) 函数")
    spa = info["seconds_per_action"]
    max_steps = math.floor(payload["seconds"] / spa + 1e-9)
    if max_steps < 1 or max_steps * payload["seeds"] * len(payload["candidates"]) > 2_000_000:
        raise ValueError("体验曲线时长短于一次操作，或超出 200 万步的试玩预算")
    cases = []
    for changes in payload["candidates"]:
        case = dict(changes=changes)
        try:
            run = load_rules(payload["source"], payload["bots"], _EXPERIENCE)
            config = {**payload["config"], **changes} if changes else payload["config"]
            encoded = json.dumps(config, allow_nan=False)
            episodes = []
            for index in range(payload["seeds"]):
                seed = (payload["first_seed"] + index) & 0xffffffff
                try:
                    result = json.loads(run(seed, encoded, payload["profile"], max_steps, payload["reward_state"]))
                except quickjs.JSException as error:
                    raise ValueError(f"种子 {seed}：{error}") from error
                if not result["rewardSeen"]:
                    raise ValueError(f"规则初始状态没有数值字段 {payload['reward_state']}")
                unfinished = result["outcome"] == "unfinished"
                episodes.append(dict(
                    seed=seed, outcome=result["outcome"],
                    elapsed=payload["seconds"] if unfinished else result["steps"] * spa,
                    firstReward=None if result["firstReward"] is None else result["firstReward"] * spa,
                    firstDeath=None if result["firstDeath"] is None else result["firstDeath"] * spa))
            case["episodes"] = episodes
        except (ValueError, TypeError, quickjs.JSException) as error:
            case["error"] = str(error)[:500]
        cases.append(case)
    return dict(cases=cases, seconds_per_action=spa)


def load_rule_module(source):
    ctx = quickjs.Context()
    ctx.set_memory_limit(32 * 1024 * 1024)
    ctx.set_max_stack_size(512 * 1024)
    ctx.set_time_limit(0.5)
    snapshot = ctx.eval(_BOOT)
    # The binding registers its in-memory ES module as <input>.
    ctx.module(source)
    ctx.module("import * as rules from '<input>'; globalThis.__bindRules = rules;")
    return ctx, snapshot


def load_rules(source, bots=None, episode=_EPISODE):
    ctx, snapshot = load_rule_module(source)
    if not ctx.eval("typeof __bindRules.createState === 'function' && typeof __bindRules.step === 'function'"):
        raise ValueError("src/rules.js must define synchronous createState and step functions")
    create, step = ctx.eval("__bindRules.createState"), ctx.eval("__bindRules.step")
    if bots is None:
        return ctx.eval(_REPLAY)(create, step, snapshot)
    return ctx.eval(episode)(create, step, snapshot, ctx.eval(bots))


# One call runs a whole rehearsal plan. Each step is a list of [ticks, action, reset, first] segments:
# reset recreates the state, first (when not null) overrides the action for the segment's first tick (a mouse click).
# Only the requested paths leave the guest, so a sweep does not ship full snapshots per step.
_REHEARSE = """
(create, step) => {
  const {parse, stringify} = JSON, hasOwn = Object.hasOwn;
  function read(state, path) {
    let value = state;
    for (const key of path.split('.')) {
      if (Array.isArray(value) && key === 'length') value = value.length;
      else if (Array.isArray(value) && /^[0-9]+$/.test(key) && Number(key) < value.length) value = value[Number(key)];
      else if (value !== null && typeof value === 'object' && !Array.isArray(value) && hasOwn(value, key)) value = value[key];
      else return {missing: true};
    }
    if (value === null || ['string', 'boolean'].includes(typeof value)) return {value: typeof value === 'string' ? value.slice(0, 200) : value};
    if (typeof value === 'number') return Number.isFinite(value) ? {value} : {missing: true};
    return {value: '[object]'};
  }
  return (seed, config, plan, paths) => {
    const steps = parse(plan), fields = parse(paths), out = [];
    let state = null, ticks = 0;
    for (const segments of steps) {
      const events = [];
      for (const [count, action, reset, first] of segments) {
        if (reset) { state = create(seed, parse(config)); ticks = 0; }
        if (state === null) continue;
        const held = parse(action), click = first === null ? null : parse(first);
        for (let i = 0; i < count; i++) {
          state = step(state, i === 0 && click !== null ? {...click} : {...held});
          if (!state || typeof state !== 'object' || typeof state.then === 'function')
            throw Error('step must return a synchronous state object');
          ticks++;
          if (Array.isArray(state.events)) for (const event of state.events) {
            const name = typeof event === 'string' ? event : (typeof event?.type === 'string' ? event.type : null);
            if (name !== null && events.length < 16 && !events.includes(name)) events.push(name.slice(0, 40));
          }
        }
      }
      out.push(state === null ? null : {ticks, events, values: Object.fromEntries(fields.map(path => [path, read(state, path)]))});
    }
    return stringify(out);
  };
}
"""


def load_rehearsal(source):
    ctx, _ = load_rule_module(source)
    if not ctx.eval("typeof __bindRules.createState === 'function' && typeof __bindRules.step === 'function'"):
        raise ValueError("src/rules.js must define synchronous createState and step functions")
    dt = ctx.eval("typeof __bindRules.DT === 'number' && Number.isFinite(__bindRules.DT) ? __bindRules.DT : null")
    return ctx.eval(_REHEARSE)(ctx.eval("__bindRules.createState"), ctx.eval("__bindRules.step")), dt


def rehearse(payload):
    """Convert millisecond input windows to logical ticks on one continuous clock, then replay every variant."""
    run, exported = load_rehearsal(payload["source"])
    dt = payload.get("tick_seconds") or exported
    if not isinstance(dt, (int, float)) or not 0 < dt <= 1:
        raise ValueError("src/rules.js 需要导出 DT（每个逻辑 tick 的秒数），或在参数中给出 tick_seconds")
    config = json.dumps(payload.get("config"), allow_nan=False)
    paths = json.dumps(payload["paths"])
    total = 0
    plans = []
    for variant in payload["variants"]:
        clock = 0.0
        steps = []
        for segments in variant:
            converted = []
            for ms, action, reset, first in segments:
                # reset carries the tick phase (fraction of the first tick already elapsed) of a new round.
                if reset is not None:
                    clock = reset * dt
                start = math.floor(clock / dt + 1e-9)
                clock += ms / 1000
                count = math.floor(clock / dt + 1e-9) - start
                converted.append([count, json.dumps(action), reset is not None,
                                  None if first is None else json.dumps(first)])
                total += count
            steps.append(converted)
        plans.append(json.dumps(steps))
    if total > 3_000_000:
        raise ValueError("排练总步数超过 300 万个逻辑 tick，请减少 samples 或 sweep 取值")
    results = []
    for plan in plans:
        try:
            results.append(json.loads(run(payload["seed"], config, plan, paths)))
        except quickjs.JSException as error:
            raise ValueError(f"规则执行出错：{error}") from error
    return dict(tick_seconds=dt, variants=results)


def load_environment(source, dt):
    ctx, snapshot = load_rule_module(source)
    if not ctx.eval("typeof __bindRules.createEnvironment === 'function'"):
        raise ValueError("RJ-Env v1 requires a createEnvironment export in src/rules.js")
    return ctx.eval(_ENV_REPLAY)(ctx.eval("__bindRules.createEnvironment"), snapshot, dt)


def replay(advance, seed, config, route):
    trace = hashlib.sha256()
    total = 0

    def record(raw):
        nonlocal total
        data = raw.encode("utf-8")
        total += len(data)
        if len(data) > 262144 or total > 64 * 1024 * 1024:
            raise ValueError("Rule trace exceeds the size limit")
        trace.update(data)
        trace.update(b"\n")

    raw = advance(seed, config)
    record(raw)
    counts = route.get("repetitions") or [1] * len(route["actions"])
    for action, repeat in zip(route["actions"], counts, strict=True):
        encoded = json.dumps(action, allow_nan=False)
        for _ in range(repeat):
            raw = advance(None, encoded)
            record(raw)
    return trace.hexdigest(), json.loads(raw), sum(counts) + 1


def expectations(state, expected):
    checks = []
    for path, value in expected.items():
        actual = state
        check = {"path": path, "expected": value, "passed": False}
        for key in path.split("."):
            if isinstance(actual, list) and key == "length":
                actual = len(actual)
            elif isinstance(actual, list) and key.isascii() and key.isdecimal() and int(key) < len(actual):
                actual = actual[int(key)]
            elif isinstance(actual, dict) and key in actual:
                actual = actual[key]
            else:
                check["missing"] = True
                break
        else:
            check["passed"] = isinstance(actual, bool) == isinstance(value, bool) and actual == value
            check["actual"] = (actual[:400] if isinstance(actual, str) else
                               "[object]" if isinstance(actual, (dict, list)) else actual)
        checks.append(check)
    return checks


def simulate(payload):
    suite = payload["suite"]
    if suite.get("environment") == "rj-env":
        run = load_environment(payload["source"], suite["step_seconds"])
    else:
        run = load_rules(payload["source"])
    config = json.dumps(payload.get("config"), allow_nan=False)
    results = []
    for route in suite["routes"]:
        row = {"name": route["name"], "passed": False}
        try:
            first, state, count = replay(run, suite["seed"], config, route)
            second, _, _ = replay(run, suite["seed"], config, route)
            checks = expectations(state, route["expect"])
            row.update(trace_sha256=first, repeat_sha256=second, states=count, repeatable=first == second,
                       checks=checks, passed=first == second and all(c["passed"] for c in checks))
        except (ValueError, TypeError, UnicodeError, quickjs.JSException) as error:
            row["error"] = str(error)[:400]
        results.append(row)
    return results


def batch(payload):
    cases = []
    for changes in payload["candidates"]:
        run = load_rules(payload["source"], payload["bots"])
        config = payload["config"]
        if changes:
            config = {**config, **changes}
        encoded = json.dumps(config, allow_nan=False)
        digest = hashlib.sha256()
        profiles = {}
        for profile in payload["profiles"]:
            counts = dict(win=0, lose=0, unfinished=0)
            steps = 0
            for index in range(payload["seeds"]):
                seed = (payload["seed"] + index) & 0xffffffff
                try:
                    result = json.loads(run(seed, encoded, profile, payload["max_steps"]))
                    state = result["state"].encode("utf-8")
                    if len(state) > 262144:
                        raise ValueError("Rule state exceeds 256 KiB")
                except (ValueError, TypeError, quickjs.JSException) as error:
                    raise ValueError(f"{profile}, seed {seed}, changes {changes}: {error}") from error
                status = result["outcome"]
                counts[status] += 1
                steps += result["steps"]
                state_hash = hashlib.sha256(state).hexdigest()
                digest.update(json.dumps([profile, seed, status, result["steps"], state_hash]).encode() + b"\n")
            runs = payload["seeds"]
            profiles[profile] = dict(runs=runs, **counts, win_rate=counts["win"] / runs, mean_steps=steps / runs)
        cases.append(dict(changes=changes, profiles=profiles, result_sha256=digest.hexdigest()))
    return cases


def score(payload):
    """Replay one player's input log from the issued seed; the host decides whether the result counts."""
    run = load_rules(payload["source"])
    config = json.dumps(payload.get("config"), allow_nan=False)
    trace, state, steps = replay(run, payload["seed"], config, {"actions": payload["actions"]})
    return dict(trace_sha256=trace, steps=steps, has_score="score" in state, score=state.get("score"),
                has_seed="seed" in state, seed=state.get("seed"))


if __name__ == "__main__":
    try:
        payload = json.load(sys.stdin.buffer)
        mode = sys.argv[1:]
        result = ({"cases": batch(payload)} if mode == ["--batch"] else experience(payload) if mode == ["--experience"]
                  else describe_bots(payload["bots"]) if mode == ["--describe"]
                  else rehearse(payload) if mode == ["--rehearse"]
                  else {"replay": score(payload)} if mode == ["--score"] else {"routes": simulate(payload)})
        print(json.dumps(result, allow_nan=False))
    except (ValueError, TypeError, RuntimeError, quickjs.JSException) as error:
        print(json.dumps({"error": str(error)[:500]}))
