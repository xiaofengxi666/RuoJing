"""Verification failures must not turn into gameplay regressions at checkpoint time."""
import asyncio
from types import SimpleNamespace

import pytest

from conftest import reply
from ruojing.playtest_evidence import failure_kind
from ruojing.playtesting import PlayScenario
from ruojing.project_baselines import replay_baseline, retry_measurement
from ruojing.runtime.evolution import (_playtest_metrics, classify_agent_transition, evaluate_single_agent_checkpoint,
                                      record_agent_champion_checkpoint)
from ruojing.runtime.review_findings import collect_findings
from ruojing.runtime.team import Team
from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT


def attempt(fault=None, *, revision="v2", seed=42):
    scenario = PlayScenario(name="二次起跳", device="desktop", seed=seed, steps=[
        dict(action="key", key="Space", at_ms=0, label="再次跳跃", expect=dict(area="controls", value="jump"))
    ])
    check = dict(step=0, label="再次跳跃", source="state", area="controls", path="phase", operator="equals",
                 passed=True, previous="standing", actual="jump", value="jump")
    row = dict(name=scenario.name, id="pt_" + (fault or "clean"), revision=revision, report_url="report.json",
               entry="index.html", scenario=scenario.model_dump(), ok=not fault, device=scenario.device,
               checks=[check], errors=[], screenshots=[{}], input_actions=["key"],
               input_timing=[dict(step=0, target_ms=0, actual_ms=1, late_ms=1)])
    if fault in {"late", "gameplay", "blocked"}:
        check.update(passed=False, actual="standing")
        if fault in {"late", "blocked"}:
            row["input_timing"][0].update(actual_ms=178, late_ms=178)
        if fault == "blocked":
            row["blocked_inputs"] = [0]
    elif fault == "browser":
        row.update(checks=[], screenshots=[], errors=["Input.dispatchKeyEvent：试玩浏览器连接中断（连接已关闭）"])
    elif fault == "capture":
        row.update(errors=["定时玩法与截图复测结果不一致"], capture_trial=dict(
            first_difference=0, input_timing=[dict(step=0, target_ms=0, actual_ms=185, late_ms=185)]))
    return row


def checks(revision):
    return {k: dict(ok=True, action=k, revision=revision) for k in ("validate", "run")}


@pytest.mark.parametrize("message", [
    "Page.captureScreenshot：浏览器操作超时", "试玩超时", "试玩浏览器启动失败（等待调试端口超时）；浏览器：Edge。",
])
def test_collection_timeout_never_overrides_a_failed_assertion(message):
    assert failure_kind(dict(attempt("browser"), errors=[message])) == "browser"
    mixed = dict(attempt("gameplay"), errors=[message])
    assert failure_kind(mixed) == "gameplay"
    fact, = collect_findings(checks("v2"), [mixed], [], "v2").ordered()
    assert fact["level"] == "P0" and fact["expected"] == "jump" and fact["actual"] == "standing"
    assert fact["input"]["key"] == "Space" and fact["input"]["actual_ms"] == 1
    assert failure_kind(dict(attempt("browser"), errors=[message, "脚本异常"])) == "gameplay"
    assert failure_kind(dict(attempt("browser"), errors=["页面观测失败：" + message])) == "gameplay"


def metrics(rows, engine=None):
    revision = rows[0]["revision"]
    storage = SimpleNamespace(game_revision=lambda _: revision)
    return evaluate_single_agent_checkpoint(dict(id="run0"), storage, "pid",
                                            state=dict(engine_checks=engine or checks(revision), playtests=rows))


