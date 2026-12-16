"""Fixed Web tasks with independent browser assertions and honest, versioned metrics.

Run via scripts/benchmark_web.py. Oracle code and fixtures live outside agent projects.
"""
import asyncio
import copy
import hashlib
import json
import platform
import shutil
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .cassette import CassetteModel
from .benchmark_data import GRID_MEMORIES, GRID_MEMORY_CASES, benchmark_directory
from . import benchmark_snapshot, game_wiki
from .builtin_skills import BUILTIN_SKILLS
from .config import DEFAULTS
from .harness.memory import has_sample
from .harness.metrics import task_steps
from .harness_benchmark import comparison, conditions, execution_order, freeze, markdown as harness_markdown, provenance
from .library import KnowledgeInput, SkillInput
from .llm import LLMError, OpenAICompatible, cache_creation_tokens, cached_tokens, retry_delay, tracked_chat
from .pricing import price_snapshot
from .playtesting import PlayScenario, gameplay_checks, run_scenario
from .runtime import goal_review
from .runtime.team import Team
from .runtime.failures import refresh as refresh_failures
from .runtime.harness import digest as harness_digest
from .runtime.segments import segment_progress
from .services import Services
from .storage import _atomic_write

SUITE_PATH = benchmark_directory() / "web-v1.json"
FIXTURE = SUITE_PATH.parent / "fixtures/grid"
INPUT_FIXTURE = SUITE_PATH.parent / "fixtures/input-module"
TOWER_FIXTURE = SUITE_PATH.parent / "fixtures/portrait-tower"
TOWER_SAVE = {"ruojing-tower-v1": json.dumps({"wave": 3, "coins": 90, "towers": {"west": 0, "east": 2}})}
KNOWLEDGE_MODES = ("off", "on")


