import asyncio
import json
import uuid

import pytest

from conftest import call, creator_client, reply, tool_results
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario
from ruojing.project_baselines import MAX_BASELINES, baseline_problems
from ruojing.runtime.team import Team
from ruojing.storage import Storage
from test_playtesting import GAME


def restart_scenario(score=0):
    return PlayScenario(name="得分后重开", device="mobile", steps=[
        dict(action="touch", selector="#start", label="开始"),
        dict(action="touch", selector="#move", label="先得分", expect=dict(area="progress", path="score", operator="greater_than", value=0)),
        dict(action="touch", selector="#restart", label="重开分数", expect=dict(area="restart", path="score", value=score, criterion_id="old_restart")),
    ]).model_dump()


def test_template_brief_exposes_frozen_controls_without_expanding_creator_traces():
    from ruojing.runtime.prompts import _baseline_line

    scenario = restart_scenario()
    scenario["steps"][1]["expect"]["area"] = "controls"
    brief = _baseline_line(dict(source="template", scenario=scenario))
    assert "#move/150ms" in brief and "#restart/150ms[score=0" in brief
    assert "#move" not in _baseline_line(dict(source="recorded", scenario=scenario))
    assert "#move" not in _baseline_line(dict(source="template", scenario=restart_scenario()))
    scenario["steps"] *= 15
    long_brief = _baseline_line(dict(source="template", scenario=scenario))
    assert long_brief.endswith("…") and len(long_brief) < 300


def test_ice_template_brief_keeps_failure_limit_restart_and_idle_checks():
    from ruojing.project_baselines import _unfinished_progress
    from ruojing.runtime.prompts import _baseline_line
    from ruojing.template_manifest import BUNDLED_STARTERS, bundled_scenarios, read_bundled_manifest

    directory = BUNDLED_STARTERS / "tpl_00000000100e"
    routes = bundled_scenarios(directory, read_bundled_manifest(directory, example=False))
    for device in ("desktop", "mobile"):
        weak = next(route.model_dump() for route in routes if route.device == device and route.name.endswith("弱操作"))
        idle = next(route.model_dump() for route in routes if route.device == device and route.name.endswith("挂机"))
        brief = _baseline_line(dict(source="template", scenario=weak))
        assert "spent=14" in brief and 'phase="lost"' in brief and "spent=0" in brief and len(brief) < 240
        assert "spent=1.0]" not in brief and "spent" not in _baseline_line(dict(source="recorded", scenario=weak))
        idle_brief = _baseline_line(dict(source="template", scenario=idle))
        assert "spent=0" in idle_brief and 'phase="playing"' in idle_brief
        stopped = dict(state=dict(phase="lost", turn=12))
        hint = _unfinished_progress(weak, [dict(step=12)], stopped)
        assert "phase=lost" in hint and "turn=12" in hint and "spent=14" in hint
        assert not _unfinished_progress(weak, [dict(step=14)], stopped)
        assert not _unfinished_progress(weak, [dict(step=12)], dict(state=dict(phase="playing")))


def snapshot(store, pid, scenario=None, **overrides):
    definition = scenario or restart_scenario()
    entry = dict(id="pt_" + uuid.uuid4().hex, revision=store.game_revision(pid), ok=True, scenario=definition,
                 checks=[dict(passed=True) for step in definition["steps"] if step["expect"]], input_actions=["touch"])
    entry.update(overrides)
    run = dict(id="run_fixture", project_id=pid, status="incomplete", tasks=[dict(id="play", playtests=[entry])])
    version = store.history.capture(pid, kind="run_end", label="来源版本", run=run)
    return dict(version_id=version["id"], evidence_id=entry["id"])


