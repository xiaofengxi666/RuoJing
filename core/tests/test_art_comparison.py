import asyncio
import copy
import json

import pytest
from PIL import Image

from conftest import call, reply, tool_results
from ruojing.art_comparison import art_direction, art_profile, compare_art, region_objection, style_check
from ruojing.game_production import RUBRIC, device_rubrics, gameplay_rubric
from ruojing.playtesting import PlayScenario
from ruojing.runtime.agent import Agent
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.evolution import (
    _playtest_metrics, _visual_score, classify_agent_transition, classify_transition, rank_tuple,
    record_agent_champion_checkpoint,
)
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import content_revision
from ruojing.tools import playtest
from test_playtest_polish import PROMPT, grid_route, make_grid


def scores(name, readability):
    items = {key: dict(score=2, frame=name, reason="固定对照分数") for key in RUBRIC}
    items["readability"].update(score=readability, region=dict(x=.2, y=.3, width=.4, height=.2))
    return items


def test_style_layers_require_in_play_evidence_and_cannot_hide_drift_with_a_higher_score():
    earlier, later = sample(), sample("new", readability=2)
    shots = later["screenshots"]
    layers = {key: dict(status="aligned", frame="ice.png", reason="同一组冷色细线条")
              for key in ("scene", "character", "ui", "vfx")}
    assert style_check(layers, shots)["status"] == "aligned"
    layers["vfx"] = None
    partial = style_check(layers, shots)
    assert partial["missing"] == ["vfx"] and partial["status"] == "partial"
    layers["ui"].update(status="drift", reason="界面突兀使用厚重金属描边")
    later["visual_review"]["style_check"] = style_check(layers, shots)
    result = compare_art(art_profile([earlier]), art_profile([later]))
    assert result["status"] == "review" and result["concerns"] == ["coherence"]
    assert compare_art(art_profile([later]), art_profile([earlier]))["status"] == "unverified"
    for name in ("entry.png", "missing.png"):
        layers["ui"]["frame"] = name
        assert style_check(layers, shots)["status"] == "unverified"
    assert style_check({"ui": 5}, shots)["status"] == "unverified"


def test_different_shots_cannot_be_combined_or_substituted_to_clear_a_style_warning():
    from ruojing.playtest_polish import visual_focus

    before, after = sample(), sample("new", readability=2)
    layers = dict(scene=dict(status="aligned", frame="ice.png", reason="薄雾和浅色轮廓"),
                  ui=dict(status="drift", frame="ice.png", reason="突然出现粗重描边"))
    before["visual_review"]["style_check"] = style_check(layers, before["screenshots"])
    focus = visual_focus(dict(style_check=before["visual_review"]["style_check"]))
    assert focus["aspect"] == "coherence" and focus["layer"] == "ui"
    later = dict(after["screenshots"][1], file="later.png", step_index=1)
    layers["ui"].update(frame="later.png", status="aligned")
    assert style_check(layers, [*after["screenshots"], later])["status"] == "unverified"
    layers["scene"]["frame"] = "later.png"
    after["screenshots"].append(later)
    after["visual_review"]["style_check"] = style_check(layers, after["screenshots"])
    assert compare_art(art_profile([before]), art_profile([after]))["status"] == "unverified"
    for item in layers.values():
        item["frame"] = "ice.png"
    after["visual_review"]["style_check"] = style_check(layers, after["screenshots"])
    assert compare_art(art_profile([before]), art_profile([after]))["status"] == "preferred"


def sample(revision="old", device="desktop", readability=1):
    initial = dict(phase="playing", ice=False, cost=0)
    outcome = dict(phase="playing", ice=True, cost=1)
    action = dict(action="click" if device == "desktop" else "touch", selector="#wait", purpose="core",
                  expect=dict(source="state", path="ice", value=True))
    check = dict(source="state", passed=True, previous=False, actual=True, operator="equals")
    shots = [dict(file="entry.png", sha256="opening", width=390, height=844, step_index=-1, state=initial),
             dict(file="ice.png", sha256=revision, width=390, height=844, step_index=0, state=outcome)]
    review = dict(revision=revision, contract_hash="contract", frames=copy.deepcopy(shots),
                  rubric_frames=[shot["file"] for shot in shots], production_rubric=scores("ice.png", readability))
    return dict(id="pt_" + revision, ok=True, run_id="run", contract_hash="contract", revision=revision,
                device=device, entry="index.html", input_actions=[action["action"]], checks=[check],
                capture_environment=dict(seed=42, width=390, height=844), initial=dict(state=initial),
                scenario=dict(device=device, name=revision, seed=42, steps=[action]),
                steps=[dict(index=0, action=action, check=check, observation=dict(state=outcome))],
                screenshots=shots, visual_review=review)


