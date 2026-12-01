"""Standalone QuickJS worker. The guest receives JSON and has no host callbacks."""
import hashlib
import json
import sys

import quickjs


_BOOT = """
Object.defineProperty(Math, 'random', {value() { throw Error('Use the supplied seed'); }, configurable:false, writable:false});
Object.defineProperty(globalThis, 'Date', {value:undefined, configurable:false, writable:false});
(() => {
  const stringify = JSON.stringify, parse = JSON.parse, finite = Number.isFinite;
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
  return function(create, step) {
    let state;
    return (seed, data) => {
      state = seed === null ? step(state, parse(data)) : create(seed, parse(data));
      return snapshot(state);
    };
  };
})()
"""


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
    ctx = quickjs.Context()
    ctx.set_memory_limit(32 * 1024 * 1024)
    ctx.set_max_stack_size(512 * 1024)
    ctx.set_time_limit(0.5)
    bind = ctx.eval(_BOOT)
    # The binding registers its in-memory ES module as <input>.
    ctx.module(payload["source"])
    ctx.module("import {createState, step} from '<input>'; globalThis.__bindRules = [createState, step];")
    if not ctx.eval("Array.isArray(globalThis.__bindRules) && __bindRules.every(fn => typeof fn === 'function')"):
        raise ValueError("src/rules.js must define synchronous createState and step functions")
    run = bind(ctx.eval("__bindRules[0]"), ctx.eval("__bindRules[1]"))
    suite = payload["suite"]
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


if __name__ == "__main__":
    try:
        print(json.dumps({"routes": simulate(json.load(sys.stdin.buffer))}, allow_nan=False))
    except (ValueError, TypeError, RuntimeError, quickjs.JSException) as error:
        print(json.dumps({"error": str(error)[:500]}))