@pytest.mark.parametrize("fault", ["browser", "late", "capture", "gameplay", "blocked"])
def test_measurements_agree_at_review_checkpoint_and_baseline(fault, monkeypatch):
    row = attempt(fault)
    actual = fault in {"gameplay", "blocked"}
    expected = "failed" if actual else "unverified"
    assert failure_kind(row) == ("gameplay" if actual else fault)
    findings = collect_findings(checks("v2"), [row], [], "v2").ordered()
    assert findings[0]["level"] == ("P0" if actual else "unverified")
    previous, current = metrics([attempt(revision="v1")]), metrics([row])
    result = classify_agent_transition(previous, current)
    assert list(current["coverage"]["playtests"].values()) == [expected]
    assert current["playtest_failed_count"] == int(actual)
    assert not current["playtest_ok_count"] and not current["playtest_checks_passed"]
    assert result["critical_regression"] is actual and result["regressed"] is actual
    assert not result["promoted"]
    assert not classify_agent_transition(None, current)["promoted"]

    async def fake_record(*args):
        return row, {"state": {"phase": "standing"}}

    monkeypatch.setattr("ruojing.tools.playtest.record_playtest", fake_record)
    ctx = SimpleNamespace(run_id="run", project_id="pid",
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "v2")))
    replay = asyncio.run(replay_baseline(ctx, dict(scenario=row["scenario"], revision=1)))
    assert replay["status"] == expected


@pytest.mark.parametrize("fault", ["browser", "late", "capture"])
def test_pending_measurement_needs_later_clean_replay_and_never_hides_gameplay(fault):
    pending, clean, failure = attempt(fault), attempt(), attempt("gameplay")
    if fault == "capture":
        clean.update(capture_trial=dict(aligned=True, input_timing=clean["input_timing"]))
    assert list(_playtest_metrics([clean, pending])[0].values()) == ["unverified"]
    assert set(_playtest_metrics([pending, attempt(seed=32)])[0].values()) == {"unverified", "passed"}
    assert list(_playtest_metrics([pending, clean])[0].values()) == ["passed"]
    for rows in ([pending, failure, clean], [failure, clean, pending]):
        assert list(_playtest_metrics(rows)[0].values()) == ["failed"]
        assert classify_agent_transition(metrics([attempt(revision="v1")]), metrics(rows))["critical_regression"]


@pytest.mark.parametrize("fault,extra,expected", [
    ("browser", None, "passed"), ("browser", "browser", "unverified"), ("late", "late", "unverified"),
    ("late", None, "passed"), ("capture", None, "unverified"), ("browser", "gameplay", "failed"),
    ("blocked", None, "failed"), ("gameplay", None, "failed"), ("browser", "spent", "unverified"),
    ("browser", "steered", "unverified"), ("browser", "stale", "unverified"),
    ("browser", "changed_during_retry", "unverified")])
def test_baseline_retries_only_matching_transient_measurement_within_budget(fault, extra, expected, monkeypatch):
    rows = [attempt(fault), attempt(extra)]
    if extra == "changed_during_retry":
        rows[1] = attempt(revision="v3")
    rows[1]["id"] = "pt_second"
    budget = dict(used_playtest_pages=PLAYTEST_PAGE_LIMIT - int(extra != "spent"))
    ctx = SimpleNamespace(state=dict(playtests={}), run_id="run", project_id="pid",
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "v2")))
    baseline = dict(scenario=rows[0]["scenario"], revision=1)

    async def fake_record(ctx, scenario):
        row = rows.pop(0)
        ctx.state["playtests"][row["id"]] = row
        return row, {"state": {"phase": "standing"}}

    monkeypatch.setattr("ruojing.tools.playtest.record_playtest", fake_record)
    result = asyncio.run(replay_baseline(ctx, baseline))
    if extra == "stale":
        ctx.services.storage.game_revision = lambda _: "v3"
    final = asyncio.run(retry_measurement(ctx, baseline, result, budget, lambda: extra != "steered"))
    attempted = fault not in {"blocked", "gameplay"} and extra not in {"spent", "steered", "stale"}
    assert final["status"] == expected
    assert ("previous_attempt" in final) is (attempted and extra != "changed_during_retry")
    assert budget["used_playtest_pages"] == PLAYTEST_PAGE_LIMIT - int(not attempted and extra != "spent")
    if extra == "changed_during_retry":
        assert final["revision"] == "v2" and "版本变化" in final["detail"]
    elif attempted:
        assert final["previous_attempt"] == result and result["evidence_id"] != final["evidence_id"]


