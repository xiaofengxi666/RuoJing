"""Standalone QuickJS worker. The guest receives JSON and has no host callbacks."""
import hashlib
import json
import math
import re
import sys

import quickjs


def _js_seed(seed: int) -> float:
    # On LP64 the QuickJS binding can narrow a Python int through signed int32.
    # The double conversion is exact for all uint32 seeds on every platform.
    return float(seed)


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
  return (seed, config, profile, maxSteps, fixed, allowed, trace) => {
    const pattern = fixed ? parse(fixed) : null;
    const actions = allowed ? parse(allowed) : null;
    const history = trace ? [] : undefined;
    let rng = seed ^ 0x9e3779b9;
    if (fixed !== undefined) {
      rng = multiply(rng ^ (rng >>> 16), 0x21f0aaad);
      rng = multiply(rng ^ (rng >>> 15), 0x735a2d97);
      rng ^= rng >>> 15;
    }
    function random() {
      rng = (multiply(rng, 1664525) + 1013904223) >>> 0;
      return rng / 4294967296;
    }
    let state = create(seed, parse(config));
    for (let steps = 0; ; steps++) {
      const raw = snapshot(state);
      if (history) history.push(raw);
      const view = parse(raw);
      const status = fixed === undefined ? outcome(view, profile) : outcome(view);
      if (status === 'win' || status === 'lose')
        return stringify({outcome: status, steps, state: raw, history});
      if (status !== null) throw Error("outcome must return 'win', 'lose' or null");
      if (steps === maxSteps) return stringify({outcome: 'unfinished', steps, state: raw});
      const action = pattern ? pattern[steps % pattern.length] : chooseAction(view, profile, random);
      if (actions && !actions.includes(action)) throw Error('Action not in difficulty.actions');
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
                    result = json.loads(run(_js_seed(seed), encoded, payload["profile"], max_steps, payload["reward_state"]))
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


_LAB_REPLAY = """
(rules, snapshot) => (data) => {
  const {game, seed, config, commands} = JSON.parse(data);
  const courier = game === 'courier';
  let s = courier ? rules.newRound(config) : rules.createState(seed, config);
  let unit = -1, cell = null, speed = 1, pending = [];
  function read() {
    if (courier) return rules.inspectRound(s);
    const {phase, stage, kills, escaped, life, dp, stars, tick, spawned} = s;
    return {phase, stage, kills, escapes:escaped, life, dp, stars, tick, spawned,
            selected:unit, aim:!!cell, speed, count:s.crew.length};
  }
  const path = [read()];
  for (const [op, ticks] of commands) {
    if (courier) {
      if (op === 'start' || op === 'restart') {
        if (op === 'start' ? s.phase !== 'ready' : !['won','lost'].includes(s.phase)) return null;
        s = rules.startRound(config);
        pending = [];
      } else if (op !== 'wait') {
        if (s.phase !== 'playing' || pending.length >= 3) return null;
        pending.push(op);
      }
      const held = ['up','down','left','right'].includes(op) ? op : undefined;
      for (let n = 0; n < ticks && s.phase === 'playing'; n++) {
        const input = pending.length ? pending.shift() : (!s.ride && !s.queued ? held : undefined);
        s = rules.stepRound(s, input);
      }
    } else {
      if (op === 'start' && unit < 0 && s.phase === 'prep') s = rules.step(s, 'start');
      else if (op === 'speed') speed = speed % 3 + 1;
      else if (op.type === 'unit' && unit < 0 && !s.crew.some(u=>u.id===op.id)
               && !s.cool[op.id] && s.crew.length < rules.STAGES[s.stage].cap
               && rules.CREW[op.id].cost <= s.dp) unit = op.id;
      else if (op.type === 'cell' && unit >= 0 && rules.canDeploy(s, unit, op.x, op.y)) cell = op;
      else if (op.type === 'dir' && cell) {
        const next = rules.step(s, {type:'deploy', id:unit, x:cell.x, y:cell.y, dir:op.dir});
        if (next === s) return null;
        s = next; cell = null; unit = -1;
      } else if (op !== 'wait') return null;
      for (let n = 0; n < ticks * speed && s.phase === 'run' && unit < 0; n++) s = rules.step(s, 'tick');
    }
    path.push(read());
  }
  return snapshot(path);
}
"""


def lab_replay(payload):
    """No checks or evidence. Run the bounded, template-specific input mapping in isolation."""
    ctx, snapshot = load_rule_module(payload["source"])
    run = ctx.eval(_LAB_REPLAY)(ctx.eval("__bindRules"), snapshot)
    paths = []
    if len(payload["routes"]) > 19 or payload["game"] not in {"courier", "harbor"}:
        raise ValueError("invalid prediction batch")
    for commands in payload["routes"]:
        if commands is None:
            paths.append(None)
            continue
        if (not 1 <= len(commands) <= 40 or any(type(n) is not int or n < 0 for _, n in commands)
                or sum(n for _, n in commands) > 700):
            raise ValueError("invalid prediction route")
        path = run(json.dumps(dict(game=payload["game"], seed=payload["seed"], config=payload["config"],
                                   commands=commands), allow_nan=False))
        paths.append(json.loads(path) if path else None)
    return {"paths": paths}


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
            results.append(json.loads(run(_js_seed(payload["seed"]), config, plan, paths)))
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

    raw = advance(_js_seed(seed), config)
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
    # Local diagnostics can inspect unasserted outcomes without making up
    # expected values or changing the caller's pass/fail checks.
    observe = payload.get("observe", [])
    if (not isinstance(observe, list) or len(observe) > 24
            or any(not isinstance(path, str) or len(path) > 120
                   or not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", path) for path in observe)):
        raise ValueError("Invalid observation paths")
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
            if observe and first == second:
                readings = expectations(state, dict.fromkeys(observe))
                row["observed"] = {r["path"]: r["actual"] for r in readings if "actual" in r}
        except (ValueError, TypeError, UnicodeError, quickjs.JSException) as error:
            row["error"] = str(error)[:400]
        results.append(row)
    return results


def batch(payload):
    cases = []
    study = "patterns" in payload
    paired = study or payload.get("paired", False)
    allowed = json.dumps(payload["allowed_actions"]) if payload.get("allowed_actions") else None
    requested = {(item["seed"], tuple(item["route"])): index for index, item in enumerate(payload.get("trace_routes", []))}
    policies = {name: None for name in payload["profiles"]}
    policies.update({f"fixed:{index}": pattern for index, pattern in enumerate(payload.get("patterns", []))})
    for changes in payload["candidates"]:
        run = None
        config = payload["config"]
        if changes:
            config = {**config, **changes}
        encoded = json.dumps(config, allow_nan=False)
        digest = hashlib.sha256()
        profiles = {}
        traces = {}
        failure = None
        for profile, pattern in policies.items():
            if run is None or paired:
                run = load_rules(payload["source"], payload["bots"])
            options = (json.dumps(pattern) if pattern else None, allowed) if paired else ()
            scores = []
            counts = dict(win=0, lose=0, unfinished=0)
            steps = 0
            for index in range(payload["seeds"]):
                seed = (payload["seed"] + index) & 0xffffffff
                try:
                    trace = requested.get((seed, tuple(pattern))) if requested and pattern else None
                    args = (*options, True) if trace is not None else options
                    result = json.loads(run(_js_seed(seed), encoded, profile, payload["max_steps"], *args))
                    state = result["state"].encode("utf-8")
                    if len(state) > 262144:
                        raise ValueError("Rule state exceeds 256 KiB")
                    if study:
                        if not result["steps"]:
                            raise ValueError("难度对照不能在首次操作前结算")
                        won = result["outcome"] == "win"
                        score = 0
                        if won and (key := payload.get("score_key")):
                            final = json.loads(state)
                            score = final.get(key) if isinstance(final, dict) else None
                            if type(score) not in (int, float) or not math.isfinite(score):
                                raise ValueError(f"通关状态缺少数值收益 {key}")
                        scores.append(score if won else None)
                        if trace is not None and result.get("history"):
                            hashes = [hashlib.sha256(json.dumps(json.loads(raw), sort_keys=True, allow_nan=False).encode()).hexdigest()
                                      for raw in result["history"]]
                            traces[trace] = dict(seed=seed, route=pattern[:result["steps"]], outcome=result["outcome"],
                                                 score=scores[-1] if payload.get("score_key") else None, states=hashes)
                except (ValueError, TypeError, quickjs.JSException) as error:
                    if allowed and changes:
                        failure = dict(changes=changes, error=f"{profile}, seed {seed}: {error}"[:300],
                                       attempted=len(profiles) * payload["seeds"] + index + 1)
                        break
                    raise ValueError(f"{profile}, seed {seed}, changes {changes}: {error}") from error
                status = result["outcome"]
                counts[status] += 1
                steps += result["steps"]
                state_hash = hashlib.sha256(state).hexdigest()
                digest.update(json.dumps([profile, seed, status, result["steps"], state_hash]).encode() + b"\n")
            if failure:
                break
            runs = payload["seeds"]
            profiles[profile] = dict(runs=runs, **counts, win_rate=counts["win"] / runs, mean_steps=steps / runs)
            if study:
                profiles[profile]["scores"] = scores
        cases.append(failure or dict(changes=changes, profiles=profiles, result_sha256=digest.hexdigest()))
        if traces and not failure:
            cases[-1]["traces"] = [traces[index] for index in sorted(traces)]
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
                  else lab_replay(payload) if mode == ["--lab"]
                  else rehearse(payload) if mode == ["--rehearse"]
                  else {"replay": score(payload)} if mode == ["--score"] else {"routes": simulate(payload)})
        print(json.dumps(result, allow_nan=False))
    except (ValueError, TypeError, RuntimeError, quickjs.JSException) as error:
        print(json.dumps({"error": str(error)[:500]}))