def metrics(*reports):
    routes, checks = _playtest_metrics(reports)
    return dict(revision=reports[0]["revision"], evaluated=True, engine_ok=True, baselines_ok=True,
                coverage=dict(scope_hash="scope", criteria={"won": "passed"}, playtests=routes, engine={}, baselines={}),
                playtest_ok_count=len(routes), playtest_checks_passed=checks, visual_rubric_score=_visual_score(reports),
                art_profile=art_profile(reports))


@pytest.mark.parametrize("classify", [classify_transition, classify_agent_transition])
def test_only_paired_art_can_break_ties_and_never_override_functional_evidence(classify):
    old = metrics(sample(), sample(device="mobile"))
    new = metrics(sample("new", readability=2), sample("new", "mobile"))
    assert rank_tuple(old) == rank_tuple(new)
    assert old["visual_rubric_score"] == 18 and new["visual_rubric_score"] == 19
    result = classify(old, new)
    assert result["promoted"] and result["art_comparison"]["status"] == "preferred"
    new["coverage"]["criteria"]["won"] = "failed"
    assert not classify(old, new)["promoted"]
    new["major_count"] = 1
    assert classify(old, new)["regressed"] and not classify(old, new)["promoted"]
    no_art = dict(old, revision="v3", art_profile={}, visual_rubric_score=20)
    assert not classify(old, no_art)["promoted"] and not classify(old, no_art)["regressed"]


@pytest.mark.parametrize("field", ["seed", "device", "viewport", "action", "expect", "run", "contract", "preset",
                                   "recapture", "stale", "frame", "blank", "menu", "partial", "null", "same_image",
                                   "changed_state", "missing_phase", "history", "different_citation", "unseeded"])
def test_unpaired_art_cannot_promote(field):
    old, new = sample(), sample("new", readability=2)
    review = new["visual_review"]
    if field == "seed":
        new["scenario"]["seed"] = new["capture_environment"]["seed"] = 43
    elif field == "device":
        new = sample("new", "mobile", 2)
    elif field == "viewport":
        new["capture_environment"]["width"] += 1
    elif field == "action":
        new["scenario"]["steps"][0]["selector"] = "#right"
    elif field == "expect":
        new["scenario"]["steps"][0]["expect"]["value"] = 1
    elif field == "run":
        new["run_id"] = "another"
    elif field == "contract":
        new["contract_hash"] = review["contract_hash"] = "another"
    elif field == "preset":
        new["scenario"]["visual_setup"] = {"name": "menu"}
    elif field == "recapture":
        review["rubric_frames"] = ["ice.png"]
    elif field == "stale":
        review["revision"] = "other"
    elif field == "frame":
        review["frames"][1]["sha256"] = "replaced"
    elif field == "blank":
        new["screenshots"][1]["blank_canvas"] = True
    elif field == "menu":
        review["rubric_frames"] = ["entry.png"]
        review["production_rubric"] = scores("entry.png", 2)
        assert not gameplay_rubric(new)
    elif field == "partial":
        review["production_rubric"].pop("assets")
    elif field == "null":
        review["production_rubric"]["feedback"]["score"] = None
    elif field == "same_image":
        review["frames"][1]["sha256"] = new["screenshots"][1]["sha256"] = "old"
    elif field == "changed_state":
        new["steps"][0]["observation"]["state"]["cost"] = 2
    elif field == "missing_phase":
        new["initial"]["state"].pop("phase")
    elif field == "history":
        new["visual_review_history"] = [old["visual_review"], review]
    elif field == "different_citation":
        review["production_rubric"]["readability"]["frame"] = "entry.png"
    else:
        new["scenario"]["seed"] = None
    card, panels = art_direction(new, old)
    assert card["status"] == ("changed" if field == "changed_state" else "unverified") and not panels
    result = classify_agent_transition(metrics(old), metrics(new))
    assert not result["promoted"] and not result["critical_regression"]