@pytest.mark.parametrize("code,log,expected", [
    ("TIMEOUT", "浏览器超时", "unverified"),
    ("BROWSER_MISSING", "无可用浏览器", "unverified"),
    ("NOT_CONFIGURED", "未配置", "unverified"),
    ("PERMISSION_DENIED", "缺少授权", "unverified"),
    ("ENGINE_ACTION_FAILED", "浏览器运行失败（退出码 -1）", "unverified"),
    ("ENGINE_ACTION_FAILED", "页面运行检查失败（运行时错误数：1）", "failed"),
])
def test_engine_measurement_has_the_same_classification_as_delivery(code, log, expected):
    engine = checks("v2")
    engine["run"].update(ok=False, error_code=code, log=log)
    review, = collect_findings(engine, [], [], "v2").ordered()
    assert review["level"] == ("P0" if expected == "failed" else "unverified")
    current = metrics([attempt()], engine)
    assert current["coverage"]["engine"]["run"] == expected
    result = classify_agent_transition(metrics([attempt(revision="v1")]), current)
    assert result["critical_regression"] is (expected == "failed")
    assert not result["promoted"]


def test_unverified_route_does_not_restore_at_finalization(services, monkeypatch):
    svc = services(lambda *_: reply("结束"))
    team = Team(svc)
    pid = svc.storage.create_project("等待补测", "web", "2d")["id"]
    store = svc.storage
    task = dict(id="author", role="agent", status="incomplete")
    run = dict(id="run_measure", project_id=pid, mode="agent", tasks=[task])
    store.write_game_file(pid, "style.css", "button {min-width:64px}")
    rev = store.game_revision(pid)
    first = record_agent_champion_checkpoint(run, store, pid, label="初版", round_no=1,
        state=dict(engine_checks=checks(rev), playtests=[attempt(revision=rev)]))
    assert first["promoted"]
    store.write_game_file(pid, "style.css", "button {min-width:68px}")
    rev = store.game_revision(pid)
    task.update(engine_checks=checks(rev), playtests=[attempt("browser", revision=rev)])
    monkeypatch.setattr(team, "_save", lambda *_: None)
    monkeypatch.setattr(team, "_delivery_state", lambda _: ("incomplete", "待补测"))
    monkeypatch.setattr(team, "_restore_agent_champion", lambda *args, **kwargs: pytest.fail("不应将断连当作退化"))
    team._finalize_agent_champion(run)
    assert store.game_revision(pid) == rev and run["champion"]["best_id"] == first["id"]


def test_disconnect_does_not_erase_the_last_verified_snapshot_of_the_same_files(services):
    store = services(lambda *_: reply("完成")).storage
    pid = store.create_project("同版补测", "web", "2d")["id"]
    run = dict(id="run_retry", project_id=pid, mode="agent")
    revision = store.game_revision(pid)
    state = dict(engine_checks=checks(revision), playtests=[attempt(revision=revision)])
    first = record_agent_champion_checkpoint(run, store, pid, label="本版", round_no=1, state=state)
    assert first["promoted"]
    state["playtests"].append(attempt("browser", revision=revision))
    pending = record_agent_champion_checkpoint(run, store, pid, label="断连", round_no=2, state=state)
    assert pending["metrics"]["pending_measurement"]
    assert not pending["invalidated"] and not pending["promoted"] and not pending["regressed"]
    assert run["champion"]["best_id"] == first["id"]
    state["playtests"].append(attempt("gameplay", revision=revision))
    failed = record_agent_champion_checkpoint(run, store, pid, label="实测失败", round_no=3, state=state)
    assert failed["invalidated"] and not run["champion"]["best_id"]
