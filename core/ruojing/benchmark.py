"""Fixed Web tasks with independent browser assertions and honest, versioned metrics.

Run via scripts/benchmark_web.py. Oracle code and fixtures live outside agent projects.
"""
import asyncio
import hashlib
import json
import platform
import shutil
import time
from pathlib import Path

from .cassette import CassetteModel
from .library import KnowledgeInput, SkillInput
from .llm import LLMError, OpenAICompatible, cache_creation_tokens, cached_tokens
from .pricing import price_snapshot
from .playtesting import PlayScenario, run_scenario
from .runtime.team import Team
from .services import Services
from .storage import _atomic_write

SUITE_PATH = Path(__file__).resolve().parents[1] / "benchmarks/web-v1.json"
FIXTURE = SUITE_PATH.parent / "fixtures/grid"
KNOWLEDGE_MODES = ("off", "on")


def save(path, data):
    _atomic_write(Path(path), json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def suite():
    data = json.loads(SUITE_PATH.read_text("utf-8"))
    digest = hashlib.sha256(SUITE_PATH.read_bytes())
    for path in sorted(FIXTURE.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(FIXTURE).as_posix().encode())
            digest.update(path.read_bytes())
    digest.update(Path(__file__).read_bytes())
    data["sha256"] = digest.hexdigest()
    return data


def seed_game(root, variant):
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
    if variant == "broken-restart":
        path = root / "src/main.js"
        source = path.read_text("utf-8")
        source = source.replace("x = 0; y = 0; moves = 0; render();", "x = 0; y = 0; render();")
        path.write_text(source, encoding="utf-8")
    elif variant == "pause-oracle":
        # Positive fixture for the pause oracle, never used as input to the model's feature task.
        page = root / "index.html"
        page.write_text(page.read_text("utf-8").replace('</main>',
            '<div class="actions"><button data-action="pause">暂停</button><button data-action="resume">继续</button></div></main>'), encoding="utf-8")
        script = root / "src/main.js"
        script.write_text(script.read_text("utf-8") + '''
document.querySelector('[data-action=pause]').onclick = () => { if(phase==='playing'){phase='paused';render();} };
document.querySelector('[data-action=resume]').onclick = () => { if(phase==='paused'){phase='playing';render();} };
''', encoding="utf-8")
    elif variant == "shield-oracle":
        # Positive fixture for the shield oracle, never used as input to the model's knowledge task.
        script = root / "src/main.js"
        script.write_text('''let phase = 'menu', x = 0, y = 0, moves = 0, shield = 0, picked = false;
function render() {
  document.querySelector('#phase').textContent = phase;
  document.querySelector('#moves').textContent = String(moves);
  document.querySelector('#feedback').textContent = (phase === 'won' ? '抵达星球！' : phase === 'lost' ? '撞上障碍！' : '航行中') + ` 护盾:${shield}`;
  const board = document.querySelector('#board');
  board.replaceChildren();
  for (let row = 0; row < 3; row++) for (let col = 0; col < 3; col++) {
    const cell = document.createElement('div');
    cell.className = 'cell' + (row === 1 && col === 1 ? ' wall' : '') + (row === y && col === x ? ' player' : '');
    cell.textContent = row === y && col === x ? '🚀' : row === 1 && col === 1 ? '✕' : row === 1 && col === 0 && !picked ? '🛡' : row === 2 && col === 2 ? '★' : '·';
    board.append(cell);
  }
}
function reset() { phase = 'playing'; x = 0; y = 0; moves = 0; shield = 0; picked = false; render(); }
function move(dx, dy) {
  if (phase !== 'playing') return;
  const nx = x + dx, ny = y + dy;
  if (nx < 0 || nx > 2 || ny < 0 || ny > 2) return;
  x = nx; y = ny; moves++;
  if (x === 0 && y === 1 && !picked) { shield = 1; picked = true; }
  if (x === 1 && y === 1) { if (shield > 0) shield = 0; else phase = 'lost'; }
  if (x === 2 && y === 2) phase = 'won';
  render();
}
const directions = { up: [0,-1], down: [0,1], left: [-1,0], right: [1,0] };
for (const [action, delta] of Object.entries(directions)) document.querySelector(`[data-action=${action}]`).onclick = () => move(...delta);
document.querySelector('[data-action=start]').onclick = reset;
document.querySelector('[data-action=restart]').onclick = reset;
addEventListener('keydown', event => {
  const delta = directions[event.key.replace('Arrow', '').toLowerCase()];
  if (delta) { event.preventDefault(); move(...delta); }
});
window.__ruojingInspect = () => ({ phase, x, y, moves, shield });
render();
''', encoding="utf-8")


def seed_knowledge(svc, pid, spec, enabled):
    if not enabled:
        return []
    saved = []
    for entry in spec.get("knowledge", []):
        item = svc.library.save("knowledge", KnowledgeInput(
            title=entry["title"], content=entry["content"], source=entry["source"],
            tags=entry.get("tags", []), roles=entry.get("roles", []), engines=entry.get("engines", []),
            project_id=pid if entry.get("scope") == "project" else None, status="published"))
        saved.append(item["id"])
    return saved


def scenarios(device, groups):
    action = "touch" if device == "mobile" else "click"

    def inspect(label, area, path, value):
        return dict(action="inspect", label=label, duration_ms=0,
                    expect=dict(area=area, path=path, value=value))

    def button(name, label, area=None, path="phase", value=None):
        step = dict(action=action, selector=f'[data-action="{name}"]', label=label, duration_ms=30)
        if area:
            step["expect"] = dict(area=area, path=path, value=value)
        return step

    def move(direction, label, area="controls", path="x", value=1):
        if device == "mobile":
            return button(direction, label, area, path, value)
        return dict(action="key", key="Arrow" + direction.title(), label=label, duration_ms=30,
                    expect=dict(area=area, path=path, value=value))

    result = []
    if "core" in groups:
        steps = [button("start", "start", "start", value="playing"),
                 move("left", "boundary", path="moves", value=0),
                 move("right", "move-right"), move("right", "advance", "progress", "x", 2),
                 move("down", "move-down", path="y", value=1),
                 move("down", "win", "ending", "phase", "won"),
                 dict(action="inspect", label="visible-win", duration_ms=0,
                      expect=dict(area="ending", source="text", operator="contains", value="won")),
                 move("left", "frozen-after-win", path="x", value=2),
                 button("restart", "restart-win", "restart", value="playing"),
                 inspect("reset-moves", "restart", "moves", 0),
                 inspect("reset-x", "restart", "x", 0), inspect("reset-y", "restart", "y", 0),
                 move("right", "next-round"), move("down", "lose", "ending", "phase", "lost"),
                 button("restart", "restart-loss", "restart", value="playing"),
                 inspect("reset-after-loss", "restart", "moves", 0)]
        result.append(PlayScenario(name="core", device=device, steps=steps))
    if "pause" in groups:
        result.append(PlayScenario(name="pause", device=device, steps=[
            button("start", "start", "start", value="playing"), move("right", "move"),
            button("pause", "pause", "controls", value="paused"),
            move("down", "ignore-while-paused", path="y", value=0),
            inspect("keep-moves", "progress", "moves", 1),
            button("resume", "resume", "controls", value="playing"),
            move("right", "continue", "progress", "x", 2), move("down", "down", path="y", value=1),
            move("down", "win-after-resume", "ending", "phase", "won")]))
    if "shield" in groups:
        result.append(PlayScenario(name="shield", device=device, steps=[
            button("start", "start", "start", value="playing"),
            inspect("initial-shield", "start", "shield", 0),
            move("down", "pickup-cell", "progress", "y", 1),
            inspect("shield-charged", "progress", "shield", 1),
            dict(action="inspect", label="visible-shield", duration_ms=0,
                 expect=dict(area="feedback", source="text", operator="contains", value="护盾:1")),
            move("right", "absorb-hazard", "progress", "phase", "playing"),
            inspect("shield-consumed", "progress", "shield", 0),
            inspect("hazard-x", "progress", "x", 1),
            move("right", "leave-hazard", "progress", "x", 2),
            move("down", "win-after-absorb", "ending", "phase", "won"),
            button("restart", "restart-shield", "restart", value="playing"),
            inspect("reset-shield", "restart", "shield", 0)]))
    return result


async def evaluate(browser, root, output, groups):
    results, checks = [], {}
    for device in ("desktop", "mobile"):
        for scenario in scenarios(device, groups):
            folder = output / f"{device}-{scenario.name}"
            result = await run_scenario(browser, root, folder, scenario)
            # Populate absent checks as failures: a crash cannot shrink the denominator.
            prefix = f"{device}/{scenario.name}/"
            checks.update({prefix + step.label: False for step in scenario.steps if step.expect})
            checks.update({prefix + check["label"]: bool(check["passed"]) for check in result["checks"]})
            observations = [result.get("initial", {}), *(step.get("observation", {}) for step in result["steps"])]
            checks[prefix + "layout"] = bool(observations) and all(
                observation and not observation.get("overflow", True) for observation in observations)
            controls = [c for observation in observations for c in observation.get("controls", [])
                        if c.get("width", 0) > 0 and c.get("height", 0) > 0]
            checks[prefix + "touch-targets"] = bool(controls) and all(c["width"] >= 44 and c["height"] >= 44 for c in controls)
            checks[prefix + "controls-in-viewport"] = bool(controls) and all(
                c["x"] >= 0 and c["y"] >= 0 and c["x"] + c["width"] <= observation.get("viewport", {}).get("width", 0) + 1
                and c["y"] + c["height"] <= observation.get("viewport", {}).get("height", 0) + 1
                for observation in observations for c in observation.get("controls", []) if c.get("width", 0) > 0 and c.get("height", 0) > 0)
            checks[prefix + "runtime"] = bool(result["ok"])
            save(folder / "report.json", result)
            results.append({"device": device, "scenario": scenario.name, "ok": result["ok"],
                            "report": (folder / "report.json").relative_to(output).as_posix()})
    return {"passed": bool(checks) and all(checks.values()), "checks": checks, "scenarios": results}


def regression(before, after):
    previously_passed = [key for key, passed in (before or {}).get("checks", {}).items() if passed]
    failed = [key for key in previously_passed if not after.get("checks", {}).get(key, False)]
    return {"eligible_checks": len(previously_passed), "regressed_checks": failed,
            "rate": len(failed) / len(previously_passed) if previously_passed else None}


class MeteredModel:
    def __init__(self, config, limit, *, on_call=None):
        self.client = OpenAICompatible(lambda: config, retries=0, stream_retries=0, timeout=120)
        self.limit, self.calls, self.responses = limit, 0, 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.usage_complete = True
        self.default_model = config.get("model", "unknown")
        self.by_model = {}
        self.config, self.on_call, self.call_records = config, on_call, []

    async def chat(self, messages, tools=None, **kwargs):
        if self.calls >= self.limit:
            raise LLMError("真实任务基准达到模型请求上限")
        self.calls += 1
        name = kwargs.get("model") or self.default_model
        bucket = self.by_model.setdefault(name, dict(requests=0, responses=0, elapsed_seconds=0,
            usage={"prompt_tokens": 0, "completion_tokens": 0}, usage_complete=True))
        bucket["requests"] += 1
        record = dict(model=name, status="interrupted", prompt_tokens=None, completion_tokens=None,
                      pricing=price_snapshot(self.config, name))
        started = time.monotonic()
        try:
            result = await self.client.chat(messages, tools, **kwargs)
            record["status"] = "completed"
            for key in ("prompt_tokens", "completion_tokens"):
                value = result.usage.get(key)
                if type(value) is int and value >= 0:
                    record[key] = value
            if (cached := cached_tokens(result.usage)) is not None:
                record["cached_tokens"] = cached
            if (created := cache_creation_tokens(result.usage)) is not None:
                record["cache_creation_tokens"] = created
        except BaseException:
            self.usage_complete = False
            bucket["usage_complete"] = False
            raise
        finally:
            record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            bucket["elapsed_seconds"] += record["elapsed_ms"] / 1000
            self.call_records.append(record)
            if self.on_call is not None:
                self.on_call(record)
        self.responses += 1
        bucket["responses"] += 1
        for key in self.usage:
            value = result.usage.get(key)
            if type(value) is not int or value < 0:
                self.usage_complete = False
                bucket["usage_complete"] = False
            else:
                self.usage[key] += value
                bucket["usage"][key] += value
        return result

    def costs(self, input_price, output_price, model_prices=None):
        prices = {self.default_model: {"input": input_price, "output": output_price}, **(model_prices or {})}
        result = {}
        for name, bucket in self.by_model.items():
            rate = prices.get(name, {})
            result[name] = {**bucket, "prices_per_million": rate,
                "estimated_cost": estimate_cost(bucket["usage"], bucket["usage_complete"], rate.get("input"), rate.get("output"))}
        costs = [bucket["estimated_cost"] for bucket in result.values()]
        return result, round(sum(costs), 8) if costs and all(cost is not None for cost in costs) else None


def estimate_cost(usage, complete, input_price, output_price):
    if not complete or input_price is None or output_price is None:
        return None
    return round((usage["prompt_tokens"] * input_price + usage["completion_tokens"] * output_price) / 1_000_000, 8)


def _rollup(rows):
    modifications = [r for r in rows if r["kind"] != "create" and r.get("regression", {}).get("eligible_checks")]
    costs = [r.get("estimated_cost") for r in rows]
    usage_rows = [r for r in rows if r.get("usage_complete") and isinstance(r.get("usage"), dict)]
    prompt_tokens = sum(r["usage"].get("prompt_tokens", 0) for r in usage_rows) if len(usage_rows) == len(rows) and rows else None
    completion_tokens = sum(r["usage"].get("completion_tokens", 0) for r in usage_rows) if len(usage_rows) == len(rows) and rows else None
    total_tokens = (prompt_tokens + completion_tokens) if prompt_tokens is not None and completion_tokens is not None else None
    return {"attempts": len(rows), "successes": sum(bool(r.get("success")) for r in rows),
            "success_rate": sum(bool(r.get("success")) for r in rows) / len(rows) if rows else None,
            "modification_attempts_with_baseline": len(modifications),
            "regression_rate": sum(bool(r["regression"]["regressed_checks"]) for r in modifications) / len(modifications) if modifications else None,
            "human_interventions": sum(r.get("human_interventions", 0) for r in rows),
            "model_requests": sum(r.get("model_requests", 0) for r in rows),
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": total_tokens,
            "knowledge_reads": sum(r.get("knowledge_reads_count", 0) for r in rows),
            "knowledge_read_chars": sum(r.get("knowledge_read_chars", 0) for r in rows),
            "elapsed_seconds": round(sum(r.get("elapsed_seconds", 0) for r in rows), 3),
            "estimated_cost": round(sum(costs), 8) if costs and all(c is not None for c in costs) else None,
            "cost_coverage": sum(c is not None for c in costs)}


def summarize(records):
    attempts = [r for r in records if r.get("mode") == "live" and not r.get("replayed")]
    base = _rollup(attempts)
    by_knowledge = {mode: _rollup(rows) for mode in KNOWLEDGE_MODES
                    if (rows := [r for r in attempts if r.get("knowledge_mode") == mode])}
    comparison = None
    if "off" in by_knowledge and "on" in by_knowledge:
        off, on = by_knowledge["off"], by_knowledge["on"]
        comparison = {
            "success_rate_delta": round(on["success_rate"] - off["success_rate"], 4)
            if on["success_rate"] is not None and off["success_rate"] is not None else None,
            "model_requests_delta": on["model_requests"] - off["model_requests"],
            "prompt_tokens_delta": (on["prompt_tokens"] - off["prompt_tokens"])
            if on["prompt_tokens"] is not None and off["prompt_tokens"] is not None else None,
            "completion_tokens_delta": (on["completion_tokens"] - off["completion_tokens"])
            if on["completion_tokens"] is not None and off["completion_tokens"] is not None else None,
            "total_tokens_delta": (on["total_tokens"] - off["total_tokens"])
            if on["total_tokens"] is not None and off["total_tokens"] is not None else None,
            "total_tokens_ratio": round(on["total_tokens"] / off["total_tokens"], 4)
            if on["total_tokens"] is not None and off["total_tokens"] else None,
            "knowledge_reads_delta": on["knowledge_reads"] - off["knowledge_reads"],
        }
    return {**base,
            "by_kind": {kind: {"attempts": len(rows), "successes": sum(bool(r.get("success")) for r in rows)}
                        for kind in ("create", "feature", "fix") if (rows := [r for r in attempts if r["kind"] == kind])},
            "by_knowledge": by_knowledge,
            "knowledge_comparison": comparison}


async def run_case(case, spec, output, browser, config, args, knowledge_mode="off", *, skill=None, on_model_call=None):
    started = time.monotonic()
    meter = model = MeteredModel(config, args.max_requests, on_call=on_model_call)
    cassette = getattr(args, "cassette_path", None)
    if cassette:
        model = CassetteModel(model, cassette, mode=getattr(args, "cassette_mode", "replay"),
                              default_model=config.get("model", ""), bindings={"output": output.resolve()})
    svc = Services.create(output / "home", model=model)
    # Credentials stay in memory; the isolated settings file contains no model key.
    task_models = {key: getattr(args, key + "_model", "") or "" for key in ("routing", "focused", "complex")}
    model_options = {key: config[key] for key in ("temperature", "max_tokens", "reasoning_effort", "explicit_cache", "model_limits") if key in config}
    svc.settings.update({"llm": {**model_options, "model": config["model"], "vision_model": config["model"], "task_models": task_models},
                         "concurrency": {"tasks": 1, "llm": 1},
                         "engines": {"browser_path": browser}, "agent": {"max_steps": 20,
                         "max_run_tokens": getattr(args, "max_run_tokens", 0)}})
    svc.reload()
    team = Team(svc)
    replayed = getattr(args, "cassette_mode", "") == "replay"
    record = {"case": case["id"], "kind": case["kind"], "mode": "live", "knowledge_mode": knowledge_mode,
              "execution_mode": getattr(args, "execution_mode", "team"), "task_models": task_models,
              "success": False, "model": config["model"], "currency": args.currency, "human_interventions": 0,
              "knowledge_reads_count": 0, "knowledge_read_chars": 0, "replayed": replayed,
              "cassette": ({"mode": getattr(args, "cassette_mode", "replay"), "path": str(cassette)}
                           if cassette else None),
              "prices_per_million": {"input": args.input_price, "output": args.output_price}}
    before = None
    try:
        project = svc.storage.create_project(case["id"], "web", "2d")
        pid = project["id"]
        if isinstance(model, CassetteModel):
            model.bind("project", pid)
        svc.ensure_scaffold(pid)
        root = svc.storage.game_dir(pid)
        if case["seed"]:
            seed_game(root, case["seed"])
            before = await evaluate(browser, root, output / "before", ["core"])
            record["before"] = before
            if not expected_seed_result(before, case["seed"] == "broken-restart"):
                record["error_type"] = "InvalidBaseline"
                return record
        record["project_id"] = pid
        record["seeded_knowledge_ids"] = seed_knowledge(svc, pid, spec, knowledge_mode == "on")
        record["before_revision"] = svc.storage.game_revision(pid)
        installed = svc.workspaces.save_skill(pid, SkillInput.model_validate(skill)) if skill else None
        prompt = case["prompt"] + "\n固定验收规格：\n" + spec["contract"]
        run = team.start(pid, prompt, mode=record["execution_mode"], quality="medium")
        if isinstance(model, CassetteModel):
            model.bind("run", run["id"])
        record["run_id"] = run["id"]
        generation_started = time.monotonic()
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), args.timeout)
        except TimeoutError:
            await team.cancel(run["id"])
            record["timed_out"] = True
        record["generation_seconds"] = round(time.monotonic() - generation_started, 3)
        record["run_status"] = run["status"]
        if installed:
            frozen = run.get("context", {})
            record["skill_used"] = (any(s["id"] == installed["id"] and
                (not s["roles"] or any(t["role"] in s["roles"] and t["status"] != "pending" for t in run["tasks"]))
                for s in frozen.get("skills", [])) or
                any(s["skill_id"] == installed["id"] for s in run.get("skill_loads", [])))
        record["routing"] = run.get("routing")
        record["human_interventions"] = len(run.get("steering", []))
        reads = run.get("knowledge_reads", [])
        record["knowledge_reads_count"] = len(reads)
        record["knowledge_read_chars"] = sum(item.get("chars", 0) for item in reads)
        record["context_knowledge_count"] = len(run.get("context", {}).get("knowledge", []))
        record["context_catalog_count"] = len(run.get("context", {}).get("knowledge_catalog", []))
        record["after_revision"] = svc.storage.game_revision(pid)
        static = await svc.engine_for(project).validate(root)
        after = await evaluate(browser, root, output / "after", case["acceptance"])
        record.update(before=before, after=after, regression=regression(before, after), static=static.public())
        record["success"] = run["status"] == "completed" and static.ok and after["passed"]
        save(output / "run.json", run)
    except Exception as error:
        # Provider diagnostics can contain secrets; keep only the failure class in public reports.
        record["error_type"] = type(error).__name__
    finally:
        await team.shutdown()
        await asyncio.to_thread(svc.preview.close)
        models, cost = model.costs(args.input_price, args.output_price, getattr(args, "model_prices", None))
        record.update(elapsed_seconds=round(time.monotonic() - started, 3), model_requests=model.calls,
                      model_responses=model.responses, usage=model.usage, usage_complete=model.usage_complete,
                      models=models, estimated_cost=cost, model_calls=meter.call_records)
        save(output / "result.json", record)
    return record