def test_creator_pins_replaces_with_cas_from_project_evidence_only(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("基线", "web", "2d")["id"]
        other = store.create_project("另一项目", "web", "2d")["id"]
        url = f"/api/projects/{pid}/playtest-baselines"
        source = snapshot(store, pid)
        assert client.post(url, headers={"Authorization": ""}, json=source).status_code == 401
        assert client.post(url.replace(pid, other), json=source).status_code == 404
        assert client.post(url, json={**source, "passed": True}).status_code == 422
        assert client.post(url, json={**source, "scenario": restart_scenario(5)}).status_code == 422
        baseline = client.post(url, json=source).json()
        assert set(baseline) == {"id", "revision", "version_id", "evidence_id", "source_revision", "scenario"}
        assert baseline["scenario"]["steps"][-1]["expect"]["criterion_id"] is None
        assert client.post(url, json=source).json() == baseline
        assert client.get(url).json() == {"items": [baseline], "limit": MAX_BASELINES}
        changed = snapshot(store, pid, restart_scenario(5))
        target = url + "/" + baseline["id"]
        assert client.put(target, json=changed).status_code == 422
        replaced = client.put(target, json={**changed, "expected_revision": 1}).json()
        assert replaced["id"] == baseline["id"] and replaced["revision"] == 2
        assert replaced["scenario"]["steps"][-1]["expect"]["value"] == 5
        assert client.put(target, json={**source, "expected_revision": 1}).status_code == 409
        assert Storage(tmp_path).baselines.list(pid) == [replaced]
        assert store.baselines.list(other) == []
        for overrides in (dict(ok=False), dict(revision="outdated"), dict(input_actions=[]), dict(checks=[]),
                          dict(checks=[dict(passed=True), dict(passed=False)]), dict(capture_environment={"visual_setup": {"scene": "test"}})):
            assert client.post(url, json=snapshot(store, pid, **overrides)).status_code == 400
        assert client.get(url).json()["items"] == [replaced]


def test_snapshot_is_frozen_missing_browser_and_stale_evidence_block_delivery(services, monkeypatch):
    svc = services(lambda *_: reply("已完成"))
    store = svc.storage
    pid = store.create_project("冻结", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    first = store.baselines.save(pid, **snapshot(store, pid))
    replacement = snapshot(store, pid, restart_scenario(10))
    monkeypatch.setattr(type(svc.engine_for(store.get_project(pid))), "browser", lambda _: None)

    async def exercise():
        team = Team(svc)
        run = team.start(pid, "只换配色", mode="agent")
        updated = store.baselines.save(pid, **replacement, replace_id=first["id"], expected_revision=1)
        await team.active[run["id"]]
        assert run["project_baselines"] == [first] and updated["revision"] == 2
        result = run["baseline_results"][first["id"]]
        assert result["status"] == "unverified" and "Edge/Chrome" in result["detail"]
        assert run["status"] == "incomplete" and not store.history.get(pid, run["version_id"])["accepted"]
        revision = store.game_revision(pid)
        for overrides in (dict(run_id="other"), dict(revision="old"), dict(baseline_revision=2), dict(evidence_id=first["evidence_id"])):
            result.update(status="passed", run_id=run["id"], revision=revision, baseline_revision=1, evidence_id="pt_new", report_url="report.json")
            result.update(overrides)
            assert baseline_problems(run, revision)
        run["baseline_results"].clear()
        assert team._delivery_state(run)[0] == "incomplete"
        next_run = team.start(pid, "使用新基线", mode="agent")
        await team.active[next_run["id"]]
        assert next_run["project_baselines"] == [updated]

    asyncio.run(exercise())


def test_baseline_limit_never_evicts_a_creator_choice(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("基线上限", "web", "2d")["id"]
    items = [store.baselines.save(pid, **snapshot(store, pid, restart_scenario(score))) for score in range(MAX_BASELINES)]
    extra = snapshot(store, pid, restart_scenario(MAX_BASELINES))
    with pytest.raises(ValueError, match="明确替换"):
        store.baselines.save(pid, **extra)
    assert store.baselines.list(pid) == items
    replaced = store.baselines.save(pid, **extra, replace_id=items[0]["id"], expected_revision=1)
    assert store.baselines.list(pid) == [replaced, *items[1:]]


def test_manual_regression_replays_current_desktop_and_mobile_baselines_and_saves_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("手动回归", "web", "2d")
        pid = project["id"]
        engine = services.engine_for(project)
        if not engine.browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        fixed = GAME.replace("RESTART", "start")
        store.write_game_file(pid, "index.html", fixed)
        url = f"/api/projects/{pid}/playtest-regression"
        revision = store.game_revision(pid)
        assert client.get(url).json() == dict(current_revision=revision, items=[], report=None)
        assert client.post(url, json={"expected_revision": revision}).status_code == 400

        desktop = restart_scenario()
        desktop["device"] = "desktop"
        desktop["steps"][0]["action"] = desktop["steps"][2]["action"] = "click"
        desktop["steps"][1].update(action="key", key="ArrowRight", selector="")
        store.baselines.save(pid, **snapshot(store, pid, desktop, input_actions=["click", "key"]))

        mobile = restart_scenario()
        for step in mobile["steps"][:2]:
            step["capture"] = True
        mobile["steps"][2:2] = [dict(action="inspect", label=f"关键帧 {i + 1}", capture=True) for i in range(4)]
        mobile["steps"].append(dict(action="inspect", label="读回分数", expect=dict(area="restart", path="score", value=0)))
        definition = PlayScenario.model_validate(mobile).model_dump()
        store.baselines.save(pid, **snapshot(store, pid, definition))

        def run(expected):
            current = store.game_revision(pid)
            response = client.post(url, json={"expected_revision": current})
            assert response.status_code == 200, response.text
            result = response.json()
            assert current == result["current_revision"] == result["report"]["revision"]
            assert client.get(url).json() == result
            rows = result["report"]["results"]
            assert [(r["device"], r["status"]) for r in rows] == [("desktop", expected), ("mobile", expected)], rows
            return rows

        broken = GAME.replace("RESTART", "()=>{phase='playing';render()}")
        store.write_game_file(pid, "index.html", broken)
        assert client.post(url, json={"expected_revision": revision}).status_code == 409
        failed = run("failed")
        stale_revision = store.game_revision(pid)
        for row, actions, fail_step in zip(failed, (["click", "key", "click"], ["touch"] * 3), (2, 6)):
            evidence = row["evidence"]
            failed_check = next(check for check in evidence["checks"] if not check["passed"])
            assert (failed_check["step"], failed_check["actual"]) == (fail_step, 1)
            assert "重开分数" in row["detail"]
            failure_frame = next(shot for shot in evidence["screenshots"] if shot["step_index"] == fail_step)
            assert client.get(failure_frame["url"]).content.startswith(b"\x89PNG")
            download = client.get(evidence["report_url"] + "?download=true")
            assert download.status_code == 200 and "attachment" in download.headers["content-disposition"]
            assert download.json()["input_actions"] == actions

        store.write_game_file(pid, "index.html", fixed)
        state = client.get(url).json()
        assert state["current_revision"] == revision and state["report"]["revision"] == stale_revision
        repaired = run("passed")
        world = client.get(f"/api/projects/{pid}/world-model").json()
        assert [(route["source"], route["device"]) for route in world["routes"]] == [
            ("regression", "desktop"), ("regression", "mobile")]
        assert any(link["kind"] == "observed" and link["source"].startswith("touch:") for link in world["links"])
        assert all(old["evidence"]["id"] != new["evidence"]["id"] for old, new in zip(failed, repaired))
        assert store.list_runs(pid) == [] and store.read_game_file(pid, "index.html") == fixed

        monkeypatch.setattr(type(engine), "browser", lambda _: None)
        missing = run("unverified")
        assert not client.get(f"/api/projects/{pid}/world-model").json()["routes"]
        assert all("Edge/Chrome" in row["detail"] and row["evidence"] is None for row in missing)


def test_dsl_baseline_never_uses_stale_browser_export(services, monkeypatch):
    from ruojing.tools import playtest
    from ruojing.web_artifact import DSL_WEB, record_web_build

    svc = services(lambda *_: reply("已完成"))
    store = svc.storage
    pid = store.create_project("旧导出", "dsl", "2d")["id"]
    svc.ensure_scaffold(pid)
    root = store.game_dir(pid) / DSL_WEB
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<p>old build</p>", encoding="utf-8")
    record_web_build(store, pid, store.source_revision(pid), ["index.html"])
    baseline = store.baselines.save(pid, **snapshot(store, pid))
    store.write_game_file(pid, "main.rj", store.read_game_file(pid, "main.rj") + "\n")
    monkeypatch.setattr(playtest, "run_scenario", lambda *_args, **_kwargs: pytest.fail("must not launch stale export"))

    async def exercise():
        team = Team(svc)
        run = team.start(pid, "调整美术", mode="agent")
        await team.active[run["id"]]
        result = run["baseline_results"][baseline["id"]]
        assert run["status"] == "incomplete" and result["status"] == "unverified"
        assert "重新生成网页" in result["detail"]

    asyncio.run(exercise())


def test_frozen_verification_fails_despite_independently_passing_new_checklist(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest
    from test_verification import project, qa_model, start

    svc = services(qa_model)
    pid = project(svc)
    baseline = svc.storage.baselines.save(pid, **snapshot(svc.storage, pid))

    async def browser(executable, game, output, scenario):
        result = await scripted_playtesting(executable, game, output, scenario)
        if scenario.name == baseline["scenario"]["name"]:
            result.update(ok=False, checks=[dict(label="重开分数", area="restart", path="score", operator="equals",
                                                 value=0, actual=1, passed=False)])
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    async def exercise():
        team = Team(svc)
        run = start(team, pid)
        await team.active[run["id"]]
        assert run["tasks"][0]["experience"]["passed"] and run["tasks"][1]["qa"]["passed"]
        assert run["status"] == "incomplete" and "重开分数" in run["error"]
        assert not svc.storage.history.get(pid, run["version_id"])["accepted"]
        assert current_delivery(svc.storage, pid)["state"] == "failed"

    asyncio.run(exercise())


def test_team_replays_after_a_baseline_triggered_repair(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    def script(messages, tools):
        fixing = any("项目回归：得分后重开" in message.get("content", "") for message in messages if message["role"] == "user")
        if fixing and not tool_results(messages):
            return reply("", call("write_file", path="repair.txt", content="修复记录"))
        return reply("已完成")

    svc = services(script)
    store = svc.storage
    pid = store.create_project("回归修复轮", "web", "2d")["id"]
    baseline = store.baselines.save(pid, **snapshot(store, pid))
    observed = []

    async def browser(executable, game, output, scenario):
        result = await scripted_playtesting(executable, game, output, scenario)
        fixed = (game / "repair.txt").exists()
        result.update(ok=fixed, checks=[dict(label="先得分", path="score", operator="greater_than", value=0, actual=1, passed=True),
                      dict(label="重开分数", path="score", operator="equals", value=0, actual=0 if fixed else 1, passed=fixed)])
        observed.append((store.game_revision(pid), fixed))
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    async def exercise():
        team = Team(svc)
        run = team.start(pid, "修改标题颜色", mode="team", workflow="direct", expert_roles=["web_engineer"])
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert run["recovery"]["fixes"] == 1 and [fixed for _, fixed in observed] == [False, True]
        assert observed[0][0] != observed[1][0] == run["baseline_results"][baseline["id"]]["revision"]
        assert not store.history.get(pid, run["version_id"])["accepted"]

    asyncio.run(exercise())


def test_real_mobile_cross_run_restart_regression_repair_and_art_only_change(services):
    markup = None

    def script(messages, tools):
        done = tool_results(messages)
        if markup is None and not done:
            return reply("", call("play_game", **restart_scenario()))
        if markup is not None and not done:
            return reply("", call("read_file", path="index.html"))
        if markup is not None and len(done) == 1:
            return reply("", call("write_file", path="index.html", content=markup), call("engine_validate"))
        return reply("已完成")

    svc = services(script)
    store = svc.storage
    project = store.create_project("手机重开", "web", "2d")
    pid = project["id"]
    if not svc.engine_for(project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    fixed = GAME.replace("RESTART", "start")
    store.write_game_file(pid, "index.html", fixed)

    async def exercise():
        nonlocal markup
        team = Team(svc)

        async def make(prompt):
            run = team.start(pid, prompt, mode="agent")
            await team.active[run["id"]]
            return run

        source = await make("记录得分和重开")
        assert source["status"] == "completed", source["error"]
        entry = source["tasks"][0]["playtests"][0]
        assert entry["ok"], entry["errors"]
        assert store.baselines.list(pid) == []
        baseline = store.baselines.save(pid, source["version_id"], entry["id"])
        identities = {entry["id"]}
        for title, content, expected in [("改坏重开", GAME.replace("RESTART", "()=>{phase='playing';render()}"), "failed"),
                                         ("修复重开", fixed, "passed"), ("只换配色", fixed.replace("#142029", "#3d2042"), "passed")]:
            markup = content
            run = await make(title)
            assert store.read_game_file(pid, "index.html") == content
            result = run["baseline_results"][baseline["id"]]
            assert result["status"] == expected, result
            assert result["evidence_id"] not in identities
            identities.add(result["evidence_id"])
            assert result["revision"] == store.game_revision(pid)
            path = store.project_dir(pid) / "runtime" / "playtests" / result["evidence_id"] / "report.json"
            report = json.loads(path.read_text("utf-8"))
            assert report["run_id"] == run["id"] and report["scenario"] == baseline["scenario"]
            assert report["input_actions"] == ["touch"] * 3 and report["screenshots"]
            assert report["checks"][0]["actual"] == 1 and report["checks"][1]["actual"] == (1 if expected == "failed" else 0)
            version = store.history.get(pid, run["version_id"])
            assert version["evidence"]["baseline_results"][baseline["id"]] == result
            # A scoped repair now verifies a fresh target on the pinned device, in
            # addition to the independent baseline. Baseline replay alone cannot publish.
            assert version["accepted"] is (title == "修复重开")
            if expected == "failed":
                assert run["status"] == "incomplete" and "重开分数" in run["error"]
                assert current_delivery(store, pid)["state"] == "failed"
            else:
                assert run["status"] == "completed"
                assert current_delivery(store, pid)["accepted"] is (title == "修复重开")
                if title == "修复重开":
                    assert run["maker_plan"]["devices"] == ["mobile"]
                    assert run["tasks"][0]["diagnostics"]["candidates"][-1]["status"] == "completed"
                    assert result["revision"] == entry["revision"]

    asyncio.run(exercise())
