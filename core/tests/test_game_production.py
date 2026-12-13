import asyncio
import json

import pytest
from PIL import Image

from benchmarks.audio_pickup import BROKEN_RESTORE, FULL_ROUTE, MISSING_UNMUTE, RESTORE, install_pickup, pickup_steps
from conftest import call, reply, tool_results
from ruojing.engines import web
from ruojing.game_production import RUBRIC, _audio_route_issue, action_feedback, production_results
from ruojing.playtest_assets import read_json
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.skeletons import match_template, verified_template
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.template_manifest import read_bundled_file

ICE = "tpl_00000000100e"


@pytest.mark.parametrize("changes,sound,expected", [
    ([0, .0001, 0, 0], True, "几乎相同"), ([.03, .03, .02, .01], False, "结果提示"),
    ([1, .95, .9, .82], True, "镜头"), ([.01, .05, .02, .03], True, "原因与结果"),
])
def test_burst_feedback_describes_samples_without_confusing_them_with_response_time(changes, sound, expected):
    report = dict(burst=dict(step_index=0, changed_pixel_fractions=changes), initial=dict(text="same"),
                  steps=[dict(index=0, action=dict(action="key", purpose="core"), observation=dict(text="same"),
                              check=dict(passed=True, previous=1, actual=2),
                              runtime=dict(response_ms=42, audio_peak=dict(sfx=.2 if sound else 0)))])
    observation = action_feedback(report)
    assert expected in observation["advice"] and observation["response_ms"] == 42
    assert observation["changed_pixel_fractions"] == changes
    report["steps"][0]["check"]["actual"] = 1
    assert "操作生效" in action_feedback(report)["advice"]
    report["steps"][0]["blocked_input"] = {"reason": "hidden"}
    assert action_feedback(report) is None
    assert action_feedback({}) is None


def audio_step(purpose, selector, **signal):
    return dict(action=dict(action="click", selector=selector, purpose=purpose),
                runtime=dict(target={"width": 48, "height": 48}, audio_peak=signal))


@pytest.mark.parametrize("mute_first", [False, True])
def test_audio_gate_accepts_both_documented_mute_sequences(mute_first):
    core = audio_step("core", "#wait", music=.001, sfx=.02)
    steps = [audio_step("mute", "#mute"), audio_step("muted_core", "#wait", music=0, sfx=0),
             audio_step("unmute", "#mute"), core]
    assert _audio_route_issue(steps if mute_first else [core, *steps]) is None


@pytest.mark.parametrize("stage,signal,blocked,selector,reason", [
    ("muted_core", {"music": .001, "sfx": 0}, False, "#wait", "unexpected_level"),
    ("muted_core", {"music": 0}, False, "#wait", "missing_sample"),
    ("muted_core", {"music": 0, "sfx": 0}, True, "#wait", "input_unconfirmed"),
    ("restored_core", {"music": .02, "sfx": 0}, False, "#wait", "unexpected_level"),
    ("restored_core", {"music": .02}, False, "#wait", "missing_sample"),
    ("restored_core", {"music": .02, "sfx": .03}, False, "#other", "different_input"),
])
def test_audio_diagnosis_uses_matching_input_and_measured_channels(stage, signal, blocked, selector, reason):
    steps = [audio_step("mute", "#mute")]
    purpose = "muted_core"
    if stage == "restored_core":
        steps.extend([audio_step("muted_core", "#wait", music=0, sfx=0), audio_step("unmute", "#mute")])
        purpose = "core"
    steps.append(dict(audio_step(purpose, selector, **signal), blocked_input=blocked))
    if stage == "restored_core":
        steps.append(audio_step("core", "#unrelated", music=.01, sfx=.02))
    issue = _audio_route_issue(steps)
    assert (issue["stage"], issue["reason"]) == (stage, reason)
    assert issue["next_action"] == ("inspect_audio" if reason == "unexpected_level" else "replay")
    if reason == "unexpected_level":
        assert issue["affected"] == (["music"] if stage == "muted_core" else ["sfx"])


def test_audio_gate_keeps_reports_separate_and_honors_silent_policy(tmp_path):
    def report(url, steps):
        return dict(entry="index.html", ok=True, device="mobile", steps=steps, screenshots=[], checks=[], report_url=url)

    first = [audio_step("mute", "#mute"), audio_step("muted_core", "#wait", music=0, sfx=0)]
    second = [audio_step("unmute", "#mute"), audio_step("core", "#wait", music=.01, sfx=.01)]
    reports = [report("first", first), report("second", second)]
    policy = dict(gates=["audio"], silent=False)
    gate, = production_results(tmp_path, policy, reports, "revision")
    assert gate["status"] == "failed"
    assert gate["device_issues"]["desktop"]["reason"] == "missing_report"
    issue = gate["device_issues"]["mobile"]
    assert (issue["report"], issue["stage"], issue["reason"]) == ("first", "unmute", "missing_step")
    reports.append(report("full", first + second))
    gate, = production_results(tmp_path, policy, reports, "revision")
    assert set(gate["device_issues"]) == {"desktop"}
    gate, = production_results(tmp_path, dict(policy, silent=True), [], "revision")
    assert gate["status"] == "passed" and "device_issues" not in gate