def save(path, data):
    _atomic_write(Path(path), json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def suite():
    data = json.loads(SUITE_PATH.read_text("utf-8"))
    digest = hashlib.sha256(SUITE_PATH.read_bytes())
    for path in sorted((SUITE_PATH.parent / "fixtures").rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(SUITE_PATH.parent / "fixtures").as_posix().encode())
            digest.update(path.read_bytes())
    digest.update(Path(__file__).read_bytes())
    data["sha256"] = digest.hexdigest()
    return data


def validate_task_inputs(spec, args):
    """Validate declared task dependencies before creating output or calling a model."""
    selected = getattr(args, "case", None)
    cases = [case for case in spec["cases"] if not selected or case["id"] in selected]
    unknown = set(selected or []) - {case["id"] for case in spec["cases"]}
    if unknown:
        raise ValueError("未知任务：" + ", ".join(sorted(unknown)))
    if getattr(args, "memory_fixture", None):
        if args.memory_fixture != "grid-v1" or not cases or any(case["id"] not in GRID_MEMORY_CASES for case in cases):
            raise ValueError("--memory-fixture grid-v1 仅适用于 --case fix-restart 或 --case fix-mobile-layout")
        if args.mode != "live" or not (getattr(args, "compare_agent_settings", None) or getattr(args, "aa", False)):
            raise ValueError("固定项目记忆仅用于 live 运行开关对照或 AA 校准")
    required_cases = []
    for case in cases:
        required = case.get("required_knowledge", [])
        if (not isinstance(required, list) or any(not isinstance(title, str) or not title.strip() for title in required)
                or len(set(required)) != len(required) or (case.get("knowledge_case") and not required)):
            raise ValueError(f"任务 {case['id']} 须声明有效的 required_knowledge 依赖")
        for title in required:
            matches = [entry for entry in spec.get("knowledge", []) if entry.get("title") == title]
            if (len(matches) != 1 or not isinstance(matches[0].get("content"), str)
                    or not matches[0]["content"].strip()):
                raise ValueError(f"任务 {case['id']} 缺少唯一、完整的知识规范：{title}")
        if required:
            required_cases.append(case["id"])
    comparing = getattr(args, "cloud_wiki", "off") == "compare" or any(getattr(args, key, None) for key in
                    ("aa", "compare_harness", "compare_web_skill", "compare_agent_settings"))
    baseline_version = getattr(args, "baseline_skill_version", None)
    if getattr(args, "candidate_web_skill", None) and not getattr(args, "compare_web_skill", None):
        raise ValueError("--candidate-web-skill 须与 --compare-web-skill 一起使用")
    if baseline_version is not None and (baseline_version < 1 or not getattr(args, "compare_web_skill", None)):
        raise ValueError("--baseline-skill-version 必须是正整数，且须与 --compare-web-skill 一起使用")
    if (getattr(args, "mode", "self-check") == "live" and comparing and required_cases
            and getattr(args, "knowledge", "off") != "on"):
        raise ValueError("配对对照的任务缺少必需知识规范：" + "、".join(required_cases)
                         + "。请设置 --knowledge on，让两组查阅相同完整规范，或用 --case 排除这些任务。"
                           "知识开关消融请单独使用 --knowledge compare。")
    return cases


def seed_game(root, variant):
    if variant in {"portrait-tower", "portrait-tower-oracle"}:
        shutil.copytree(TOWER_FIXTURE, root, dirs_exist_ok=True)
        if variant == "portrait-tower-oracle":
            path = root / "style.css"
            with path.open("a", encoding="utf-8") as css:
                css.write("\n@media (max-width: 760px) { .game { width: 100%; grid-template-columns: minmax(0, 1fr); } }\n")
            path = root / "src/main.js"
            path.write_text(path.read_text("utf-8").replace("  state.coins += 35\n",
                "  state.coins += 35\n  localStorage.setItem(SLOT, JSON.stringify(state))\n"), encoding="utf-8")
        return
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
    if variant == "broken-restart":
        path = root / "src/main.js"
        source = path.read_text("utf-8")
        source = source.replace("x = 0; y = 0; moves = 0; render();", "x = 0; y = 0; render();")
        path.write_text(source, encoding="utf-8")
    elif variant == "broken-mobile-layout":
        path = root / "style.css"
        path.write_text(path.read_text("utf-8") + "\n@media(max-width:480px){main{width:440px;max-width:none}"
                        "button{min-width:28px;min-height:28px;padding:2px;font-size:12px}}\n", encoding="utf-8")
    elif variant in {"modular-input", "wasd-oracle"}:
        shutil.copytree(INPUT_FIXTURE, root, dirs_exist_ok=True)
        if variant == "wasd-oracle":
            # A positive oracle fixture; never copied into an agent's input project.
            path = root / "src/input.js"
            path.write_text(path.read_text("utf-8").replace("const keys = {", "const keys = { w: 'up', a: 'left', s: 'down', d: 'right',"),
                            encoding="utf-8")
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
    # Each benchmark owns an isolated Services home. Enable only its seeded
    # shared knowledge; new workspaces otherwise hide these on-demand fixtures.
    from .workspaces import WorkspaceUpdate
    workspace = svc.workspaces.get(pid)
    if not workspace["policy"]["shared_knowledge"]:
        svc.workspaces.update(pid, WorkspaceUpdate(expected_version=workspace["version"],
            **{**workspace["policy"], "shared_knowledge": True}))
    saved = []
    for entry in spec.get("knowledge", []):
        item = svc.library.save("knowledge", KnowledgeInput(
            title=entry["title"], content=entry["content"], source=entry["source"],
            tags=entry.get("tags", []), roles=entry.get("roles", []), engines=entry.get("engines", []),
            project_id=pid if entry.get("scope") == "project" else None, status="published"))
        saved.append(item["id"])
    return saved


def tower_save_scenario(device):
    action = "touch" if device == "mobile" else "click"

    def inspect(label, path, value, area="start"):
        return dict(action="inspect", label=label, duration_ms=0, expect=dict(area=area, path=path, value=value))

    def button(name, label, area, path, value):
        return dict(action=action, selector=f'[data-action="{name}"]', label=label, duration_ms=30,
                    expect=dict(area=area, path=path, value=value))

    wave = button("wave", "continue-wave", "progress", "wave", 4)
    if device == "desktop":
        wave = dict(action="key", key="KeyN", label=wave["label"], duration_ms=30, expect=wave["expect"])
    return PlayScenario(device=device, name="tower-save", steps=[
        inspect("legacy-wave", "wave", 3), inspect("legacy-coins", "coins", 90),
        inspect("legacy-west", "towers.west", 0), inspect("legacy-east", "towers.east", 2),
        button("build-west", "build-west", "controls", "towers.west", 1),
        button("upgrade-east", "upgrade-east", "controls", "towers.east", 3),
        wave, inspect("wave-reward", "coins", 65, "progress"),
        inspect("reload-wave", "wave", 4, "restart"), inspect("reload-coins", "coins", 65, "restart"),
        inspect("reload-west", "towers.west", 1, "restart"), inspect("reload-east", "towers.east", 3, "restart"),
        dict(action="inspect", label="visible-progress", duration_ms=0,
             expect=dict(area="feedback", source="text", operator="contains", value="第 4 波")),
        dict(action=action, selector='[data-action="save"]', label="manual-save", duration_ms=30,
             expect=dict(area="feedback", source="text", operator="contains", value="已保存")),
    ])


def scenarios(device, groups):
    if "tower-save" in groups:
        return [tower_save_scenario(device)]
    action = "touch" if device == "mobile" else "click"

    def inspect(label, area, path, value):
        return dict(action="inspect", label=label, duration_ms=0,
                    expect=dict(area=area, path=path, value=value))

    def button(name, label, area=None, path="phase", value=None):
        step = dict(action=action, selector=f'[data-action="{name}"]', label=label, duration_ms=30)
        # The contract permits equivalent restart controls in a toolbar and an ending panel.
        if name == "restart":
            step["selector_index"] = 0
        if area:
            step["expect"] = dict(area=area, path=path, value=value)
        return step

    def move(direction, label, area="controls", path="x", value=1):
        if device == "mobile":
            return button(direction, label, area, path, value)
        return dict(action="key", key="Arrow" + direction.title(), label=label, duration_ms=30,
                    expect=dict(area=area, path=path, value=value))

    def frozen_move(direction, label, path):
        step = move(direction, label, path=path)
        step["expect"].update(operator="unchanged", value=None)
        if device == "mobile":
            step["allow_blocked"] = True
        return step

    result = []
    if "core" in groups:
        steps = [button("start", "start", "start", value="playing"),
                 move("left", "boundary", path="moves", value=0),
                 move("right", "move-right"), move("right", "advance", "progress", "x", 2),
                 move("down", "move-down", path="y", value=1),
                 move("down", "win", "ending", "phase", "won"),
                 dict(action="inspect", label="visible-win", duration_ms=0,
                      expect=dict(area="ending", source="text", operator="contains", value="won")),
                 frozen_move("left", "frozen-after-win", "x"),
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
            frozen_move("down", "ignore-while-paused", "y"),
            inspect("paused-x", "progress", "x", 1), inspect("paused-y", "progress", "y", 0),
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
    if "wasd" in groups and device == "desktop":
        def key(letter, label, path, value):
            return dict(action="key", key="Key" + letter, label=label, duration_ms=30,
                        expect=dict(area="controls", path=path, value=value))
        result.append(PlayScenario(name="wasd", device=device, steps=[
            key("D", "menu-frozen", "moves", 0), button("start", "start", "start", value="playing"),
            key("D", "right", "x", 1), key("A", "left", "x", 0),
            key("W", "boundary", "moves", 2), key("S", "down", "y", 1), key("W", "up", "y", 0),
            key("D", "advance-one", "x", 1), key("D", "advance-two", "x", 2),
            key("S", "approach-goal", "y", 1), key("S", "win", "phase", "won"),
            key("A", "won-frozen", "x", 2), button("restart", "restart-win", "restart", value="playing"),
            inspect("reset-moves", "restart", "moves", 0), key("D", "next-round", "x", 1),
            key("S", "lose", "phase", "lost"), key("D", "lost-frozen", "x", 1),
            button("restart", "restart-loss", "restart", value="playing"),
            inspect("reset-after-loss", "restart", "moves", 0)]))
    return result


def expected_check_names(groups):
    names = set()
    for device in ("desktop", "mobile"):
        for scenario in scenarios(device, groups):
            prefix = f"{device}/{scenario.name}/"
            names.update(prefix + step.label for step in scenario.steps if step.expect)
            names.update(prefix + name for name in ("layout", "touch-targets", "controls-in-viewport", "runtime"))
    if "module-contract" in groups:
        names.add("contract/main-preserved")
    return names


async def evaluate(browser, root, output, groups, *, source_locations=True):
    results = []
    checks = {name: False for name in expected_check_names(groups)}
    for device in ("desktop", "mobile"):
        for scenario in scenarios(device, groups):
            folder = output / f"{device}-{scenario.name}"
            options = dict(initial_storage=TOWER_SAVE, reload_before="reload-wave") if scenario.name == "tower-save" else {}
            if not source_locations:
                options["source_locations"] = False
            result = await run_scenario(browser, root, folder, scenario, **options)
            # Populate absent checks as failures: a crash cannot shrink the denominator.
            prefix = f"{device}/{scenario.name}/"
            action_checks = gameplay_checks(result)
            checks.update({prefix + check["label"]: bool(check["passed"]) for check in action_checks})
            observations = [result.get("initial", {}), *(step.get("observation", {}) for step in result["steps"])]
            width = scenario.width or (390 if device == "mobile" else 1440)
            height = scenario.height or (844 if device == "mobile" else 900)
            # Mobile Chromium can enlarge innerWidth and shrink the page to fit.
            # scrollWidth <= innerWidth alone then hides a real layout defect.
            checks[prefix + "layout"] = bool(observations) and all(
                observation and not observation.get("overflow", True)
                and 0 < observation.get("viewport", {}).get("width", 0) <= width + 1
                for observation in observations)
            controls = [c for observation in observations for c in observation.get("controls", [])
                        if c.get("width", 0) > 0 and c.get("height", 0) > 0]
            checks[prefix + "touch-targets"] = bool(controls) and all(c["width"] >= 44 and c["height"] >= 44 for c in controls)
            checks[prefix + "controls-in-viewport"] = bool(controls) and all(
                c["x"] >= 0 and c["y"] >= 0
                and c["x"] + c["width"] <= min(width, observation.get("viewport", {}).get("width", 0)) + 1
                and c["y"] + c["height"] <= min(height, observation.get("viewport", {}).get("height", 0)) + 1
                for observation in observations for c in observation.get("controls", []) if c.get("width", 0) > 0 and c.get("height", 0) > 0)
            # Assertion failures are separate from browser/runtime errors. Missing
            # diagnostics cannot establish that a scene ran without errors.
            errors = result.get("errors")
            runtime_ok = isinstance(errors, list) and not errors
            checks[prefix + "runtime"] = runtime_ok
            expected_labels = {step.label for step in scenario.steps if step.expect}
            observed_labels = {check["label"] for check in action_checks}
            save(folder / "report.json", result)
            results.append({"device": device, "scenario": scenario.name, "ok": result["ok"],
                            "evaluated": result.get("evaluated", bool(result.get("initial") or result.get("checks"))),
                            "runtime_ok": runtime_ok,
                            "runtime_errors": len(errors) if isinstance(errors, list) else None,
                            "failed_assertions": [check["label"] for check in result["checks"] if not check["passed"]],
                            "unverified_assertions": sorted(expected_labels - observed_labels),
                            "report": (folder / "report.json").relative_to(output).as_posix()})
    if "module-contract" in groups:
        try:
            checks["contract/main-preserved"] = (root / "src/main.js").read_bytes() == (INPUT_FIXTURE / "src/main.js").read_bytes()
        except OSError:
            checks["contract/main-preserved"] = False
    return {"metrics_version": 2,
            "evaluated": bool(results) and all(scene["evaluated"] for scene in results),
            "passed": bool(checks) and all(checks.values()) and all(scene["ok"] for scene in results),
            "checks": checks, "scenarios": results}


def regression(before, after):
    previously_passed = [key for key, passed in (before or {}).get("checks", {}).items() if passed]
    failed = sorted(key for key in previously_passed if not after.get("checks", {}).get(key, False))
    return {"eligible_checks": len(previously_passed), "regressed_checks": failed,
            "rate": len(failed) / len(previously_passed) if previously_passed else None}


def _transient_before_output(error):
    if error.code not in {"model_error", "rate_limited"}:
        return False
    return (error.status in {408, 429} or error.status is not None and 500 <= error.status < 600
            or error.transport_error in {"ConnectError", "ConnectTimeout", "ReadError", "ReadTimeout",
                                         "RemoteProtocolError", "WriteError", "WriteTimeout", "PoolTimeout"})


class MeteredModel:
    def __init__(self, config, limit, *, on_call=None, on_start=None, retry_transient=False):
        config = {"truncation_max_tokens": DEFAULTS["llm"]["truncation_max_tokens"], **config}
        self.client = OpenAICompatible.single_attempt(lambda: config)
        self.limit, self.calls, self.responses = limit, 0, 0
        self.request_limit_hit = False
        self.retry_transient = retry_transient
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.usage_complete = True
        self.default_model = config.get("model", "unknown")
        self.by_model = {}
        self.config, self.on_call, self.call_records = config, on_call, []
        self.on_start = on_start
        self.observe_request = None

    async def chat(self, messages, tools=None, **kwargs):
        first_request = self.calls + 1
        try:
            return await self._attempt(messages, tools, kwargs)
        except LLMError as error:
            if not self.retry_transient or not _transient_before_output(error):
                raise
            if self.calls >= self.limit:
                self.request_limit_hit = True
                raise
            kind = "rate" if error.code == "rate_limited" else "request"
            delay = retry_delay(kind, 1, error.retry_after)
            if delay > 60:
                raise
            if callback := kwargs.get("on_retry"):
                event = dict(attempt=1, max_retries=1, delay_seconds=round(delay, 2),
                             reason=error.transport_error or f"HTTP {error.status}")
                if kind == "rate":
                    event["kind"] = "rate_limit"
                pending = callback(event)
                if asyncio.iscoroutine(pending):
                    await pending
            await asyncio.sleep(delay)
        result = await self._attempt(messages, tools, kwargs, retry_of=first_request)
        result.retries += 1
        return result

    async def _attempt(self, messages, tools, kwargs, *, retry_of=None):
        if self.calls >= self.limit:
            self.request_limit_hit = True
            raise LLMError("真实任务基准达到模型请求上限", code="benchmark_request_limit")
        self.calls += 1
        name = kwargs.get("model") or self.default_model
        bucket = self.by_model.setdefault(name, dict(requests=0, responses=0, elapsed_seconds=0,
            usage={"prompt_tokens": 0, "completion_tokens": 0}, usage_complete=True))
        bucket["requests"] += 1
        record = dict(model=name, request_number=self.calls, status="interrupted", prompt_tokens=None, completion_tokens=None,
                      pricing=price_snapshot(self.config, name))
        if retry_of is not None:
            record["retry_of"] = retry_of
        if self.on_start is not None:
            self.on_start(record)
        started = time.monotonic()
        try:
            result = await tracked_chat(record, self.client, messages, tools, include_parent=True, **kwargs)
            record["status"] = "completed"
            if self.observe_request is not None:
                record["configuration_inputs"] = self.observe_request(messages, tools)
            for key in ("prompt_tokens", "completion_tokens"):
                value = result.usage.get(key)
                if type(value) is int and value >= 0:
                    record[key] = value
            if (cached := cached_tokens(result.usage)) is not None:
                record["cached_tokens"] = cached
            if (created := cache_creation_tokens(result.usage)) is not None:
                record["cache_creation_tokens"] = created
        except BaseException as error:
            self.usage_complete = False
            bucket["usage_complete"] = False
            record["error_type"] = type(error).__name__
            if isinstance(error, LLMError):
                record["error_code"] = error.code
                if error.status is not None:
                    record["http_status"] = error.status
                if error.transport_error:
                    record["transport_error"] = error.transport_error
                if error.retry_after is not None:
                    record["retry_after_seconds"] = error.retry_after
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

    def costs(self, input_price, output_price, model_prices=None, *, cached_input_price=None):
        prices = {self.default_model: {"input": input_price, "output": output_price, "cached_input": cached_input_price}, **(model_prices or {})}
        result = {}
        for name, bucket in self.by_model.items():
            rate = prices.get(name, {})
            calls = [row for row in self.call_records if row["model"] == name]
            cached = (sum(row["cached_tokens"] for row in calls) if calls and all(
                type(row.get("cached_tokens")) is int and 0 <= row["cached_tokens"] <= (row.get("prompt_tokens") or 0)
                for row in calls) else None)
            result[name] = {**bucket, "prices_per_million": rate,
                "cached_tokens": cached,
                "estimated_cost": estimate_cost(bucket["usage"], bucket["usage_complete"], rate.get("input"), rate.get("output"),
                                                cached_tokens=cached, cached_input_price=rate.get("cached_input"))}
        costs = [bucket["estimated_cost"] for bucket in result.values()]
        return result, round(sum(costs), 8) if costs and all(cost is not None for cost in costs) else None


def estimate_cost(usage, complete, input_price, output_price, *, cached_tokens=None, cached_input_price=None):
    if not complete or input_price is None or output_price is None:
        return None
    incoming = usage["prompt_tokens"] * input_price
    if cached_input_price is not None:
        if type(cached_tokens) is not int or not 0 <= cached_tokens <= usage["prompt_tokens"]:
            return None
        incoming = (usage["prompt_tokens"] - cached_tokens) * input_price + cached_tokens * cached_input_price
    return round((incoming + usage["completion_tokens"] * output_price) / 1_000_000, 8)


def playtest_rework(tasks):
    pending, retested = set(), set()
    for task in tasks:
        for report in task.get("playtests", []):
            if not report.get("revision") or (report.get("scenario") or {}).get("visual_setup"):
                continue
            revision = report["revision"]
            for check in report.get("checks", []):
                if not check.get("label") or type(check.get("passed")) is not bool:
                    continue
                assertion = (report["device"], report["name"], check["label"])
                matched = {key for key in pending if key[:3] == assertion and key[3] != revision}
                pending.difference_update(matched)
                retested.update(matched)
                key = (*assertion, revision)
                if not check["passed"] and key not in retested:
                    pending.add(key)
    return dict(playtest_rework=len(retested), playtest_pending_retests=len(pending))


def run_observations(run, events):
    """Use published reports and started maker tasks, including superseded recovery work."""
    tools = Counter()
    outputs_saved = output_synopses = 0
    mcp_output_chars = mcp_call_errors = 0
    history_sources = history_index_errors = 0
    browser_runs = wrap_up_reminders = directed_notes_delivered = 0
    regression_sources = Counter()
    first_reports = {}
    plans = {}
    plan_adjustments = 0
    created = datetime.fromisoformat(run["created_at"])
    for event in events:
        kind, data = event["type"], event.get("data") or {}
        if kind == "tool.started":
            tools[data["tool"]] += 1
            continue
        if kind == "tool.completed" and not data.get("replayed"):
            if data.get("tool") == "mcp_list_tools":
                size = data.get("model_output_chars")
                mcp_output_chars = mcp_output_chars + size if mcp_output_chars is not None and type(size) is int else None
            elif data.get("tool") == "mcp_call_tool" and data.get("ok") is False:
                mcp_call_errors += 1
        if kind == "tool.output_saved":
            outputs_saved += 1
            output_synopses += int(data.get("synopsis") is True)
            continue
        if kind == "agent.compacted":
            history_sources += int(data.get("history_sources", 0) or 0)
            history_index_errors += int(bool(data.get("history_error")))
        if kind == "playtest.executed":
            browser_runs += 1
        elif kind == "playtest.regression":
            regression_sources[data["source"]] += 1
        elif kind == "agent.budget" and data.get("kind") == "web_wrap_up":
            wrap_up_reminders += 1
        elif kind == "agent.note_delivered":
            directed_notes_delivered += int(data.get("count", 0) or 0)
        elif kind == "task.execution_plan":
            identity, plan = event.get("task_id"), data["plan"]
            previous = plans.get(identity)
            if not previous or plan["version"] > previous["version"]:
                if previous and [step["id"] for step in previous["steps"]] != [step["id"] for step in plan["steps"]]:
                    plan_adjustments += 1
                plans[identity] = plan
        if kind == "producer.handoff_review" and data.get("status") == "advice" and data.get("findings"):
            sources = ["producer"]
        elif kind == "peer_review.report" and data.get("issues"):
            sources = ["peer_review"]
        elif kind == "task.status" and data.get("termination_reason") != "experience_gate":
            # The experience gate copies the playtester's issues into QA without running QA.
            sources = [name for name in ("qa", "experience") if (data.get(name) or {}).get("issues")]
        else:
            continue
        for source in sources:
            if source not in first_reports:
                seconds = (datetime.fromisoformat(event["ts"]) - created).total_seconds()
                first_reports[source] = dict(seconds=round(seconds, 3), task_id=event.get("task_id") or data.get("task_id"))
    rework = [t["id"] for t in run["tasks"] if t.get("started_at") and t["status"] != "skipped"
              and (t.get("recovery_round") or "").startswith(("fix:", "replan:"))
              and t["role"] not in {"qa", "playtester", "producer"} and not t.get("peer_review")]
    reviews = run.get("handoff_reviews", [])
    costs = [r.get("tokens") for r in reviews]
    stage_calls, stage_sessions = defaultdict(list), defaultdict(set)
    for session, calls in run.get("session_model_calls", {}).items():
        for call in calls:
            role = call.get("role") or session
            stage_calls[role].append(call)
            stage_sessions[role].add(session)
    stages = {role: dict(sessions=len(stage_sessions[role]), requests=len(records), **{
            key: sum(c[key] for c in records) if all(type(c.get(key)) is int and c[key] >= 0 for c in records) else None
            for key in ("prompt_tokens", "completion_tokens")})
        for role, records in stage_calls.items()}
    metrics = playtest_rework(run["tasks"]) if run.get("mode") == "agent" else {}
    shadow = run.get("memory_evaluation")
    metrics["task_steps"] = task_steps(run["tasks"])
    metrics["status_queries"] = tools["inspect_run_status"]
    metrics["memory_shadow_runs"] = int(has_sample(shadow))
    metrics["memory_selection_changes"] = int(has_sample(shadow) and shadow["changed_set"])
    goal_reviews = [(task.get("diagnostics") or {}).get("goal_review") or {} for task in run["tasks"]]
    turns = [row["mind_turn"] for records in stage_calls.values() for row in records
             if (row.get("mind_turn") or {}).get("phase") == "delivery"]
    metrics["mind_handoffs"] = int(bool(turns))
    metrics["mind_index_runs"] = int(any(turn.get("index") for turn in turns))
    metrics["mind_read_requests"] = sum(turn.get("read_only") is True for turn in turns)
    metrics["mind_initial_reads"] = sum(bool(turn.get("before_first_edit") and turn.get("read_only")) for turn in turns)
    metrics["goal_review_eligible"] = int(goal_review.eligible(run))
    metrics["goal_review_calls"] = sum(call.get("purpose") == "goal_review" for calls in stage_calls.values() for call in calls)
    metrics["goal_repairs"] = sum(review.get("repairs", 0) for review in goal_reviews)
    metrics["goal_no_progress_stops"] = sum(review.get("stop_reason") == "no_progress" for review in goal_reviews)
    if (run.get("runtime_settings") or {}).get("execution_plan"):
        metrics["execution_plan_adjustments"] = plan_adjustments
    return dict(**metrics, play_game_calls=tools["play_game"], review_playtest_calls=tools["review_playtest"],
                mcp_discovery_rounds=sum(record.get("mcp_discovery_round") is True for records in stage_calls.values() for record in records),
                mcp_list_output_chars=mcp_output_chars, mcp_call_attempts=tools["mcp_call_tool"], mcp_call_errors=mcp_call_errors,
                tool_outputs_saved=outputs_saved, tool_output_synopses=output_synopses,
                read_tool_output_calls=tools["read_tool_output"],
                history_search_calls=tools["history_search"], history_read_calls=tools["history_read"],
                task_note_calls=tools["task_note"], history_sources=history_sources, history_index_errors=history_index_errors,
                playtest_executions=browser_runs, regression_reuses=regression_sources["previous_task"],
                regression_sources=dict(regression_sources), stage_usage=stages, wrap_up_reminders=wrap_up_reminders,
                directed_notes_sent=sum(bool(item.get("mentions")) for item in run.get("notes", [])),
                directed_notes_delivered=directed_notes_delivered,
                handoff_metrics=dict(first_reports=first_reports, review_count=len(reviews),
                    rework_tasks=len(rework), rework_task_ids=rework,
                    advisory_tokens=sum(costs) if all(type(cost) is int and cost >= 0 for cost in costs) else None))


def _rollup(rows):
    modifications = [r for r in rows if r["kind"] != "create" and r.get("regression", {}).get("eligible_checks")]
    costs = [r.get("estimated_cost") for r in rows]
    usage_rows = [r for r in rows if r.get("usage_complete") and isinstance(r.get("usage"), dict)]
    prompt_tokens = sum(r["usage"].get("prompt_tokens", 0) for r in usage_rows) if len(usage_rows) == len(rows) and rows else None
    completion_tokens = sum(r["usage"].get("completion_tokens", 0) for r in usage_rows) if len(usage_rows) == len(rows) and rows else None
    total_tokens = (prompt_tokens + completion_tokens) if prompt_tokens is not None and completion_tokens is not None else None
    recovery = {name: sum(r[name] for r in rows) if rows and all(type(r.get(name)) is int and r[name] >= 0 for r in rows)
                else None for name in ("repair_rounds", "replans", "repeated_failures", "session_resumes",
                                       "session_model_switches", "directed_notes_sent", "directed_notes_delivered",
                                       "agent_sessions", "task_steps", "status_queries", "memory_shadow_runs", "memory_selection_changes",
                                       "play_game_calls", "review_playtest_calls", "playtest_executions", "regression_reuses",
                                       "goal_review_eligible", "goal_review_calls", "goal_repairs", "goal_no_progress_stops",
                                       "mind_handoffs", "mind_index_runs", "mind_read_requests", "mind_initial_reads",
                                       "tool_outputs_saved", "tool_output_synopses", "read_tool_output_calls",
                                       "mcp_discovery_rounds", "mcp_list_output_chars", "mcp_call_attempts", "mcp_call_errors",
                                       "history_search_calls", "history_read_calls", "task_note_calls", "history_sources", "history_index_errors",
                                       "wrap_up_reminders", "discovery_rounds", "first_input_tokens", "segments_passed",
                                       "playtest_rework", "playtest_pending_retests", "execution_plan_adjustments")}
    # 服务商未逐次报告缓存命中时保持未知，不把缺失当作零命中。
    cached = (sum(r["cached_prompt_tokens"] for r in rows) if prompt_tokens is not None
              and all(type(r.get("cached_prompt_tokens")) is int for r in rows) else None)
    recovery.update(cached_prompt_tokens=cached, uncached_prompt_tokens=prompt_tokens - cached if cached is not None else None)
    stage_usage = {}
    for role in {role for row in rows for role in (row.get("stage_usage") or {})}:
        calls = [row["stage_usage"][role] for row in rows if role in (row.get("stage_usage") or {})]
        stage_usage[role] = dict(requests=sum(call["requests"] for call in calls),
            sessions=sum(call["sessions"] for call in calls), **{
                key: sum(call[key] for call in calls) if all(type(call.get(key)) is int for call in calls) else None
                for key in ("prompt_tokens", "completion_tokens")})
    oracle_missing = sum(r.get("error_type") == "OracleUnavailable" or (r.get("after") or {}).get("evaluated") is False
                         for r in rows)
    return {"attempts": len(rows), "successes": sum(bool(r.get("success")) for r in rows),
            "oracle_unavailable": oracle_missing,
            "success_rate": sum(bool(r.get("success")) for r in rows) / len(rows) if rows and not oracle_missing else None,
            "modification_attempts_with_baseline": len(modifications),
            "regression_rate": sum(bool(r["regression"]["regressed_checks"]) for r in modifications) / len(modifications)
            if modifications and not oracle_missing else None,
            "human_interventions": sum(r.get("human_interventions", 0) for r in rows),
            "stage_usage": stage_usage if rows and all(isinstance(r.get("stage_usage"), dict) for r in rows) else None,
            "model_requests": sum(r.get("model_requests", 0) for r in rows),
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": total_tokens,
            "knowledge_reads": sum(r.get("knowledge_reads_count", 0) for r in rows),
            "knowledge_read_chars": sum(r.get("knowledge_read_chars", 0) for r in rows),
            "elapsed_seconds": round(sum(r.get("elapsed_seconds", 0) for r in rows), 3),
            "estimated_cost": round(sum(costs), 8) if costs and all(c is not None for c in costs) else None,
            "cost_coverage": sum(c is not None for c in costs), **recovery}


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


async def run_case(case, spec, output, browser, config, args, knowledge_mode="off", *, skill=None, on_model_call=None, on_model_start=None,
                   harness=None, agent_overrides=None, game_wiki_revision=None, controlled_provider=None,
                   observe_request=None, live_provider=None):
    started = time.monotonic()
    engine = spec.get("engine", "web")
    godot = engine == "godot"
    if godot:
        from . import godot_skill_benchmark
    meter = model = MeteredModel(config, args.max_requests, on_call=on_model_call, on_start=on_model_start)
    if controlled_provider is not None or live_provider is not None:
        meter.client = controlled_provider if controlled_provider is not None else live_provider
    meter.observe_request = observe_request
    cassette = getattr(args, "cassette_path", None)
    if cassette:
        model = CassetteModel(model, cassette, mode=getattr(args, "cassette_mode", "replay"),
                              default_model=config.get("model", ""), bindings={"output": output.resolve()})
    svc = Services.create(output / "home", model=model, harness_snapshot=harness)
    module_trace = None
    if case["id"] == "extend-input-module":
        from .benchmark_wasd import WasdTrace
        module_trace = WasdTrace(svc.storage, output / "edit-trace")
        svc.bus = module_trace
    # Credentials stay in memory; the isolated settings file contains no model key.
    task_models = {key: getattr(args, key + "_model", "") or "" for key in ("routing", "focused", "complex")}
    model_options = {key: config[key] for key in ("temperature", "max_tokens", "truncation_max_tokens",
                                                  "reasoning_effort", "explicit_cache", "model_limits") if key in config}
    if config.get("base_url"):
        prices = {}
        if args.input_price is not None and args.output_price is not None:
            prices[config["model"]] = dict(input=args.input_price, output=args.output_price,
                                           cache_read=getattr(args, "cached_input_price", None))
        for name, rates in getattr(args, "model_prices", {}).items():
            prices[name] = {**prices.get(name, {}), **rates}
        model_options["model_prices"] = [
            dict(model=name, base_url=config["base_url"], currency=args.currency, source="benchmark arguments", **rates)
            for name, rates in prices.items()]
    svc.settings.update({"llm": {**model_options, **({"base_url": config["base_url"]} if config.get("base_url") else {}),
                         "model": config["model"], "vision_model": config["model"], "task_models": task_models},
                         "concurrency": {"tasks": 1, "llm": 1},
                         "engines": {"godot_path" if godot else "browser_path": browser}, "agent": {"max_steps": 20,
                         "max_run_tokens": getattr(args, "max_run_tokens", 0), **(agent_overrides or {})}})
    svc.reload()
    team = Team(svc)
    replayed = getattr(args, "cassette_mode", "") == "replay"
    record = {"case": case["id"], "kind": case["kind"], "engine": engine,
              "mode": "controlled" if controlled_provider is not None else "live", "knowledge_mode": knowledge_mode,
              "game_wiki_enabled": game_wiki_revision is not None, "game_wiki_revision": game_wiki_revision,
              "execution_mode": getattr(args, "execution_mode", "team"), "task_models": task_models,
              "quality": getattr(args, "quality", "medium"),
              "creation_stage": getattr(args, "creation_stage", None),
              "generation_options": getattr(args, "generation_options", None),
              "production_route": getattr(args, "production_route", None) or "auto",
              "agent_overrides": dict(agent_overrides or {}), "success": False, "model": config["model"], "currency": args.currency, "human_interventions": 0,
              "knowledge_reads_count": 0, "knowledge_read_chars": 0, "replayed": replayed,
              "cassette": ({"mode": getattr(args, "cassette_mode", "replay"), "path": str(cassette)}
                           if cassette else None),
              "prices_per_million": {"input": args.input_price, "output": args.output_price,
                                     "cached_input": getattr(args, "cached_input_price", None)}}
    required = list(case.get("required_knowledge", []))
    record["task_input"] = dict(required_knowledge=required,
        missing_knowledge=required if knowledge_mode == "off" else [], complete=not required or knowledge_mode == "on")
    record.update(conditions_sha=harness_digest(conditions(config, args)), suite_sha=spec["sha256"])
    before = None
    try:
        source_directory = ""
        if engine == "web" and case["seed"]:
            seed_root = output / "game"
            seed_game(seed_root, case["seed"])
            source_directory = str(seed_root.resolve())
        project = svc.storage.create_project(case["id"], engine, "2d", source_directory=source_directory)
        pid = project["id"]
        if isinstance(model, CassetteModel):
            model.bind("project", pid)
        svc.ensure_scaffold(pid)
        root = svc.storage.game_dir(pid)
        if case["seed"]:
            if godot:
                godot_skill_benchmark.seed(root, case["seed"], spec["seed_source"])
                before = await godot_skill_benchmark.evaluate(browser, root, output / "before", case, spec["oracle_source"])
                failed_checks = {key for key, passed in before["checks"].items() if not passed}
                valid_seed = failed_checks == set(case["expected_seed_failures"])
            else:
                if module_trace is not None:
                    located = svc.settings.get("agent.web_key_source_locations", True)
                    before = await evaluate(browser, root, output / "before", case["acceptance"], source_locations=located)
                    valid_seed = wasd_seed_failures(before)
                else:
                    before_groups = case["acceptance"] if case["seed"] == "portrait-tower" else ["core"]
                    before = await evaluate(browser, root, output / "before", before_groups)
                    valid_seed = expected_seed_result(before, case["seed"])
            record["before"] = before
            if not valid_seed:
                record["error_type"] = "OracleUnavailable" if before.get("evaluated") is False else "InvalidBaseline"
                return record
        record["project_id"] = pid
        record["seeded_knowledge_ids"] = seed_knowledge(svc, pid, spec, knowledge_mode == "on")
        if getattr(args, "memory_fixture", None) == "grid-v1":
            if case["id"] not in GRID_MEMORY_CASES:
                raise ValueError("记忆样本与题目不匹配")
            for kind, text in GRID_MEMORIES:
                svc.storage.memory.add(pid, text, kind)
            record["memory_fixture_sha"] = harness_digest(GRID_MEMORIES)
        record["before_revision"] = svc.storage.game_revision(pid)
        if getattr(args, "compare_web_skill", None):
            # Both arms use the normal built-in selection and prompt path. Only
            # this isolated project's library sees the frozen baseline/candidate.
            svc.library.builtin_skills = [skill if item["id"] == skill["id"] else item
                                          for item in svc.library.builtin_skills]
            installed = skill
        else:
            installed = svc.workspaces.save_skill(pid, SkillInput.model_validate(skill)) if skill else None
        prompt = case["prompt"] + "\n固定验收规格：\n" + case.get("contract", spec["contract"])
        if module_trace is not None:
            scenario, = scenarios("desktop", ["wasd"])
            report = json.loads((output / "before/desktop-wasd/report.json").read_bytes())
            failure = next((check for check in gameplay_checks(report) if not check["passed"]), None)
            if not report["evaluated"] or report["errors"] or not failure:
                record["error_type"] = "InvalidInputReproduction"
                return record
            record["input_failure"] = dict(key=scenario.steps[failure["step"]].key, **failure)
            prompt += "\n已有试玩失败步骤：" + json.dumps(record["input_failure"], ensure_ascii=False)
        route = getattr(args, "production_route", None) or (harness.content.get("web_route") if harness and engine == "web" else None)
        run = team.start(pid, prompt, mode=record["execution_mode"], quality=record["quality"],
                         knowledge_enabled=knowledge_mode == "on", game_wiki_enabled=record["game_wiki_enabled"],
                         game_wiki_revision=game_wiki_revision,
                         role=f"{engine}_engineer" if record["execution_mode"] == "expert" else None,
                         harness_id=harness.id if harness is not None else "default",
                         production_route=route or "auto", generation_options=record["generation_options"],
                         creation_stage=record["creation_stage"])
        if isinstance(model, CassetteModel):
            model.bind("run", run["id"])
        record["run_id"] = run["id"]
        record["effective_production_route"] = run["production_route"]
        for field in ("game_wiki_enabled", "game_wiki_revision"):
            if run["context"].get(field) != record[field]:
                record["error_type"] = "WikiConditionMismatch"
                return record
        record.update({key: run[key] for key in ("harness_id", "harness_sha", "runtime_sha", "tool_schema_sha",
                                                  "web_runtime_sha", "experiment_config_sha") if key in run})
        generation_started = time.monotonic()
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), args.timeout)
        except TimeoutError:
            await team.cancel(run["id"])
            record["timed_out"] = True
        record["generation_seconds"] = round(time.monotonic() - generation_started, 3)
        record["run_status"] = run["status"]
        if "token_budget" in run:
            record["token_budget"] = copy.deepcopy(run["token_budget"])
        if run.get("pause_reason"):
            record["pause_reason"] = run["pause_reason"]
        progress = segment_progress(run)
        record.update(segments=progress, segments_passed=progress["passed"])
        events = svc.storage.iter_run_events(pid, run["id"])
        if observe_request is not None:
            events = list(events)
        record.update(run_observations(run, events))
        if record.get("memory_fixture_sha"):
            recalled = run.get("context", {}).get("project_memories", [])
            positions = {item: index for index, item in enumerate(GRID_MEMORIES, 1)}
            record["memory_recalled"] = len(recalled)
            record["memory_fixture_selection"] = [positions.get((item.get("kind"), item.get("text"))) for item in recalled]
        if observe_request is not None:
            record["harness_hooks"] = sorted({event["data"]["hook_id"] for event in events
                                              if event["type"] == "harness.hook"})
        record["discovery_rounds"] = sum(call.get("discovery_round") is True for calls in
                                         run.get("session_model_calls", {}).values() for call in calls)
        failures = refresh_failures(run)
        record.update(repair_rounds=run.get("recovery", {}).get("fixes", 0),
                      replans=run.get("recovery", {}).get("replans", 0),
                      session_resumes=run.get("recovery", {}).get("session_resumes", 0),
                      session_model_switches=run.get("recovery", {}).get("session_model_switches", 0),
                      agent_sessions=len(run.get("session_model_calls", {})),
                      repeated_failures=failures["repeated_across_rounds"])
        reviews = [task for task in run["tasks"] if task.get("peer_review")]
        record["peer_review"] = dict(tasks=len(reviews), reported=sum(bool(task.get("peer_review_report")) for task in reviews),
            findings=sum(len(task.get("peer_review_report", {}).get("issues", [])) for task in reviews),
            omitted=run.get("peer_review_omitted", []))
        if installed:
            record["skill_requests"] = [
                dict(session_id=session, role=call["role"], **item)
                for session, calls in run.get("session_model_calls", {}).items() for call in calls
                if call.get("status") == "completed" for item in call.get("skill_inputs", [])
                if item["skill_id"] == installed["id"] and item["version"] == installed["version"]]
            record["skill_used"] = bool(record["skill_requests"])
        record["routing"] = run.get("routing")
        record["human_interventions"] = len(run.get("steering", []))
        reads = run.get("knowledge_reads", [])
        record["game_wiki_searches"] = run.get("game_wiki_searches", [])
        record["knowledge_reads_count"] = len(reads)
        record["knowledge_read_chars"] = sum(item.get("chars", 0) for item in reads)
        record["context_knowledge_count"] = len(run.get("context", {}).get("knowledge", []))
        record["context_catalog_count"] = len(run.get("context", {}).get("knowledge_catalog", []))
        record["context_index_count"] = len(run.get("context", {}).get("knowledge_index", []))
        record["after_revision"] = svc.storage.game_revision(pid)
        static = await svc.engine_for(project).validate(root)
        after = (await godot_skill_benchmark.evaluate(browser, root, output / "after", case, spec["oracle_source"]) if godot
                 else await evaluate(browser, root, output / "after", case["acceptance"]))
        if after.get("evaluated") is False:
            record["error_type"] = "OracleUnavailable"
        else:
            record["regression"] = regression(before, after)
        if module_trace is not None:
            record["input_repair"] = await module_trace.score(browser, case["acceptance"])
            regress = record.get("regression")
            record["input_repair"]["retained_assertions"] = (
                regress["eligible_checks"] - len(regress["regressed_checks"]) if regress else None)
        record.update(before=before, after=after, static=static.public())
        record["success"] = None if record.get("error_type") == "OracleUnavailable" else (
            run["status"] == "completed" and static.ok and after["passed"])
        save(output / "run.json", run)
    except Exception as error:
        # Provider diagnostics can contain secrets; keep only the failure class in public reports.
        record["error_type"] = type(error).__name__
    finally:
        await team.shutdown()
        await asyncio.to_thread(svc.preview.close)
        models, cost = model.costs(args.input_price, args.output_price, getattr(args, "model_prices", None))
        if getattr(args, "cached_input_price", None) is not None and not replayed:
            models, cost = meter.costs(args.input_price, args.output_price, getattr(args, "model_prices", None),
                                       cached_input_price=args.cached_input_price)
        completed = [row for row in meter.call_records if row["status"] == "completed"]
        record["cached_prompt_tokens"] = (sum(row["cached_tokens"] for row in completed) if model.usage_complete
                                          and all(type(row.get("cached_tokens")) is int for row in completed) else None)
        record.update(elapsed_seconds=round(time.monotonic() - started, 3), model_requests=model.calls,
                      request_limit_hit=meter.request_limit_hit,
                      model_responses=model.responses, usage=model.usage, usage_complete=model.usage_complete,
                      models=models, estimated_cost=cost, model_calls=meter.call_records)
        if "input_repair" in record:
            record["input_repair"]["total_tokens"] = sum(model.usage.values()) if model.usage_complete else None
        first_request = next((call for call in meter.call_records if call["request_number"] == 1), {})
        record["first_input_tokens"] = first_request.get("prompt_tokens")
        save(output / "result.json", record)
    return record