def test_conflicts_and_cross_device_tradeoffs_cannot_be_hidden_by_extra_votes():
    old, new = sample(), sample("new", readability=2)
    repeated = copy.deepcopy(new)
    repeated["scenario"]["name"] = "再来一遍"
    assert metrics(new, repeated) == metrics(new)
    repeated["visual_review"]["production_rubric"]["feedback"]["score"] = 1
    for rows in ((new, repeated), (repeated, new)):
        assert not classify_agent_transition(metrics(old), metrics(*rows))["promoted"]
        assert metrics(*rows)["visual_rubric_score"] == 9
    mobile = sample("new", "mobile")
    mobile["visual_review"]["production_rubric"]["layout"]["score"] = 1
    old["visual_review"]["production_rubric"]["coherence"]["score"] = 1
    before, after = metrics(old, sample(device="mobile")), metrics(new, mobile)
    assert after["visual_rubric_score"] > before["visual_rubric_score"]
    result = compare_art(before["art_profile"], after["art_profile"])
    assert result["status"] == "review" and result["concerns"] == ["layout"]
    assert not classify_agent_transition(before, after)["promoted"]
    repeated["ok"] = False
    routes, passed = _playtest_metrics([new, repeated, new])
    assert list(routes.values()) == ["failed"] and passed == 0


def test_menu_only_gain_and_unreviewed_mobile_run_are_not_gameplay_improvements():
    old, new = sample(), sample("new", readability=2)
    mobile = sample(device="mobile")
    mobile.pop("visual_review")
    assert not classify_agent_transition(metrics(old, mobile), metrics(new, mobile))["promoted"]
    for report in (old, new):
        report["visual_review"]["production_rubric"]["readability"]["frame"] = "entry.png"
        report["visual_review"]["frames"][0]["sha256"] = report["screenshots"][0]["sha256"] = report["revision"]
    card, panels = art_direction(new, old)
    assert card["status"] == "unverified" and not panels


def test_device_summary_preserves_an_actual_zero_even_if_a_later_replay_scores_ten():
    failed, perfect = sample(readability=0), sample(readability=2)
    sparse = sample()
    sparse["visual_review"]["production_rubric"]["layout"]["score"] = None
    for reports in ((failed, perfect, sparse), (sparse, perfect, failed), (sparse, failed, perfect)):
        assert device_rubrics(reports)["desktop"] == failed["visual_review"]["production_rubric"]
        assert _visual_score(reports) == 8


def test_outside_changes_cannot_confirm_a_local_fix(services):
    store = services(lambda *_: pytest.fail("无需模型")).storage
    pid = store.create_project("框内对照", "web", "2d")["id"]
    before, after = sample(), sample("new", readability=2)

    def capture(report, point):
        folder = store.project_dir(pid) / "runtime" / "playtests" / report["id"]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "ice.png"
        image = Image.new("RGB", (390, 844), "navy")
        image.putpixel(point, (255, 255, 255))
        image.save(path)
        report["screenshots"][1]["sha256"] = content_revision(path.read_bytes())

    capture(before, (10, 20))
    capture(after, (10, 25))
    assert "区域画面相同" in region_objection(store, pid, [before], [after])
    capture(after, (139, 316))
    assert region_objection(store, pid, [before], [after]) is None


