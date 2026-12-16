"""Preserve scripted assertions while making an alternate outcome visible."""
import asyncio
import hashlib
import json

import pytest
from PIL import Image
from pydantic import ValidationError

from conftest import call, reply
from ruojing.game_production import RUBRIC, production_results
from ruojing.mind_endings import check_ending
from ruojing.mind_playthrough import FILE, Playthrough
from ruojing.playtesting import planned_captures, probe_page
from ruojing.runtime.mind_delivery import _paired_frames
from ruojing.runtime.playtest_images import mind_frames, playtest_panels
from test_art_comparison import sample
from test_mind_delivery import complete_prototype, create, example


def with_counter(**fields):
    plan = example()
    plan["steps"].insert(2, dict(key="Digit2", touch="#other", label="第二次操作", **fields))
    return plan


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize("path,value,chosen", [
    ("round.errors", 1, True), ("mistakes", 2, True), ("misses", 3, True),
    ("errors", 0, False), ("errors", True, False), ("errors", "1", False),
    ("result", "石板塌陷", True), ("outcome", "", False), ("phase", "lost", True),
    ("result", "通关", False), ("outcome", "won", False),
    ("phase", "playing", False), ("score", 4, False), ("errorsRemaining", 1, False),
])
def test_capture_the_asserted_contrast_without_changing_the_walkthrough(path, value, chosen, device):
    raw = with_counter(path=path, value=value)
    raw["steps"][2]["label"] = "误选失败"  # The wording never determines which image to take.
    raw["result_text"] = "已种两棵树"
    route = Playthrough.model_validate(raw).route(device)
    steps = route.steps
    assert steps[2].capture is chosen and steps[0].capture is not chosen
    assert steps[2].expect.path == path and steps[2].expect.value == value
    assert steps[2].expect.check_id == "extra_3" and steps[2].expect.area == "progress"
    assert steps[2].action == ("key" if device == "desktop" else "touch")
    assert steps[1].burst and steps[1].capture and steps[-1].capture
    assert len(planned_captures(steps)) == 7
    assert [s.expect.check_id for s in steps if s.capture] == [
        *(["core", "extra_3"] if chosen else ["start", "core"]), "peak", "climax", "ending", "restart", "again"]


@pytest.mark.parametrize("lead,again,pin", [
    (False, False, False), (True, False, False), (True, True, False), (True, True, True),
])
def test_preserve_distinct_setup_unless_the_author_reserves_a_slot(lead, again, pin):
    raw = with_counter(path="errors", value=1, capture=pin)
    if lead:
        raw["steps"].insert(1, dict(wait=100, path="trees", value=0))
    if not again:
        raw["steps"].pop()
    steps = Playthrough.model_validate(raw).route("mobile").steps
    assert len(planned_captures(steps)) == 7
    assert steps[2 + int(lead)].capture == (pin or not (lead and again))
    if lead:
        assert steps[1].capture is not (again and pin)
    assert all(s.capture for s in steps if s.purpose or s.expect.check_id in {"ending", "restart", "again"})


def test_error_has_priority_over_an_earlier_generic_result():
    raw = with_counter(path="errors", value=1)
    raw["steps"].insert(2, dict(path="result", value="已选第一颗"))
    steps = Playthrough.model_validate(raw).route("desktop").steps
    assert steps[3].capture and not steps[2].capture


@pytest.mark.parametrize("problem", ["empty", "timed", "twice", "marked", "before", "after", "string"])
def test_invalid_reservation_cannot_silently_displace_another_frame(problem):
    raw = with_counter(path="errors", value=1, capture=True)
    steps = raw["steps"]
    if problem == "empty":
        steps[2].pop("value")
    elif problem == "timed":
        steps[0]["at_ms"] = 0
    elif problem == "twice":
        steps.insert(3, dict(wait=200, capture=True, value="playing"))
    elif problem == "marked":
        steps[2].pop("capture")
        steps[1]["capture"] = True
    elif problem == "before":
        steps.insert(0, steps.pop(2))
    elif problem == "after":
        steps.append(steps.pop(2))
    else:
        steps[2]["capture"] = "true"
    with pytest.raises(ValidationError, match="capture"):
        Playthrough.model_validate(raw)


