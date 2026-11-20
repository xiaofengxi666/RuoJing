"""Creator-pinned play scenarios and the fresh evidence required by each run."""
import json

from .capabilities import BROWSER_ENGINES
from .history import evidence_revision
from .operations import OperationError
from .playtesting import PlayScenario, is_controlled_visual, scenario_key
from .storage import FileConflictError, _write_json, new_id, safe_join

MAX_BASELINES = 6


class ProjectBaselines:
    def __init__(self, storage):
        self.storage = storage

    def path(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "playtest-baselines.json")

    def list(self, pid):
        path = self.path(pid)
        items = json.loads(path.read_text("utf-8")) if path.exists() else []
        if not isinstance(items, list) or len(items) > MAX_BASELINES:
            raise ValueError("项目回归基线记录无效")
        return items

    def save(self, pid, version_id, evidence_id, *, replace_id=None, expected_revision=None):
        with self.storage._lock:
            engine = self.storage.get_project(pid)["engine"]
            if engine not in BROWSER_ENGINES:
                raise ValueError("项目回归基线仅支持 Web 和 DSL 的 Web 导出")
            items = self.list(pid)
            previous = None
            if replace_id is not None:
                previous = next((item for item in items if item["id"] == replace_id), None)
                if previous is None:
                    raise KeyError(replace_id)
                if previous["revision"] != expected_revision:
                    raise FileConflictError("基线已被修改，请刷新后重新选择")
            version = self.storage.history.get(pid, version_id)
            entry = next((entry for task in version["evidence"]["tasks"]
                          for entry in [*(task.get("experience") or {}).get("evidence", []), *task.get("playtests", [])]
                          if entry["id"] == evidence_id), None)
            if entry is None:
                raise KeyError(evidence_id)
            if entry.get("ok") is not True or entry.get("revision") != evidence_revision(version):
                raise ValueError("只能使用选定版本实际通过的试玩记录")
            scenario = PlayScenario.model_validate(entry.get("scenario"))
            if engine == "dsl":
                from .web_artifact import DSL_ENTRY
                if scenario.entry not in {"index.html", DSL_ENTRY}:
                    raise ValueError("DSL 基线只接受导出的 Web 游戏入口")
            inputs = {"touch"} if scenario.device == "mobile" else {"key", "click"}
            expectations = [step.expect for step in scenario.steps if step.expect]
            checks = entry.get("checks", [])
            if (is_controlled_visual(entry) or not inputs.intersection(entry.get("input_actions", []))
                    or not expectations or len(checks) != len(expectations) or not all(check.get("passed") is True for check in checks)):
                raise ValueError("基线需要真实输入和成功的玩法断言，不能使用预设画面或仅有截图的记录")
            for expectation in expectations:
                expectation.criterion_id = None
            definition = scenario.model_dump()
            key = scenario_key(definition)
            for item in items:
                if scenario_key(item["scenario"]) == key:
                    if previous is None or item is previous:
                        return item
                    raise FileConflictError("已有相同场景的基线，请选择不同记录")
            if previous is None and len(items) >= MAX_BASELINES:
                raise ValueError(f"每个项目最多保留 {MAX_BASELINES} 条基线，请明确替换已有基线")
            item = dict(id=replace_id or new_id("base"), revision=previous["revision"] + 1 if previous else 1,
                        version_id=version_id, evidence_id=evidence_id, source_revision=entry["revision"], scenario=definition)
            if previous is None:
                items.append(item)
            else:
                items[items.index(previous)] = item
            _write_json(self.path(pid), items)
            return item


def current_result(run, baseline, revision):
    result = run.get("baseline_results", {}).get(baseline["id"], {})
    if (result.get("run_id") == run["id"] and result.get("baseline_revision") == baseline["revision"]
            and result.get("revision") == revision):
        return result
    return {}


def baseline_problems(run, revision, *, failed_only=False):
    problems = []
    for baseline in run.get("project_baselines", []):
        result = current_result(run, baseline, revision)
        identity = result.get("evidence_id")
        if result.get("status") == "passed" and result.get("report_url") and identity and identity != baseline["evidence_id"]:
            continue
        if not failed_only or result.get("status") == "failed":
            problems.append(f'{baseline["scenario"]["name"]}（{baseline["scenario"]["device"]}）：'
                            + (result.get("detail") or "尚无本轮当前版本的重放证据"))
    return problems


async def replay_baseline(ctx, baseline):
    from .runtime.tools import ToolFailure
    from .tools.playtest import record_playtest

    result = dict(run_id=ctx.run_id, baseline_revision=baseline["revision"], revision=ctx.services.storage.game_revision(ctx.project_id))
    try:
        evidence, observation = await record_playtest(ctx, PlayScenario.model_validate(baseline["scenario"]))
    except (OSError, ValueError, ToolFailure, OperationError) as error:
        return {**result, "status": "unverified", "detail": str(error)[:1000]}
    result.update(revision=evidence["revision"], evidence_id=evidence["id"], report_url=evidence["report_url"])
    failures = [f'{check["label"]}：{check["path"]} {check["operator"]} {json.dumps(check["value"], ensure_ascii=False)}，'
                f'实际 {json.dumps(check["actual"], ensure_ascii=False)}' for check in evidence["checks"] if not check["passed"]]
    if not evidence["ok"]:
        status = "failed" if observation is not None or evidence["checks"] else "unverified"
        return {**result, "status": status, "detail": "；".join([*failures, *evidence["errors"]])[:1000] or "试玩未通过"}
    inputs = {"touch"} if evidence["device"] == "mobile" else {"click", "key"}
    if not inputs.intersection(evidence["input_actions"]) or len(evidence["checks"]) != sum(bool(step.get("expect")) for step in baseline["scenario"]["steps"]):
        return {**result, "status": "unverified", "detail": "缺少实际输入或玩法断言"}
    return {**result, "status": "passed", "detail": f'{len(evidence["checks"])} 项玩法断言通过'}