def test_real_reviews_keep_evidence_and_do_not_reuse_a_menu_recheck_or_tampered_frame(services):
    target = ""
    score = 1

    def script(messages, tools):
        style = dict(status="aligned", frame=target, reason="浅色细描边")
        return reply(json.dumps(dict(observations="冰面状态", limitations="仅脚本", production_rubric=scores(target, score),
                                     style_layers=dict(scene=style, ui=style))))

    service = services(script)
    project = make_grid(service)
    store, pid = service.storage, project["id"]
    run = dict(id="run_art", acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
               game_production=dict(mode="agent", gates=["visual"], playtest_polish=True, silent=True))
    ctx = ToolContext(service, pid, role="web_engineer", run_id=run["id"], task_id="task_art", state=dict(run))
    route = grid_route("mobile")

    async def execute():
        nonlocal target, score
        first, _ = await playtest.record_playtest(ctx, route)
        assert first["ok"], first["errors"]
        target = next(shot["file"] for shot in first["screenshots"] if shot["step_index"] == 2)
        args = playtest.VisualReviewArgs(evidence_id=first["id"], focus="辨认目标")
        result = await playtest.review_playtest(ctx, args)
        assert not result.images and json.loads(result.text)["art_direction"]["status"] == "first"
        assert json.loads(result.text)["style_check"]["missing"] == ["character", "vfx"]
        initial = record_agent_champion_checkpoint(run, store, pid, label="原版", round_no=1, state=ctx.state)
        before_review = copy.deepcopy(run)
        store.write_game_file(pid, "style.css", store.read_game_file(pid, "style.css") + "\nbody{filter:contrast(1.2)}")
        later, _ = await playtest.record_playtest(ctx, route)
        assert later["ok"], later["errors"]
        score = 2
        args.evidence_id = later["id"]
        result = await playtest.review_playtest(ctx, args)
        assert json.loads(result.text)["art_direction"]["status"] == "preferred"
        updated = record_agent_champion_checkpoint(run, store, pid, label="改版", round_no=2, state=ctx.state)
        assert initial["promoted"] and updated["promoted"] and updated["art_comparison"]["status"] == "preferred"
        assert "art_direction" not in playtest.verify_playtest_files(store, pid, later)["visual_review"]
        raw = store.project_dir(pid) / first["directory"] / target
        raw.write_bytes(raw.read_bytes() + b"changed")
        invalid = record_agent_champion_checkpoint(before_review, store, pid, label="旧帧已损坏", round_no=2, state=ctx.state)
        assert not invalid["promoted"] and invalid["art_comparison"]["status"] == "unverified"
        result = await playtest.review_playtest(ctx, args)
        assert not result.images and json.loads(result.text)["art_direction"]["status"] == "unverified"
        target = later["screenshots"][0]["file"]
        args.frame_files = [target]
        ctx.budget_phase = "verify"
        result = await playtest.review_playtest(ctx, args)
        assert "art_direction" not in json.loads(result.text)
        report = playtest.verify_playtest_files(store, pid, later)
        assert len(report["visual_review"]["frames"]) > 1 and not gameplay_rubric(report)
        assert len(service.model.requests) == 4

    asyncio.run(execute())


def test_scripted_agent_can_fix_hud_only_signal_without_vision_or_extra_pages(services):
    page = '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
    <svg width="340" height="240" viewBox="0 0 340 240">
      <rect width="340" height="240" fill="#163650"/>
      <path id="sail" d="M130 160 L190 55 V160Z" fill="#ffeeae"/>
    </svg><p data-rj-hud id="tide">Low water</p><button id="wait" style="padding:24px;font-size:13px">Wait</button>
    <script>let high = false;
    window.__ruojingInspect = () => ({phase:'playing',high});
    document.getElementById('wait').onclick = () => {
      high = true;
      document.getElementById('tide').textContent='High water';
    };</script>'''
    route = PlayScenario(name="潮位", device="mobile", seed=7, steps=[
        dict(action="touch", selector="#wait", purpose="core", label="等潮", capture=True,
             expect=dict(path="high", area="controls", value=True))])
    fix = "high = true; document.getElementById('sail').setAttribute('transform','translate(0 -30)');"
    calls = [call("play_game", **route.model_dump()), call("read_file", path="index.html"),
             call("edit_file", path="index.html", edits=[dict(old="high = true;", new=fix)]),
             call("play_game", **route.model_dump())]

    def script(messages, tools):
        done = tool_results(messages)
        if len(done) == 1 and "unchanged_scene" not in done[0]:
            return reply("未发现信号问题")
        return reply("同路线已复验") if len(done) == len(calls) else reply("", calls[len(done)])

    service = services(script)
    project = service.storage.create_project("潮位", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.storage.write_game_file(pid, "index.html", page)
    ctx = ToolContext(service, pid, run_id="run_sail", task_id="sail", role="web_engineer", state=dict(
        acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
        game_production=dict(mode="agent", gates=[], playtest_polish=True, silent=True)))
    agent = Agent(service.roles[ctx.role], service.model, registry, ctx, system="检查潮位变化的反馈。")
    result = asyncio.run(agent.run("只修画面，不修改规则。"))
    assert result.status == "completed", result.text
    first, repaired = ctx.state["playtests"].values()
    assert first["polish"]["focus"]["field"] == "high"
    assert first["polish"]["small_text"]["id"] == "wait" and first["polish"]["small_text"]["px"] == 13
    assert repaired["polish"]["focus"]["kind"] == "small_text"
    assert first["screenshots"][0]["sha256"] != first["screenshots"][1]["sha256"]
    comparison = repaired["polish"]["comparison"]
    assert comparison["status"] == "matched" and comparison["scene_identical"] == [True, False]
    assert first["revision"] != repaired["revision"] and playtest.used_playtest_pages(ctx.state) == 2
    assert len(service.model.requests) == len(calls) + 1 and "data:image" not in json.dumps(service.model.requests)