def markdown(report):
    summary = report["summary"]
    cassette = report.get("cassette")
    mode = f"{report['mode']}（cassette {cassette['mode']}）" if cassette else report['mode']
    lines = ["# Web 真实任务基准", "", f"套件：`{report['suite']['id']}`，摘要：`{report['suite']['sha256']}`。", "",
             f"模式：{mode}（知识设置：{report.get('knowledge', 'off')}）。真实任务次数：{summary['attempts']}；成功率：{summary['success_rate']}。"
             + (" cassette 回放不计入真实任务汇总。" if cassette and cassette.get("mode") == "replay" else ""),
             "", "| 任务 | 类型 | 知识 | 模式 | 结果 | 耗时（秒） | 模型请求 | 总 Token | 知识查阅 | 估算费用 |",
             "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in report["records"]:
        usage = r.get("usage") or {}
        total_tok = (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)) if r.get("usage_complete") else "—"
        lines.append(f"| {r['case']} | {r['kind']} | {r.get('knowledge_mode', '—')} | {r['mode']} | "
                     f"{r.get('success', r.get('expected_result_verified', False))} | {r.get('elapsed_seconds', '—')} | "
                     f"{r.get('model_requests', 0)} | {total_tok} | {r.get('knowledge_reads_count', 0)} | {r.get('estimated_cost', '未知')} |")
    if comp := summary.get("knowledge_comparison"):
        off, on = summary["by_knowledge"]["off"], summary["by_knowledge"]["on"]
        lines += ["", "## 知识开/关对照汇总", "",
                  "| 维度 | 知识关闭 (off) | 知识开启 (on) | 变化 (on - off) |",
                  "| --- | ---: | ---: | ---: |",
                  f"| 成功率 | {off['success_rate']} | {on['success_rate']} | {comp['success_rate_delta']} |",
                  f"| 模型请求数 | {off['model_requests']} | {on['model_requests']} | {comp['model_requests_delta']} |",
                  f"| 输入 Token | {off['prompt_tokens']} | {on['prompt_tokens']} | {comp['prompt_tokens_delta']} |",
                  f"| 输出 Token | {off['completion_tokens']} | {on['completion_tokens']} | {comp['completion_tokens_delta']} |",
                  f"| 总 Token | {off['total_tokens']} | {on['total_tokens']} | {comp['total_tokens_delta']} |",
                  f"| 知识按需查阅次数 | {off['knowledge_reads']} | {on['knowledge_reads']} | {comp['knowledge_reads_delta']} |"]
    lines += ["", "self-check 仅验证固定夹具和浏览器判定器，不计入真实模型成功率。费用缺失保持未知，不按零计算。",
              "状态断言结合真实输入、可见文本与截图；本套件不测量真人趣味性、复杂项目能力或竞品排名。",
              "人工介入统计仅覆盖本执行器记录的补充指令；该入口无人值守，不接受外部修改工程。"]
    return "\n".join(lines) + "\n"