def test_current_failed_route_explains_performance_but_never_supplies_passing_evidence(tmp_path):
    policy = dict(gates=["performance"])
    sample = dict(available=True, frames=dict(sufficient_sample=True), max_long_task_ms=90)
    desktop = dict(device="desktop", revision="final", entry="index.html", ok=True, steps=[], checks=[],
                   screenshots=[], performance=sample, report_url="desktop.json")
    mobile = dict(desktop, device="mobile", ok=False, report_url="slow.json", steps=[dict(action=dict(label="出发"))],
                  performance=dict(sample, max_long_task_ms=200, max_long_task_step=0, max_long_task_forced_layout_ms=4.5))

    def measure(*trials):
        gate, = production_results(tmp_path, policy, [desktop, *trials], "final")
        return gate

    stalled = measure(mobile)
    assert stalled["status"] == "failed" and "slow.json" in stalled["evidence"]
    assert all(value in stalled["detail"] for value in ("mobile", "200 ms", "步骤 0「出发」", "4.5 ms"))
    for audio_ms, suggest in ((8, False), (160, True)):
        diagnostic = measure(dict(mobile, performance=dict(mobile["performance"], max_long_task_audio_context_ms=audio_ms)))
        assert diagnostic["status"] == "failed" and f"AudioContext 创建耗时 {audio_ms} ms" in diagnostic["detail"]
        assert ("audio.prepare()" in diagnostic["detail"]) == suggest
    for change in (dict(revision="old"), dict(standalone=True), dict(capture_environment=dict(visual_setup=True)),
                   dict(entry="test.html"), dict(performance=sample)):
        gate = measure({**mobile, **change})
        assert gate["status"] == "unverified" and "slow.json" not in gate["evidence"]
    later = measure(mobile, dict(desktop, device="mobile", report_url="valid.json"))
    assert later["status"] == "passed" and later["evidence"] == ["desktop.json", "valid.json"]