def test_reserved_wait_takes_precedence_and_real_failed_assertions_still_win():
    raw = with_counter(path="errors", value=1)
    raw["steps"].insert(3, dict(wait=300, label="土壤恢复", capture=True, path="wet", value=False))
    route = Playthrough.model_validate(raw).route("desktop")
    assert route.steps[3].capture and not route.steps[2].capture
    shots = [dict(step_index=i, file=f"{i}.png", sha256=str(i)) for i in [-1, *sorted(planned_captures(route.steps))]]
    shots.append(dict(step_index=1, sequence=[dict(file=f"b{i}.png", sha256=f"b{i}") for i in range(4)]))
    report = dict(scenario=route.model_dump(), screenshots=shots, ok=True, checks=[])
    assert any(i == 3 and tag == "contrast" for i, _, tag, _ in playtest_panels(report))
    report.update(ok=False, checks=[dict(step=3, passed=False)])
    assert [tag for i, _, tag, _ in playtest_panels(report) if i == 3] == ["fail"]


def test_missing_contrast_is_not_a_pass_or_an_instruction_to_redesign(tmp_path):
    reports = [sample(device=device) for device in ("mobile", "desktop")]
    for report in reports:
        report["steps"][0]["check"]["area"] = "controls"
    reports[0]["visual_review"]["production_rubric"]["feedback"]["score"] = None
    reports[0]["visual_review"]["production_rubric"]["feedback"]["reason"] = "untrusted text"
    for mind in (True, False):
        policy = dict(game_mind=mind, gates=["visual"])
        row, = production_results(tmp_path, policy, reports, "old")
        assert row["status"] == "unverified" and "mobile 视觉证据不足" in row["detail"]
        assert ("capture=true" in row["detail"]) is mind and "untrusted text" not in row["detail"]


def test_maker_receives_both_outcomes_when_an_unrelated_pair_would_use_both_slots(services):
    storage = services(lambda *_: pytest.fail("offline")).storage
    pid = storage.create_project("跨过裂石", "web", "2d")["id"]
    plan = Playthrough.model_validate(with_counter(path="result", value="落水"))
    groups = {}
    for device in ("desktop", "mobile"):
        route = plan.route(device)
        folder = storage.project_dir(pid) / "runtime" / "playtests" / device
        folder.mkdir(parents=True)
        shots = []
        for i in [-1, *sorted(planned_captures(route.steps))]:
            path = folder / f"{i}.png"
            Image.new("RGB", (32, 32), (i + 1, 30, 90)).save(path)
            shots.append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                              width=32, height=32, step_index=i))
        pair = dict(step=5, step_indices=[3, 4], before_file="3.png", after_file="4.png")
        report = dict(id=device, device=device, revision="rev", scenario=route.model_dump(), screenshots=shots,
                      world_model=dict(visual_check=pair), checks=[], ok=True)
        assert [p[0] for p in playtest_panels(report)[:2]] == [3, 4]
        refs = groups[device] = mind_frames(storage, pid, report)
        hashes = {s["step_index"]: s["sha256"] for s in shots}
        assert [ref["sha256"] for ref in refs[:2]] == [hashes[2], hashes[4]]
        report["world_model"]["review"] = [dict(step=5, field="level", before=1, after=3)]
        warned = mind_frames(storage, pid, report)
        assert [ref["sha256"] for ref in warned[:2]] == [hashes[3], hashes[4]]
        report["world_model"] = dict(visual_check=dict(step=3, step_indices=[1, 2],
                                                       before_file="1.png", after_file="2.png"))
        adjacent = mind_frames(storage, pid, report)
        assert [ref["sha256"] for ref in adjacent[:2]] == [hashes[1], hashes[2]]
    sent = _paired_frames(groups)
    assert len(sent) == 4 and sum("对照画面" in ref["label"] for ref in sent) == 2