def expected_seed_result(result, broken):
    failed = [key for key, passed in result["checks"].items() if not passed]
    if not broken:
        return not failed
    return bool(failed) and all(key.endswith(("reset-moves", "reset-after-loss", "runtime")) for key in failed) and all(
        not result["checks"].get(f"{device}/core/reset-moves", True) for device in ("desktop", "mobile"))


def _oracle_variant(case):
    if "shield" in case["acceptance"]:
        return "shield-oracle"
    if "pause" in case["acceptance"]:
        return "pause-oracle"
    return case["seed"] or "base"


async def execute(args, config=None):
    spec = suite()
    cases = [case for case in spec["cases"] if not args.case or case["id"] in args.case]
    unknown = set(args.case or []) - {case["id"] for case in spec["cases"]}
    if unknown:
        raise ValueError("未知任务：" + ", ".join(sorted(unknown)))
    knowledge_setting = getattr(args, "knowledge", "off") or "off"
    modes = KNOWLEDGE_MODES if knowledge_setting == "compare" and args.mode == "live" else (
        ("on",) if knowledge_setting == "on" else ("off",))
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"schema_version": 1, "mode": args.mode, "knowledge": knowledge_setting, "suite": spec,
              "execution_mode": getattr(args, "execution_mode", "team"),
              "cassette": ({"mode": getattr(args, "cassette_mode", "replay"),
                            "path": str(getattr(args, "cassette_path", ""))}
                           if getattr(args, "cassette_path", None) else None),
              "environment": {"python": platform.python_version(), "system": platform.system(), "browser": Path(args.browser).name},
              "limits": {"requests_per_case": args.max_requests, "seconds_per_case": args.timeout},
              "records": [], "summary": summarize([])}

    def checkpoint():
        report["summary"] = summarize(report["records"])
        save(output / "report.json", report)
        _atomic_write(output / "report.md", markdown(report).encode("utf-8"))

    checkpoint()
    for repetition in range(args.repeat):
        for case in cases:
            for k_mode in modes:
                suffix = f"-knowledge-{k_mode}" if len(modes) > 1 else ""
                folder = output / f"{case['id']}{suffix}-{repetition + 1}"
                folder.mkdir()
                if args.mode == "self-check":
                    root = folder / "game"
                    seed_game(root, _oracle_variant(case))
                    result = await evaluate(args.browser, root, folder / "evidence", case["acceptance"])
                    broken = case["seed"] == "broken-restart"
                    expected = expected_seed_result(result, broken)
                    record = {"case": case["id"], "kind": case["kind"], "mode": "self-check",
                              "expected_result_verified": bool(expected), "oracle": result,
                              "limitation": "使用参考夹具验证判定器；未调用模型，不计入任务成功率"}
                    save(folder / "result.json", record)
                else:
                    record = await run_case(case, spec, folder, args.browser, config, args, knowledge_mode=k_mode)
                record["repetition"] = repetition + 1
                report["records"].append(record)
                checkpoint()
    return report