def test_game_production_tools_return_serialized_results(services):
    svc = services(lambda *_: reply())
    project = svc.storage.create_project("素材和质量检查", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    allowed = ["search_game_assets", "import_game_asset", "check_production_quality"]
    ctx = ToolContext(svc, pid, state={"game_production": {"gates": ["input"], "silent": False}})

    async def invoke(name, **arguments):
        ok, result = await registry.call(ctx, name, arguments, allowed)
        assert ok, result.text
        return json.loads(result.text)

    async def check():
        found, empty, checks = await asyncio.gather(
            invoke("search_game_assets", query="骑士", kind="model"),
            invoke("search_game_assets", query="骑士", kind="audio"),
            invoke("check_production_quality"),
        )
        assert [asset["id"] for asset in found["assets"]] == ["kaykit-knight"]
        assert empty == {"assets": []}
        gate, = checks["gates"]
        assert gate["id"] == "production_input" and gate["status"] != "passed"
        imported = await invoke("import_game_asset", id="kaykit-knight")
        assert imported["license"] == "CC0-1.0"
        assert (svc.storage.game_dir(pid) / imported["path"]).read_bytes().startswith(b"glTF")

    asyncio.run(check())


def quality_route(base):
    menu, right, down, straight, goal, layout, restart, ready = base.model_dump()["steps"]
    device = base.device
    click = "touch" if device == "mobile" else "click"
    right.update(purpose="core", burst=True, expect={**right["expect"], "check_id": "stop_at_bank"})
    down.update(purpose="peak", expect={**down["expect"], "value": 6})
    goal.update(purpose="climax", expect={**goal["expect"], "check_id": "reach_flag"})
    restart["expect"]["check_id"] = "reset_slides"
    back = dict(action="touch", selector="#left") if device == "mobile" else dict(action="key", key="ArrowLeft")
    mute = dict(action=click, selector="#mute", duration_ms=300)
    repeat = {**right, "capture": False, "burst": False}
    return PlayScenario(name=f"{device} 成品路线", device=device, steps=[
        menu, dict(action="wait", label="约定游戏就绪", duration_ms=1200),
        right, {**back, "label": "回到西岸"},
        {**mute, "label": "静音", "purpose": "mute"},
        {**repeat, "label": "静音时重复右滑", "purpose": "muted_core"},
        {**back, "label": "再次回到西岸"},
        {**mute, "label": "恢复音乐和音效", "purpose": "unmute"},
        {**repeat, "label": "有声时重复右滑"},
        down, straight, goal, layout, restart, ready,
    ])


@pytest.mark.parametrize("fault", ["missing_unmute", "silent_sfx_after_unmute"])
def test_browser_audio_feedback_selects_replay_or_repair(services, tmp_path, fault):
    svc = services(lambda *_: pytest.fail("受控音频实验无需模型调用"))
    project = svc.storage.create_project("拾取音效对照", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    install_pickup(svc.storage, pid, broken_restore=fault == "silent_sfx_after_unmute")
    html = svc.storage.read_game_file(pid, "index.html")
    svc.storage.write_game_file(pid, "index.html", html.replace('id="toggle"', 'id="toggle" data-rj-mute'))
    revision = svc.storage.game_revision(pid)
    ctx = ToolContext(svc, pid, state={"game_production": dict(gates=["audio"], silent=False)})
    allowed = ["play_game", "check_production_quality", "read_file", "edit_file"]
    calls = []

    async def invoke(tool_name, **args):
        ok, output = await registry.call(ctx, tool_name, args, allowed)
        assert ok, output.text
        calls.append(tool_name)
        return output.text

    async def replay(device, *, omit_unmute=False):
        steps = pickup_steps(device, MISSING_UNMUTE if omit_unmute else FULL_ROUTE)
        result = json.loads(await invoke("play_game", name="拾取路线", device=device, steps=steps))
        assert result["ok"], result["errors"]

    async def gate():
        row, = json.loads(await invoke("check_production_quality"))["gates"]
        return row

    async def experiment():
        await replay("desktop")
        await replay("mobile", omit_unmute=fault == "missing_unmute")
        before = await gate()
        assert before["status"] == "failed" and set(before["device_issues"]) == {"mobile"}
        issue = before["device_issues"]["mobile"]
        if issue["next_action"] == "inspect_audio":
            assert (issue["stage"], issue["reason"], issue["affected"]) == ("restored_core", "unexpected_level", ["sfx"])
            assert issue["label"] == "恢复后拾取" and issue["input"] == dict(action="touch", selector="#collect")
            assert issue["audio_peak"]["music"] >= .001 and issue["audio_peak"]["sfx"] == 0
            await invoke("read_file", path="index.html")
            await invoke("edit_file", path="index.html", edits=[dict(old=BROKEN_RESTORE, new=RESTORE)])
            assert set((await gate())["device_issues"]) == {"desktop", "mobile"}
            await replay("desktop")
        else:
            assert (issue["stage"], issue["reason"], issue["next_action"]) == ("unmute", "missing_step", "replay")
        await replay("mobile")
        after = await gate()
        assert after["status"] == "passed", after
        changed = svc.storage.game_revision(pid) != revision
        assert changed == ("edit_file" in calls) == (fault == "silent_sfx_after_unmute")
        (tmp_path / "audio-feedback.json").write_text(json.dumps(
            dict(fault=fault, before=before, after=after, calls=calls, game_changed=changed),
            ensure_ascii=False, indent=2), encoding="utf-8")

    asyncio.run(experiment())


@pytest.mark.parametrize("quality,variant,expected", [
    ("high", "original", "completed"), ("high", "placeholder", "incomplete"),
    ("low", "placeholder", "completed"), ("high", "remix", "completed"),
])
def test_browser_production_gate_uses_final_frames_and_measured_signals(services, quality, variant, expected):
    placeholder = variant == "placeholder"

    def scripted_model(messages, _tools):
        if isinstance(messages[-1]["content"], list):
            assert any(item["type"] == "image_url" for item in messages[-1]["content"])
            assert "不覆盖本量表" in messages[-1]["content"][0]["text"]
            scores = {key: dict(score=0 if placeholder and key == "assets" else 2,
                                 frame="frame-02.png", reason="有待替换的方块" if placeholder and key == "assets" else "局内可见且清楚")
                      for key in RUBRIC}
            region = dict(x=.1, y=.2, width=.3, height=.4)
            scores["feedback"].update(score=1, reason="局内反馈短暂", region=region)
            if placeholder:
                scores["assets"]["region"] = region
            return reply(json.dumps(dict(observations="成品量表证据适配器", issues=[], limitations="静态证据",
                                         production_rubric=scores), ensure_ascii=False))
        done = tool_results(messages)
        if len(done) < len(calls):
            return reply("", calls[len(done)])
        if quality == "high" and len(done) < len(calls) + 2:
            evidence = json.loads(done[len(done) - 2])
            return reply("", call("review_playtest", evidence_id=evidence["id"], focus="复核局内成品量表"))
        return reply("已经收集验收证据")

    svc = services(scripted_model)
    project = svc.storage.create_project("冰湖校验", "web", "2d", quality=quality)
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    record, directory, scenarios = verified_template(svc, ICE)
    remix = variant == "remix"
    calls = []
    if remix:
        svc.ensure_scaffold(pid)
        def original(name):
            return read_bundled_file(directory, name, record.files[name]).decode("utf-8")

        manifest = json.loads(original("game-assets.json"))
        manifest["slots"][0].update(path="assets/ember-courier.svg", check_id="stop_at_bank",
                                    gameplay_label="熔岩信使停在岸边")
        changes = {
            "index.html": original("index.html").replace("冰湖滑行", "熔岩信使"),
            "STYLE.md": "Volcanic courier in charcoal plate, lava-glass amber and brass on a warm limestone ground.\n",
            "style.css": original("style.css").replace("#dceaf0", "#e8cfb4").replace("#37666b", "#843a29")
                        .replace("#bce8e9", "#f7a657").replace("#aed8e1", "#e47f42"),
            "game-assets.json": json.dumps(manifest, ensure_ascii=False),
            "src/main.js": original("src/main.js").replace("assets/skater.svg", "assets/ember-courier.svg")
                           .replace("滑冰信使", "熔岩信使"),
            "assets/ember-courier.svg": (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
                '<path d="M5 41 22 30 32 30 43 36 36 42 15 44Z" fill="#442c25" stroke="#edbd68" stroke-width="2"/>'
                '<path d="m12 39 10-9 3-13 12 5 2 9-7 8z" fill="#71331c" stroke="#362716" stroke-width="2"/>'
                '<path d="m22 30 7-3 8 3-5 6H19z" fill="#e77c35"/>'
                '<path d="M25 26c-4-8 1-18 8-20 8 1 10 10 6 17L35 28Z" fill="#f3bd68" stroke="#442c25" stroke-width="2"/>'
                '<path d="M27 17h12l-3 6-8 1z" fill="#29332b"/><path d="m30 18 7-1-1 3-6 1z" fill="#f9e8b7"/>'
                '</svg>'
            ),
        }
        for name, value in changes.items():
            if name in record.files:
                calls.append(call("read_file", path=name))
            calls.append(call("write_file", path=name, content=value))
    else:
        for name, file in record.files.items():
            svc.storage.write_game_bytes(pid, name, read_bundled_file(directory, name, file))
    if placeholder:
        svc.storage.write_game_file(pid, "assets/skater.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="red"/></svg>')
    calls.extend([call("engine_validate"), call("engine_run"),
                  *[call("play_game", **quality_route(base).model_dump()) for base in scenarios[:2]]])

    async def run_game():
        team = Team(svc)
        prompt = "交付一款完整的冰面解谜游戏"
        if remix:
            prompt += "，主题是熔岩信使，使用暖色熔岩地貌与火山护具。"
        run = team.start(pid, prompt, mode="agent", quality=quality, creation_stage="deliver")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_game())
    rows = {row["id"].removeprefix("production_"): row for row in run["quality_results"]}
    assert run["status"] == expected, run["error"]
    assert sum("本轮未启用" in event.get("data", {}).get("message", "") for event in
               svc.storage.find_run(run["id"]).get("events", [])) <= 1
    if quality == "high":
        assert {key for key, row in rows.items() if row["status"] != "passed"} == ({"visual"} if placeholder else set()), rows
        metrics = run["champion"]["checkpoints"][-1]["metrics"]
        assert metrics["production_passed"] == sum(row["status"] == "passed" for row in rows.values())
        assert metrics["visual_rubric_score"] == (14 if placeholder else 18)
        assert bool(metrics["major_count"]) == placeholder
        assert rows["assets"]["coverage"]["skater"]
        assert all(scores["feedback"]["region"] for scores in rows["visual"]["scores"].values())
        if placeholder:
            issues = run["tasks"][-1]["qa"]["issues"]
            assert any(issue["severity"] == "major" and issue["region"] for issue in issues)
        assert all(0 <= ms <= 1000 for ms in rows["input"]["milliseconds"].values())
    if remix:
        assert run["remix_route"]["installed"] and run["remix_route"]["revision"] == record.source.revision
        assert len(run["baseline_results"]) == len(scenarios) == 6
        assert all(row["status"] == "passed" for row in run["baseline_results"].values())
        from ruojing.runtime.evolution import evaluate_single_agent_checkpoint
        current = evaluate_single_agent_checkpoint(run, svc.storage, pid, task=run["tasks"][-1])
        assert current["baseline_passed_count"] == 6 and current["baselines_ok"]
        baseline = run["project_baselines"][0]
        outdated = dict(run["baseline_results"])
        outdated[baseline["id"]] = dict(outdated[baseline["id"]], revision="old")
        stale = evaluate_single_agent_checkpoint(dict(run, baseline_results=outdated), svc.storage, pid)
        assert stale["baseline_passed_count"] == 5 and not stale["baselines_ok"]
        assert stale["coverage"]["baselines"][baseline["id"]] == "unverified"
        assert "<title>熔岩信使</title>" in svc.storage.read_game_file(pid, "index.html")
        runs = svc.storage.project_dir(pid)
        covered_devices = set()
        for url in rows["assets"]["coverage"]["skater"]:
            relative = url.removeprefix(f"/files/{pid}/")
            frame = runs / relative
            report = read_json(frame.with_name("report.json"))
            covered_devices.add(report["device"])
            captured = next(shot for shot in report["screenshots"] if shot["file"] == frame.name)
            check = report["steps"][captured["step_index"]]["check"]
            assert check["passed"] and check["check_id"] == "stop_at_bank"
            assert captured["label"] != manifest["slots"][0]["gameplay_label"]
            seen = captured["runtime"]["assets"]
            assert "assets/ember-courier.svg" in seen and "assets/skater.svg" not in seen
            with Image.open(frame) as shot:
                pixels = shot.convert("RGB")
                pixels.thumbnail((260, 260))
                assert sum(count for count, color in pixels.getcolors(67_600) if color == (132, 58, 41)) > 100
        assert covered_devices == {"desktop", "mobile"}


@pytest.mark.parametrize("stall,blank,expected", [(0, False, True), (300, False, False), (0, True, False)])
def test_playtest_reports_runtime_blocking_and_blank_canvas(tmp_path, stall, blank, expected):
    from ruojing.config import Settings

    browser = web.WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    background = "" if blank else """const g = canvas.getContext("2d"); g.fillStyle="#33a58a"; g.fillRect(10,10,250,140);"""
    (game / "index.html").write_text(f"""<!doctype html><meta name="viewport" content="width=device-width">
      <canvas id=canvas width=640 height=360 style="width:95%;height:60vh"></canvas>
      <button id=go>Go</button><script>let moves=0; window.__ruojingInspect=()=>({{moves}});
      {background} go.onclick=()=>{{const maximum=performance.now()+{stall};
      while(performance.now()<maximum) {{}} ++moves;}}</script>""", encoding="utf-8")
    scenario = PlayScenario(name="runtime observability", steps=[
        dict(action="wait", label="预热", duration_ms=1200),
        dict(action="click", selector="#go", label="core", purpose="core", burst=True, duration_ms=900,
             expect=dict(area="controls", path="moves", operator="changed")),
    ])
    reports = [
        asyncio.run(run_scenario(browser, game, tmp_path / f"r{repeat}", scenario, production=True))
        for repeat in range(3 if stall else 1)
    ]
    for report in reports:
        assert len(report["burst"]["sequence"]) == 4
        assert report["performance"]["gpu"] == "unverified"
        assert {"p50_frame_ms", "p95_frame_ms", "max_frame_ms"} <= report["performance"]["frames"].keys()
    if stall:
        detected = [report for report in reports if (report["performance"]["max_long_task_ms"] or 0) >= 200]
        assert len(detected) >= 2
        assert all(not report["ok"] and any("长任务" in error for error in report["errors"]) for report in detected)
    else:
        assert reports[0]["ok"] is expected, reports[0]["errors"]
    if blank:
        assert reports[0]["warnings"]


@pytest.mark.parametrize("gates,passes", [(["audio"], True), (["audio", "performance"], False)])
def test_play_game_applies_only_selected_performance_gate(services, gates, passes):
    from ruojing.tools.playtest import record_playtest

    svc = services(lambda *_: pytest.fail("受控试玩无需模型调用"))
    project = svc.storage.create_project("长任务验收对照", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html>
        <button id="go">Go</button><script>
        let moves = 0;
        window.__ruojingInspect = () => ({moves});
        document.querySelector('#go').onclick = () => {
            const end = performance.now() + 320;
            while (performance.now() < end) {}
            ++moves;
        };</script>""")
    ctx = ToolContext(svc, project["id"], state={"game_production": {"gates": gates}})
    scenario = PlayScenario(name="点击长任务", steps=[dict(action="click", selector="#go", label="前进",
        duration_ms=500, expect=dict(area="controls", path="moves", operator="changed"))])
    report, _ = asyncio.run(record_playtest(ctx, scenario))
    assert report["checks"][0]["passed"]
    assert report["performance"]["max_long_task_ms"] >= 200
    assert report["performance"]["max_long_task_step"] == 0
    assert report["ok"] is passes, report["errors"]
    assert any("长任务" in error for error in report["errors"]) is (not passes)
    if not passes:
        assert any("步骤 0「前进」" in error for error in report["errors"])


@pytest.mark.parametrize("prompt,dimension,target", [
    ("把磁铁货件放上移动传送带，做一个传送带分拣游戏", "2d", "tpl_000000001001"),
    ("用古树积木做一款 rhythm game", "2d", "tpl_000000001002"),
    ("双倾角控制的滑翔避障，选中气流后有加速", "2d", "tpl_000000001003"),
    ("单手竖屏接住落下的雨滴", "2d", "tpl_000000001004"),
    ("咖啡工厂的 pipe rotation 小谜题", "2d", "tpl_000000001005"),
    ("制作太空物流的推箱谜题", "2d", "tpl_000000001006"),
    ("十字联动，翻转灯光直到整板一致", "2d", "tpl_000000001007"),
    ("把三件不相容的货运过渡口，渡船解谜", "2d", "tpl_000000001008"),
    ("给月面基地逐日分水", "2d", "tpl_000000001009"),
    ("北极考察站的咖啡订单小游戏", "2d", "tpl_00000000100a"),
    ("线索调查导向两个案件结局", "2d", "tpl_00000000100b"),
    ("末班渡轮上做选择的分支剧情", "2d", "tpl_00000000100c"),
    ("由风向机制影响来敌路线的塔防", "2d", "tpl_00000000100d"),
    ("冰湖上滑行直到岸边才能停下", "2d", ICE),
    ("去沉船区做水下探索", "3d", "tpl_00000000100f"),
    ("用望远镜在山谷做地标测绘", "3d", "tpl_000000001010"),
    ("做一款屋顶骑行送信游戏", "2d", "tpl_00000000d311"),
    ("游客同色上车的竖屏槽位分拣", "2d", "tpl_00000000ca01"),
    ("a colour queue puzzle with parking slots", "2d", "tpl_00000000ca01"),
    ("不要槽位分拣，做一款屋顶骑行送信游戏", "2d", "tpl_00000000d311"),
    ("做一款选倍率门扩编小队、对抗尸潮的跑道射击", "3d", "tpl_00000000cb01"),
    ("a 3d crowd runner with number gates and a boss", "3d", "tpl_00000000cb01"),
    ("做一款甜品叠叠消，七格卡槽凑三张就消除", "2d", "tile-stack"),
    ("萌兽合成掉落，两只相同的碰到合成更大的一只", "2d", "merge-drop"),
    ("制作货船护航射击游戏", "2d", None),
    ("做一款舞台撤离谜题，主题配乐像歌剧", "2d", None),
    ("做一款海港的 3D 跑酷，左右岔路", "3d", None),
    ("三维场景，不做塔防，只用鼠标看模型", "3d", None),
    ("塔防和打砖块作为交替主玩法", "2d", None),
    ("从零制作一款推箱子游戏", "2d", None),
])
def test_template_matching_uses_mechanics_and_dimension(prompt, dimension, target):
    assert match_template(prompt, dimension) == target


def test_production_prompt_states_id_pattern_and_slot_kinds():
    from ruojing.game_production import production_prompt
    text = production_prompt(dict(capabilities={}, silent=False, gates=["tuning", "assets"]))
    assert "^[a-z][a-z0-9_]{0,39}$" in text and "run_speed" in text
    assert "kind 只能是 image 或 model" in text


def test_onboarding_is_required_even_without_polish_or_learned_preferences():
    from ruojing.game_production import production_prompt

    text = production_prompt(dict(gates=[], silent=True))
    assert "目标、第一步怎么做、会发生什么" in text
    assert "可跳过" in text and "复看规则且不丢进度" in text and "冷启动" in text
    assert "第一步" in RUBRIC["readability"]


def test_wait_turn_prompt_separates_matched_inputs_from_equal_turn_design_advice():
    from ruojing.game_production import production_prompt

    routes = dict(seed=123, metric="tileId", wait_turn=True)
    policy = dict(gates=[], silent=False, choice_routes=routes)
    text = production_prompt(policy)
    assert "wait-turn" in text and "duration_ms" in text and "相同回合数" in text
    routes["wait_turn"] = False
    assert "相同回合数" not in production_prompt(policy)


def test_first_route_feedback_capture_preserves_core_and_explicit_frames():
    from ruojing.game_production import production_prompt
    from ruojing.playtesting import PlayStep, planned_captures

    text = production_prompt(dict(gates=["visual"], silent=True, choice_routes=dict(seed=123)))
    assert "首轮双端 A" in text and "expect.area=feedback" in text and "unchanged" in text
    steps = [PlayStep(action="touch", selector="#slide", label=str(index),
                      expect=dict(area="progress", path="turn", operator="changed")) for index in range(12)]
    steps[0].capture = True
    steps[5].purpose = "core"
    steps[7].expect.area = "feedback"
    steps[7].expect.operator = "unchanged"
    steps[10].expect.area = "ending"
    assert planned_captures(steps) == {0, 1, 5, 7, 8, 10, 11}
    steps[7].allow_blocked = True
    assert planned_captures(steps) == {0, 1, 2, 3, 5, 10, 11}
    assert planned_captures(steps, reserved=(1, 2, 3, 4, 6)) == {0, 1, 2, 3, 4, 6, 11}


def test_save_production_contract_round_trip_and_conflicts(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("local contracts need no model"))
    pid = svc.storage.create_project("契约写入", "web", "2d")["id"]
    record, directory, _ = verified_template(svc, ICE)
    def source(name):
        return read_bundled_file(directory, name, record.files[name])
    design = json.loads(source("game-design.json"))
    tuning = json.loads(source("tuning.json"))
    assets = json.loads(source("game-assets.json"))
    assets.pop("fallbacks")
    style = source("STYLE.md").decode().strip()
    store = svc.storage
    ctx = ToolContext(svc, pid, state={"game_production": dict(silent=False, capabilities={})})

    def save(success=True, **args):
        ok, out = asyncio.run(registry.call(ctx, "save_production_contract", args, ["save_production_contract"]))
        assert ok == success, out.text
        return json.loads(out.text) if ok else out.text

    assert save(design=design)["pending_tuning_ids"] == design["tuning_ids"]
    assert "assets.slots[0].path" in save(False, tuning=tuning, assets=assets)
    assert not (store.game_dir(pid) / "tuning.json").exists()
    path = assets["slots"][0]["path"]
    store.write_game_bytes(pid, path, b"")
    assert "为空" in save(False, assets=assets)
    store.write_game_bytes(pid, path, source(path))
    param = next(p for p in tuning["parameters"] if p["id"] == "wall_cost")
    param["value"] = .34
    assert "步长" in save(False, tuning=tuning)
    param.update(value=.25000000000000006, max=2.0000000000000004)
    saved = save(design=design, tuning=tuning, assets=assets, style_en=style)
    assert set(saved["changed"]) == {"tuning.json", "game-assets.json", "STYLE.md"}
    assert {x["after"] for x in saved["adjustments"]} == {.25, 2}
    assert set(saved["inferred_fallbacks"]) == {"image", "music", "sfx"}
    assert not save(tuning=tuning)["changed"]
    ctx.state["game_production"]["silent"] = True
    assert set(save(assets=assets)["inferred_fallbacks"]) == {"image"}
    param["id"] = "renamed"
    assert "wall_cost" in save(False, tuning=tuning)
    param.update(id="wall_cost", value=.5)
    before = store.read_game_file(pid, "tuning.json")
    import ruojing.storage as storage_module
    write = storage_module._atomic_write
    def fail_style(target, data):
        if target.name == "STYLE.md":
            raise OSError("blocked style")
        write(target, data)
    with monkeypatch.context() as patch:
        patch.setattr(storage_module, "_atomic_write", fail_style)
        assert "blocked style" in save(False, tuning=tuning, style_en=style + " Gold snow.")
    assert store.read_game_file(pid, "tuning.json") == before
    store.write_game_file(pid, "STYLE.md", "A newer hand edited style description.")
    assert "版本冲突" in save(False, tuning=tuning, style_en=style + " Pale moon.")
    assert store.read_game_file(pid, "tuning.json") == before
    ctx.state["permission_rules"] = [dict(id="lock-style", effect="deny", path_patterns=["STYLE.md"])]
    assert "lock-style" in save(False, tuning=tuning, style_en="A locked local project art direction.")
    assert store.read_game_file(pid, "tuning.json") == before


def test_inert_artwork_is_visible_without_changing_hit_targets(services, tmp_path):
    service = services(lambda *_: pytest.fail("本地素材探针不需要模型"))
    project = service.storage.create_project("冰面角色", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(exist_ok=True, parents=True)
    for name in ("direct", "inherited", "hidden", "transparent", "covered", "outside"):
        (game / f"{name}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32">'
                                         '<circle cx="16" cy="16" r="15" fill="red"/></svg>', "utf-8")
    (game / "index.html").write_text('''<!doctype html><style>
      body{display:flex;gap:10px}div{position:relative;pointer-events:none}img{display:block}
      #cover{position:absolute;inset:0;background:black;pointer-events:auto}
    </style><img id="direct" style="pointer-events:none!important;opacity:0.9" src="direct.svg">
    <div><img id="inherited" src="inherited.svg"></div><div hidden><img src="hidden.svg"></div>
    <div style="opacity:0"><img src="transparent.svg"></div>
    <div><img src="covered.svg"><span id="cover"></span></div>
    <div style="transform:translateX(-2000px)"><img src="outside.svg"></div>
    <script>const direct = document.getElementById('direct'), inherited = document.getElementById('inherited');
    const original = direct.getAttribute('style');
    window.__ruojingInspect = () => ({restored: direct.getAttribute('style') === original &&
      !inherited.hasAttribute('style') && getComputedStyle(inherited).pointerEvents === 'none'});</script>''', "utf-8")
    scenario = PlayScenario(name="真实角色", steps=[dict(action="inspect", label="确认未改变游戏", capture=True,
                             expect=dict(area="progress", path="restored", value=True))])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "capture", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert result["ok"], (result["errors"], result["checks"])
    assert len(result["screenshots"]) == 2
    for frame in result["screenshots"]:
        assert set(frame["runtime"]["assets"]) == {"direct.svg", "inherited.svg"}


def test_missing_asset_diagnostic_keeps_each_check_and_path_on_its_own_frame(tmp_path):
    (tmp_path / "hero.png").write_bytes(b"asset")
    (tmp_path / "STYLE.md").write_text("A small amber courier on ice.", "utf-8")
    slot = dict(id="hero", priority="P0", kind="image", path="hero.png", source="original",
                license="Apache-2.0", check_id="slide")
    (tmp_path / "game-assets.json").write_text(json.dumps(dict(version=1, slots=[slot])), "utf-8")
    steps = [dict(action=dict(action="key", purpose="core"), check=dict(passed=True, check_id=i))
             for i in ("slide", "other")]
    shots = [dict(step_index=i, file=f"{i}.png", label=f"frame {i}", blank_canvas=False, runtime=dict(assets=[path]))
             for i, path in enumerate(["old.png", "hero.png"])]
    report = dict(ok=True, entry="index.html", device="desktop", steps=steps, screenshots=shots, checks=[])
    gate, = production_results(tmp_path, dict(gates=["assets"], capabilities={"image": True}, silent=True), [report], "r")
    assert gate["status"] == "failed"
    assert {(f["check_id"], tuple(f["assets"])) for f in gate["slot_issues"]["hero"]["observed_frames"]} == {
        ("slide", ("old.png",)), ("other", ("hero.png",))}
    shots[0]["runtime"]["assets"] = ["hero.png"]
    steps[0]["action"].pop("purpose")
    gate, = production_results(tmp_path, dict(gates=["assets"], capabilities={"image": True}, silent=True), [report], "r")
    assert gate["status"] == "failed" and "frame 0" in gate["detail"] and "purpose=core" in gate["detail"]
    assert gate["slot_issues"]["hero"]["unmarked_frame"] == "0.png"
    steps[0]["action"]["purpose"] = "core"
    gate, = production_results(tmp_path, dict(gates=["assets"], capabilities={"image": True}, silent=True), [report], "r")
    assert gate["status"] == "passed" and gate["coverage"]["hero"] == ["0.png"]


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_ice_feedback_pair_survives_the_last_browser_page(services, device):
    from ruojing.game_production import feedback_frames
    from ruojing.tools.playtest import record_playtest, verify_playtest_files

    svc = services(lambda *_: pytest.fail("feedback evidence needs no model"))
    project = svc.storage.create_project("冰岸受阻与恢复", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    record, directory, scenarios = verified_template(svc, ICE)
    for name, file in record.files.items():
        svc.storage.write_game_bytes(pid, name, read_bundled_file(directory, name, file))
    base = next(scenario for scenario in scenarios if scenario.device == device)
    steps = base.model_dump()["steps"][:3]
    steps[2].update(purpose="core", expect=dict(area="progress", path="position", operator="changed"))
    steps.insert(2, dict(steps[1], label="再次向右撞岸", capture=False,
                         expect=dict(area="feedback", path="position", operator="unchanged")))
    route = PlayScenario(name="冰岸改向", device=device, steps=steps)
    ctx = ToolContext(svc, pid, state=dict(used_playtest_pages=11, game_production=dict(gates=["audio"], silent=False)))
    summary, _ = asyncio.run(record_playtest(ctx, route))
    report = verify_playtest_files(svc.storage, pid, summary)
    assert report["ok"] and not report["blocked_requests"] and ctx.state["used_playtest_pages"] == 12
    attempt, recovery = report["steps"][2:]
    assert attempt["check"]["previous"] == attempt["check"]["actual"] == 12
    assert recovery["check"]["actual"] != 12
    assert feedback_frames(report) == (attempt["screenshot"], recovery["screenshot"])


@pytest.mark.parametrize("rearm", [True, False])
def test_audio_check_preserves_ice_route_and_diagnoses_ineffective_input(services, rearm):
    svc = services(lambda *_: pytest.fail("local audio check needs no model"))
    project = svc.storage.create_project("独立冰岸复测", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    record, directory, scenarios = verified_template(svc, ICE)
    for name, file in record.files.items():
        svc.storage.write_game_bytes(pid, name, read_bundled_file(directory, name, file))
    ctx = ToolContext(svc, pid, state={"game_production": dict(gates=["audio"], silent=False)})
    async def collect():
        from ruojing.tools.playtest import record_playtest
        for base in scenarios[:2]:
            steps = base.model_dump()["steps"]
            steps[1]["purpose"] = "core"
            back = (dict(action="touch", selector="#left") if base.device == "mobile" else dict(action="key", key="ArrowLeft"))
            check = {"rearm_steps": [dict(back, label="回到西岸")]} if rearm else None
            route = PlayScenario(name=base.name, device=base.device, steps=steps, audio_check=check)
            summary, _ = await record_playtest(ctx, route)
            saved = read_json(svc.storage.project_dir(pid) / summary["directory"] / "report.json")
            assert saved["ok"] and len(saved["steps"]) == len(steps)
            assert saved["checks"][2]["actual"] == 2
            assert saved["browser_runs"] == 2 and saved["audio_trial"]["source_step"] == 1
            assert saved["audio_trial"]["mode"] == ("configured" if rearm else "detected")
            if not rearm:
                assert saved["steps"][1]["mute_selector"] == "#mute"
        ok, out = await registry.call(ctx, "check_production_quality", {}, ["check_production_quality"])
        assert ok
        gate, = json.loads(out.text)["gates"]
        assert (gate["status"] == "passed") == rearm, gate
        if not rearm:
            assert all(i["reason"] == "input_unconfirmed" for i in gate["device_issues"].values())
            for issue in gate["device_issues"].values():
                assert issue["stage"] == "restored_core" and issue["next_action"] == "replay"
                assert "position 仍为 12" in issue["detail"] and "audio_check.rearm_steps" in issue["detail"]
    asyncio.run(collect())


@pytest.mark.parametrize("case,reason", [
    ("ambiguous", "mute_control_unavailable"),
    ("last_page", "page_budget"),
    ("silent", None),
])
def test_implicit_audio_requires_one_reachable_control_and_a_spare_page(services, case, reason):
    from ruojing.tools.playtest import record_playtest, verify_playtest_files

    svc = services(lambda *_: pytest.fail("local audio checks need no model"))
    project = svc.storage.create_project("拾取", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    install_pickup(svc.storage, pid)
    html = svc.storage.read_game_file(pid, "index.html")
    html = html.replace('id="toggle"', 'id="toggle" data-rj-mute')
    if case == "ambiguous":
        html = html.replace('<output', '<button data-rj-mute>另一音轨</button><output')
    svc.storage.write_game_file(pid, "index.html", html)
    used = 11 if case == "last_page" else 0
    ctx = ToolContext(svc, pid, state=dict(game_production=dict(gates=["audio"], silent=case == "silent"),
                                          used_playtest_pages=used))
    route = PlayScenario(name="拾取包裹", steps=pickup_steps("desktop", ("start", "collect")))
    summary, _ = asyncio.run(record_playtest(ctx, route))
    report = verify_playtest_files(svc.storage, pid, summary)
    assert report["ok"] and report["checks"][-1]["actual"] == 1 and "audio_trial" not in report
    assert ctx.state["used_playtest_pages"] == used + 1
    assert summary.get("audio_check_skipped", {}).get("reason") == reason
    gate, = production_results(svc.storage.game_dir(pid), ctx.state["game_production"], [report], report["revision"])
    if reason:
        assert gate["device_issues"]["desktop"]["reason"] == reason
    else:
        assert gate["status"] == "passed" and "mute_selector" not in report["steps"][1]


@pytest.mark.parametrize("silent", [False, True])
def test_requested_audio_check_on_a_custom_button(services, silent):
    from ruojing.tools.playtest import record_playtest

    svc = services(lambda *_: pytest.fail("local audio checks need no model"))
    project = svc.storage.create_project("自定义音量开关", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    install_pickup(svc.storage, pid)
    ctx = ToolContext(svc, pid, state=dict(game_production=dict(gates=["input"], silent=silent)))
    route = PlayScenario(name="拾取包裹", steps=pickup_steps("desktop", ("start", "collect")),
                         audio_check={"mute_selector": "#toggle"})
    summary, _ = asyncio.run(record_playtest(ctx, route))
    assert summary["ok"] and ctx.state["used_playtest_pages"] == (1 if silent else 2)
    if silent:
        assert "audio_trial" not in summary
    else:
        assert summary["audio_trial"]["mode"] == "configured" and summary["audio_trial"]["ok"]