def test_ending_reads_passive_hud_but_rejects_obscured_text_and_unclickable_restart(services):
    service = services(lambda *_: pytest.fail("offline"))
    project = service.storage.create_project("观测结果", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    steps = Playthrough.model_validate(dict(example(), result_text="观测1次")).route("mobile").steps
    steps[-2].at_ms = 0  # Check once, without waiting for a transition.
    ending = next(i for i, step in enumerate(steps) if step.expect.check_id == "ending")

    async def verify():
        async with probe_page(browser, "about:blank", local_only=True) as cdp:
            page = """<style>canvas,main{position:fixed;inset:0;width:100%;height:100%}
                main{pointer-events:none}button{pointer-events:auto}h1{margin:0}
                #cover{position:fixed;inset:0 0 auto;height:50px;background:#111;display:none}
                </style><style id="case"></style><canvas></canvas>
                <main><h1>观测<span>1</span>次</h1><button id="replay">重开</button></main>
                <div id="cover"></div>"""
            await cdp.evaluate("document.body.innerHTML=" + json.dumps(page))
            original = await cdp.evaluate("document.body.innerHTML")
            assert await check_ending(cdp, steps, ending) == {"result": True, "restart": True}
            assert await cdp.evaluate("document.body.innerHTML") == original
            for css in ["h1{opacity:0}", "main{visibility:hidden}", "h1{transform:translateX(-150%)}",
                        "#cover{display:block}", "#cover{display:block;pointer-events:none}",
                        "h1{font:24px monospace}span{margin-right:200px}#cover{display:block;left:180px}"]:
                await cdp.evaluate("document.getElementById('case').textContent=" + json.dumps(css))
                with pytest.raises(ValueError, match="result_text"):
                    await check_ending(cdp, steps, ending)
            await cdp.evaluate("document.body.innerHTML=" + json.dumps(page))
            await cdp.evaluate("document.querySelector('button').style.pointerEvents='none'")
            with pytest.raises(ValueError, match="重开入口"):
                await check_ending(cdp, steps, ending)

    asyncio.run(verify())


def test_game_mind_sends_the_real_mistake_for_review_in_the_first_pair(services):
    writes = complete_prototype().tool_calls
    main = json.loads(writes[0].arguments)
    main["content"] = main["content"].replace("let phase =", "let errors=0; let phase =").replace(
        "start.hidden =", "document.body.style.background = trees ? 'green' : 'white'; start.hidden =").replace(
        "phase + ' ' + trees", "phase + ' ' + trees + (errors ? ' 选错种子' : '')").replace(
        "window.__ruojingInspect = () => ({phase, trees});", """
        const other = document.createElement("button");
        other.id = "other";
        other.textContent = "另一颗";
        document.body.appendChild(other);
        other.onclick = () => { errors++; draw() };
        addEventListener("keydown", e => { if(e.code === "Digit2" && !e.repeat) other.click() });
        window.__ruojingInspect = () => ({phase, trees, errors});""")
    writes[0] = call("write_file", **main)
    plan = with_counter(path="errors", value=1)
    plan["steps"][2]["label"] = "试另一颗种子"
    reviews = []
    turns = 0

    def script(messages, tools):
        nonlocal turns
        if not tools and isinstance(messages[-1]["content"], list):
            texts = [part["text"] for part in messages[-1]["content"]
                     if part.get("text", "").startswith("当前截图 ")]
            image = next(s for s in texts if "试另一颗种子" in s)
            reviews.append(image)
            scores = {key: dict(score=2, frame="frame-01.png", reason="种植后显示数量") for key in RUBRIC}
            return reply(json.dumps(dict(observations="已显示两种结果", limitations="静态截图", production_rubric=scores)))
        turns += 1
        if turns == 1:
            return reply("", *writes)
        if turns == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(plan, ensure_ascii=False)))
        return reply("完成")

    service = services(script)
    project = service.storage.create_project("种树与误选", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    assert run["status"] == "completed", (run.get("error"), task["result"], task["diagnostics"])
    assert len(reviews) == 2 and len(task["diagnostics"]["mind_delivery"]) == 1
    entries = [e for e in task["playtests"] if e.get("visual_review")]
    assert {e["device"] for e in entries} == {"mobile", "desktop"}
    for entry in entries:
        frame, = [s for s in entry["screenshots"] if s["step_index"] == 2]
        assert frame["state"]["errors"] == 1 and frame["file"] in entry["visual_review"]["rubric_frames"]
        assert any(c["area"] == "restart" and c["passed"] for c in entry["checks"])