def markdown(report):
    summary = report["summary"]
    status = report.get("status", "completed")
    success_rate = summary["success_rate"] if status == "completed" and summary["success_rate"] is not None else "未知/未完成"
    cassette = report.get("cassette")
    mode = f"{report['mode']}（cassette {cassette['mode']}）" if cassette else report['mode']
    lines = ["# Web 真实任务基准", "", f"套件：`{report['suite']['id']}`，摘要：`{report['suite']['sha256']}`。", "",
             f"模式：{mode}（知识设置：{report.get('knowledge', 'off')}）；状态：{status}。已记录真实任务次数：{summary['attempts']}；成功率：{success_rate}。"
             + (" cassette 回放不计入真实任务汇总。" if cassette and cassette.get("mode") == "replay" else ""),
             "", "结果要求运行完成、静态校验与独立浏览器断言全部通过；运行状态与浏览器断言分列，"
             "预算暂停等未完成的运行即使工程已修好也记为 False。",
             "", "| 任务 | 组别 | 类型 | 知识 | 模式 | 结果 | 运行状态 | 浏览器断言 | 耗时（秒） | 模型请求 | 任务步数 | 总 Token | 知识查阅 | 估算费用 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in report["records"]:
        usage = r.get("usage") or {}
        total_tok = (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)) if r.get("usage_complete") else "—"
        run_status = r.get("run_status") or "—"
        if r.get("pause_reason"):
            run_status += f"（{r['pause_reason']}）"
        after = r.get("after") or {}
        checks = after.get("checks") or {}
        browser = (f"{'通过' if after.get('passed') else '未通过'} {sum(map(bool, checks.values()))}/{len(checks)}"
                   if "passed" in after else "—")
        outcome = r.get("success", r.get("expected_result_verified", False))
        if r.get("error_type") == "OracleUnavailable":
            browser = outcome = "未测得"
        lines.append(f"| {r['case']} | {r.get('arm', '—')} | {r['kind']} | {r.get('knowledge_mode', '—')} | {r['mode']} | "
                     f"{outcome} | {run_status} | {browser} | "
                     f"{r.get('elapsed_seconds', '—')} | "
                     f"{r.get('model_requests', 0)} | {r['task_steps'] if r.get('task_steps') is not None else '—'} | "
                     f"{total_tok} | {r.get('knowledge_reads_count', 0)} | {r.get('estimated_cost', '未知')} |")
    if any(row.get("game_wiki_enabled") for row in report["records"]):
        lines += ["", "## 云端 Wiki 查询记录", "",
                  "| 任务 | 组别 | 重复 | 冻结提交 | 已返回查询数 | 返回的来源条数 |",
                  "| --- | --- | ---: | --- | ---: | ---: |"]
        for row in report["records"]:
            searches = row.get("game_wiki_searches")
            revision = row.get("game_wiki_revision") or ("未知" if row.get("game_wiki_enabled") else "关闭")
            lines.append(f"| {row['case']} | {row.get('arm', '—')} | {row.get('repetition', '—')} | {revision} | "
                         f"{len(searches) if searches is not None else '—'} | "
                         f"{sum(len(s['sources']) for s in searches) if searches is not None else '—'} |")
    input_runs = [row for row in report["records"] if "input_repair" in row]
    if input_runs:
        lines += ["", "## WASD 模块修复", "",
                  "| 组别 | 首次通过的修改序号 | 此前成功读取的文件数 | 整轮 Token | 保留的既有断言 |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for row in input_runs:
            metrics = row["input_repair"]
            values = [metrics.get(key) for key in ("first_correct_edit", "distinct_files_read", "total_tokens")]
            retained = metrics.get("retained_assertions")
            eligible = (row.get("regression") or {}).get("eligible_checks")
            values.append(f"{retained}/{eligible}" if retained is not None else None)
            lines.append("| " + " | ".join([row.get("arm", "单组"), *(
                "未知" if value is None else str(value) for value in values)]) + " |")
    detailed = [row for row in report["records"] if (row.get("after") or {}).get("metrics_version") == 2]
    if detailed:
        lines += ["", "## 浏览器场景明细", "",
                  "运行错误只统计浏览器、脚本及资源错误；行为断言失败不再重复记为运行错误。"
                  "缺少观测的断言列为未验证，仍不能通过验收。场景总结果单独统计。",
                  "", "| 任务 | 组别 | 场景通过 | 运行错误 | 行为断言失败 | 未验证断言 |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"]
        for row in detailed:
            scenes = row["after"]["scenarios"]
            errors = (sum(scene["runtime_errors"] for scene in scenes)
                      if all(type(scene.get("runtime_errors")) is int for scene in scenes) else "未知")
            lines.append(f"| {row['case']} | {row.get('arm', '—')} | "
                         f"{sum(bool(scene['ok']) for scene in scenes)}/{len(scenes)} | {errors} | "
                         f"{sum(len(scene['failed_assertions']) for scene in scenes)} | "
                         f"{sum(len(scene['unverified_assertions']) for scene in scenes)} |")
    missing_inputs = [row for row in report["records"] if row.get("task_input", {}).get("missing_knowledge")]
    if missing_inputs:
        lines += ["", "以下任务未提供必需规范，属于缺少资料的知识消融，不能用于其他策略的完整输入对照：", ""]
        for row in missing_inputs:
            lines.append(f"- {row['case']} / {row.get('arm', row.get('knowledge_mode', '—'))}："
                         + "、".join(row["task_input"]["missing_knowledge"]))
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
    if report.get("harnesses"):
        lines += ["", "## Harness 配置", ""]
        for arm, item in report["harnesses"].items():
            lines.append(f"- {arm}: `{item['harness_id']}`，SHA-256 `{item['harness_sha']}`")
    if (cond := report.get("conditions")) and "cloud_wiki" in cond:
        lines += ["", f"云端 Wiki 设置为 {cond['cloud_wiki']}，索引提交为 {cond.get('game_wiki_revision') or '—'}。"]
    if report.get("wiki_comparison") is not None:
        lines += harness_markdown(report["wiki_comparison"], "云端 Wiki").splitlines()
    if report.get("harness_comparison") is not None:
        lines += harness_markdown(report["harness_comparison"]).splitlines()
    if report.get("skill_comparison") is not None:
        lines += harness_markdown(report["skill_comparison"], "网页小游戏 Skill").splitlines()
    if report.get("settings_comparison") is not None:
        lines += ["", "候选组运行开关：`" + json.dumps(report["agent_settings_arms"]["candidate"], ensure_ascii=False) + "`"]
        lines += harness_markdown(report["settings_comparison"], "运行开关").splitlines()
    lines += ["", "self-check 仅验证固定夹具和浏览器判定器，不计入真实模型成功率。费用缺失保持未知，不按零计算。",
              "状态断言结合真实输入、可见文本与截图；本套件不测量真人趣味性、复杂项目能力或竞品排名。",
              "人工介入统计仅覆盖本执行器记录的补充指令；该入口无人值守，不接受外部修改工程。"]
    return "\n".join(lines) + "\n"


def wasd_seed_failures(result):
    if (not isinstance(result, dict) or result.get("evaluated") is not True or result.get("passed") is not False
            or not isinstance(result.get("checks"), dict) or not isinstance(result.get("scenarios"), list)):
        return False
    failed = {key for key, passed in result["checks"].items() if not passed}
    return ({"desktop/wasd/right", "desktop/wasd/down"} <= failed
            and all(isinstance(key, str) and key.startswith("desktop/wasd/") for key in failed)
            and all(isinstance(scene, dict) and scene.get("runtime_ok") is True
                    and not scene.get("unverified_assertions") for scene in result["scenarios"]))


def expected_seed_result(result, broken):
    if result.get("evaluated") is False or not result.get("checks") or any(scene.get("unverified_assertions") for scene in result.get("scenarios", [])):
        return False
    failed = [key for key, passed in result["checks"].items() if not passed]
    if broken == "portrait-tower":
        return set(failed) == {"mobile/tower-save/layout", *(
            f"{device}/tower-save/{label}" for device in ("desktop", "mobile")
            for label in ("reload-wave", "reload-coins", "reload-west", "reload-east", "visible-progress"))}
    if broken == "broken-mobile-layout":
        return set(failed) == {"mobile/core/layout", "mobile/core/touch-targets"}
    if broken is not True and broken != "broken-restart":
        return bool(result.get("passed")) and not failed
    return bool(failed) and all(key.endswith(("reset-moves", "reset-after-loss")) for key in failed) and all(
        not result["checks"].get(f"{device}/core/reset-moves", True) for device in ("desktop", "mobile"))


def _oracle_variant(case):
    if "tower-save" in case["acceptance"]:
        return "portrait-tower-oracle"
    if "wasd" in case["acceptance"]:
        return "wasd-oracle"
    if "shield" in case["acceptance"]:
        return "shield-oracle"
    if "pause" in case["acceptance"]:
        return "pause-oracle"
    return case["seed"] or "base"


async def self_check_case(case, browser, folder):
    variant = _oracle_variant(case)
    root = folder / "game"
    seed_game(root, variant)
    result = await evaluate(browser, root, folder / "evidence", case["acceptance"])
    expected_variant = variant if variant == "portrait-tower-oracle" else case["seed"]
    record = dict(case=case["id"], kind=case["kind"], mode="self-check", fixture=variant,
                  expected_result_verified=bool(expected_seed_result(result, expected_variant)), oracle=result,
                  limitation="使用参考夹具验证判定器；未调用模型，不计入任务成功率")
    control_variant = ("portrait-tower" if variant == "portrait-tower-oracle"
                       else "base" if case["seed"] in {"broken-restart", "broken-mobile-layout"}
                       else "modular-input" if "wasd" in case["acceptance"] else None)
    if control_variant:
        control_root = folder / "control/game"
        seed_game(control_root, control_variant)
        control = await evaluate(browser, control_root, folder / "control/evidence", case["acceptance"])
        verified = control["passed"]
        if control_variant == "portrait-tower":
            verified = expected_seed_result(control, control_variant)
        if control_variant == "modular-input":
            verified = wasd_seed_failures(control)
        record["control"] = dict(fixture=control_variant, expected_result_verified=bool(verified), oracle=control)
        record["expected_result_verified"] &= bool(verified)
    return record


async def execute(args, config=None):
    # Neither edits to bundle directories nor caller-side configuration changes
    # may affect later arms of the same experiment.
    args, config = copy.deepcopy(args), copy.deepcopy(config)
    spec = suite()
    cases = validate_task_inputs(spec, args)
    snapshots, validations = freeze(args)
    skill_methods = None
    if baseline_path := getattr(args, "compare_web_skill", None):
        builtin = next(item for item in BUILTIN_SKILLS if item["id"] == "web-game")
        method = SkillInput(name=builtin["name"], description=builtin["description"], roles=builtin["roles"],
                            engines=builtin["engines"], instructions=builtin["instructions"], activation="always")
        candidate = method.model_dump(exclude={"expected_version"})
        baseline = SkillInput(**{**candidate, "instructions": Path(baseline_path).read_text("utf-8-sig")})
        candidate_version = builtin["version"]
        if proposed := getattr(args, "candidate_web_skill", None):
            draft = SkillInput(**{**candidate, "instructions": Path(proposed).read_text("utf-8-sig")})
            candidate = draft.model_dump(exclude={"expected_version"})
            candidate_version += 1
        skill_methods = {"baseline": dict(baseline.model_dump(exclude={"expected_version"}), id=builtin["id"],
                                          version=getattr(args, "baseline_skill_version", None) or 1),
                         "candidate": dict(candidate, id=builtin["id"], version=candidate_version)}
        snapshots["candidate"] = snapshots["baseline"]
        validations["candidate"] = validations["baseline"]
    settings_arms = None
    if overrides := getattr(args, "compare_agent_settings", None):
        # 两组共用同一份冻结的 Harness，只有候选组覆盖所列的运行开关。
        settings_arms = {"baseline": {}, "candidate": dict(overrides)}
        snapshots["candidate"] = snapshots["baseline"]
        validations["candidate"] = validations["baseline"]
    if getattr(args, "aa", False):
        # AA: both arms run the same frozen configuration to measure repeat-execution spread.
        snapshots["candidate"] = snapshots["baseline"]
        validations["candidate"] = validations["baseline"]
    wiki_mode = getattr(args, "cloud_wiki", "off")
    if wiki_mode != "off" and not getattr(args, "game_wiki_revision", None):
        try:
            args.game_wiki_revision = await asyncio.to_thread(game_wiki.resolve_revision)
        except RuntimeError as error:
            raise ValueError("无法固定云端 Wiki 版本，本轮基准未启动。") from error
    wiki_revision = getattr(args, "game_wiki_revision", None)
    if wiki_mode == "compare":
        snapshots["candidate"] = snapshots["baseline"]
        validations["candidate"] = validations["baseline"]
    wiki_revisions = {arm: wiki_revision if wiki_mode == "on" or (wiki_mode == "compare" and arm == "candidate") else None
                      for arm in snapshots}
    comparing = "candidate" in snapshots
    knowledge_setting = getattr(args, "knowledge", "off") or "off"
    modes = KNOWLEDGE_MODES if knowledge_setting == "compare" and args.mode == "live" else (
        ("on",) if knowledge_setting == "on" else ("off",))
    runtime = provenance()
    frozen_conditions = conditions(config, args) if config else None
    condition_sha = harness_digest(frozen_conditions) if config else None
    reference = getattr(args, "aa_reference", None)
    if reference:
        baseline_condition_sha = condition_sha
        if settings_arms and frozen_conditions is not None:
            # The AA runs share the baseline settings. Trial records keep the full A/B identity.
            baseline_condition_sha = harness_digest(dict(frozen_conditions, agent_settings_comparison=settings_arms["baseline"]))
        actual = dict(conditions_sha=baseline_condition_sha, suite_sha=spec["sha256"], runtime=runtime,
                      harness_sha=snapshots["baseline"].sha256, cases=sorted(case["id"] for case in cases))
        if any(reference[key] != value for key, value in actual.items()):
            raise ValueError("AA 报告的基线、运行指纹、模型、预算、执行方式或所选题目与本次不同，波动阈值不适用")
    output = Path(args.output).resolve()
    benchmark_snapshot.prepare_output(output)
    harnesses = {}
    for arm, snapshot in snapshots.items():
        snapshot_file, validation_file = f"harnesses/{arm}.json", f"harnesses/{arm}-validation.json"
        save(output / snapshot_file, snapshot.to_dict())
        save(output / validation_file, validations[arm])
        harnesses[arm] = dict(harness_id=snapshot.id, harness_sha=snapshot.sha256,
                              snapshot_file=snapshot_file, validation_file=validation_file)
    expected = [dict(case=case["id"], kind=case["kind"], knowledge_mode=modes[0], repetition=rep, arm=arm,
                     memory_fixture_sha=(frozen_conditions or {}).get("memory_fixture_sha"),
                     game_wiki_enabled=wiki_revisions[arm] is not None, game_wiki_revision=wiki_revisions[arm])
                for rep in range(1, args.repeat + 1) for case in cases for arm in snapshots] if comparing else []
    report = {"schema_version": 3, "status": "running", "mode": args.mode, "knowledge": knowledge_setting, "suite": spec,
              **benchmark_snapshot.provenance(output),
              "harnesses": harnesses, "runtime": runtime, "expected": expected, "execution_order": [],
              "aa": bool(getattr(args, "aa", False)),
              "conditions": frozen_conditions, "conditions_sha": condition_sha,
              "execution_mode": getattr(args, "execution_mode", "team"),
              "task_models": {key: getattr(args, key + "_model", "") or "" for key in ("routing", "focused", "complex")},
              "cassette": ({"mode": getattr(args, "cassette_mode", "replay"),
                            "path": str(getattr(args, "cassette_path", ""))}
                           if getattr(args, "cassette_path", None) else None),
              "environment": {"python": platform.python_version(), "system": platform.system(), "browser": Path(args.browser).name},
              "limits": {"requests_per_case": args.max_requests, "seconds_per_case": args.timeout,
                         "tokens_per_run": getattr(args, "max_run_tokens", 0)},
              "records": [], "summary": summarize([])}
    if skill_methods:
        report["skill_methods"] = skill_methods
    if settings_arms:
        report["agent_settings_arms"] = settings_arms

    def checkpoint():
        report["summary"] = summarize(report["records"])
        if skill_methods:
            report["skill_comparison"] = comparison(report["records"], expected, harnesses, condition_sha, runtime,
                                                    spec["sha256"], skill_methods=skill_methods)
        elif settings_arms:
            report["settings_comparison"] = comparison(report["records"], expected, harnesses, condition_sha, runtime,
                                                       spec["sha256"], settings_arms=settings_arms,
                                                       limits=frozen_conditions, aa_reference=reference)
        elif wiki_mode == "compare":
            report["wiki_comparison"] = comparison(report["records"], expected, harnesses, condition_sha, runtime, spec["sha256"],
                                                  wiki_comparison=True)
        elif comparing:
            report["harness_comparison"] = comparison(report["records"], expected, harnesses, condition_sha, runtime,
                                                      spec["sha256"], limits=frozen_conditions, aa_reference=reference)
        save(output / "report.json", report)
        _atomic_write(output / "report.md", markdown(report).encode("utf-8"))

    checkpoint()
    try:
        for repetition in range(args.repeat):
            for case_index, case in enumerate(cases):
                for k_mode in modes:
                    # Each case crosses over between repetitions, even for an even-sized suite.
                    arms = execution_order(case_index + repetition) if comparing else (list(snapshots) or ["self-check"])
                    for arm in arms:
                        suffix = f"-knowledge-{k_mode}" if len(modes) > 1 else ""
                        if comparing:
                            suffix += f"-{arm}"
                        folder = output / f"{case['id']}{suffix}-{repetition + 1}"
                        folder.mkdir()
                        report["execution_order"].append(dict(case=case["id"], repetition=repetition + 1,
                                                              knowledge_mode=k_mode, arm=arm))
                        checkpoint()
                        if args.mode == "self-check":
                            record = await self_check_case(case, args.browser, folder)
                        else:
                            record = await run_case(case, spec, folder, args.browser, copy.deepcopy(config), args,
                                                    knowledge_mode=k_mode, harness=snapshots[arm],
                                                    game_wiki_revision=wiki_revisions[arm],
                                                    **({"skill": skill_methods[arm]} if skill_methods else {}),
                                                    **({"agent_overrides": settings_arms[arm]} if settings_arms else {}))
                        record.update(repetition=repetition + 1, arm=arm)
                        save(folder / "result.json", record)
                        report["records"].append(record)
                        checkpoint()
        report["status"] = "completed"
    except BaseException as error:
        report.update(status="interrupted", error_type=type(error).__name__)
        raise
    finally:
        checkpoint()
    return report
