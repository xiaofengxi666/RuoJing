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

from .llm import LLMError, OpenAICompatible
from .playtesting import PlayScenario, run_scenario
from .runtime.team import Team
from .services import Services
from .storage import _atomic_write

SUITE_PATH = Path(__file__).resolve().parents[1] / "benchmarks/web-v1.json"
FIXTURE = SUITE_PATH.parent / "fixtures/grid"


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
    def __init__(self, config, limit):
        self.client = OpenAICompatible(lambda: config, retries=0, timeout=120)
        self.limit, self.calls, self.responses = limit, 0, 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.usage_complete = True

    async def chat(self, messages, tools=None, **kwargs):
        if self.calls >= self.limit:
            raise LLMError("真实任务基准达到模型请求上限")
        self.calls += 1
        try:
            result = await self.client.chat(messages, tools, **kwargs)
        except BaseException:
            self.usage_complete = False
            raise
        self.responses += 1
        for key in self.usage:
            value = result.usage.get(key)
            if type(value) is not int or value < 0:
                self.usage_complete = False
            else:
                self.usage[key] += value
        return result


def estimate_cost(usage, complete, input_price, output_price):
    if not complete or input_price is None or output_price is None:
        return None
    return round((usage["prompt_tokens"] * input_price + usage["completion_tokens"] * output_price) / 1_000_000, 8)


def summarize(records):
    attempts = [r for r in records if r.get("mode") == "live"]
    modifications = [r for r in attempts if r["kind"] != "create" and r.get("regression", {}).get("eligible_checks")]
    costs = [r.get("estimated_cost") for r in attempts]
    return {"attempts": len(attempts), "successes": sum(bool(r.get("success")) for r in attempts),
            "success_rate": sum(bool(r.get("success")) for r in attempts) / len(attempts) if attempts else None,
            "modification_attempts_with_baseline": len(modifications),
            "regression_rate": sum(bool(r["regression"]["regressed_checks"]) for r in modifications) / len(modifications) if modifications else None,
            "human_interventions": sum(r.get("human_interventions", 0) for r in attempts),
            "model_requests": sum(r.get("model_requests", 0) for r in attempts),
            "elapsed_seconds": round(sum(r.get("elapsed_seconds", 0) for r in attempts), 3),
            "estimated_cost": round(sum(costs), 8) if costs and all(c is not None for c in costs) else None,
            "cost_coverage": sum(c is not None for c in costs),
            "by_kind": {kind: {"attempts": len(rows), "successes": sum(bool(r.get("success")) for r in rows)}
                        for kind in ("create", "feature", "fix") if (rows := [r for r in attempts if r["kind"] == kind])}}


async def run_case(case, spec, output, browser, config, args):
    started = time.monotonic()
    model = MeteredModel(config, args.max_requests)
    svc = Services.create(output / "home", model=model)
    # Credentials stay in memory; the isolated settings file contains no model key.
    svc.settings.update({"llm": {"model": config["model"], "vision_model": config["model"]},
                         "concurrency": {"tasks": 1, "llm": 1},
                         "engines": {"browser_path": browser}, "agent": {"max_steps": 20}})
    svc.reload()
    team = Team(svc)
    record = {"case": case["id"], "kind": case["kind"], "mode": "live", "success": False,
              "model": config["model"], "currency": args.currency, "human_interventions": 0,
              "prices_per_million": {"input": args.input_price, "output": args.output_price}}
    before = None
    try:
        project = svc.storage.create_project(case["id"], "web", "2d")
        pid = project["id"]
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
        record["before_revision"] = svc.storage.game_revision(pid)
        prompt = case["prompt"] + "\n固定验收规格：\n" + spec["contract"]
        run = team.start(pid, prompt, quality="medium")
        record["run_id"] = run["id"]
        generation_started = time.monotonic()
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), args.timeout)
        except TimeoutError:
            await team.cancel(run["id"])
            record["timed_out"] = True
        record["generation_seconds"] = round(time.monotonic() - generation_started, 3)
        record["run_status"] = run["status"]
        record["human_interventions"] = len(run.get("steering", []))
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
        record.update(elapsed_seconds=round(time.monotonic() - started, 3), model_requests=model.calls,
                      model_responses=model.responses, usage=model.usage, usage_complete=model.usage_complete,
                      estimated_cost=estimate_cost(model.usage, model.usage_complete, args.input_price, args.output_price))
        save(output / "result.json", record)
    return record


def markdown(report):
    summary = report["summary"]
    lines = ["# Web 真实任务基准", "", f"套件：`{report['suite']['id']}`，摘要：`{report['suite']['sha256']}`。", "",
             f"模式：{report['mode']}。真实任务次数：{summary['attempts']}；成功率：{summary['success_rate']}。",
             "", "| 任务 | 类型 | 模式 | 结果 | 耗时（秒） | 模型请求 | 估算费用 |", "| --- | --- | --- | --- | ---: | ---: | ---: |"]
    for r in report["records"]:
        lines.append(f"| {r['case']} | {r['kind']} | {r['mode']} | {r.get('success', r.get('expected_result_verified', False))} | {r.get('elapsed_seconds', '—')} | {r.get('model_requests', 0)} | {r.get('estimated_cost', '未知')} |")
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


async def execute(args, config=None):
    spec = suite()
    cases = [case for case in spec["cases"] if not args.case or case["id"] in args.case]
    unknown = set(args.case or []) - {case["id"] for case in spec["cases"]}
    if unknown:
        raise ValueError("未知任务：" + ", ".join(sorted(unknown)))
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"schema_version": 1, "mode": args.mode, "suite": spec,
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
            folder = output / f"{case['id']}-{repetition + 1}"
            folder.mkdir()
            if args.mode == "self-check":
                root = folder / "game"
                seed_game(root, "pause-oracle" if case["kind"] == "feature" else case["seed"] or "base")
                result = await evaluate(args.browser, root, folder / "evidence", case["acceptance"])
                broken = case["seed"] == "broken-restart"
                expected = expected_seed_result(result, broken)
                record = {"case": case["id"], "kind": case["kind"], "mode": "self-check",
                          "expected_result_verified": bool(expected), "oracle": result,
                          "limitation": "使用参考夹具验证判定器；未调用模型，不计入任务成功率"}
                save(folder / "result.json", record)
            else:
                record = await run_case(case, spec, folder, args.browser, config, args)
            record["repetition"] = repetition + 1
            report["records"].append(record)
            checkpoint()
    return report
