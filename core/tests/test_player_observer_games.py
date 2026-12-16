"""Repeatable Chromium probes of the observer boundary. No remote model or human vote."""
import asyncio
from pathlib import Path

import pytest

from ruojing.engines.web import PRODUCTION_KIT, VENDOR_DIR
from ruojing.player_prediction import candidates, compare, parse_predictions, read_screen
from ruojing.playtesting import PlayScenario
from ruojing.tools.playtest import record_playtest, verified_playtest_report
from test_player_observer import answer, archived, forecast, run_audit  # noqa: F401


CORE = Path(__file__).resolve().parents[1]
CLOUD = CORE.parent / "docs/studies/mind-depth-20261215/game"
ICE = CORE / "benchmarks/ice-post"


def install(ctx, folder):
    if not ctx.services.engine_for(ctx.project).browser():
        pytest.skip("Chromium unavailable")
    for source in folder.iterdir():
        if source.is_file():
            ctx.services.storage.write_game_bytes(ctx.project_id, source.name, source.read_bytes())
    ctx.state["game_production"]["gates"] = []
    ctx.state["acceptance"]["criteria"] = []


def key(code, **meta):
    return dict(action="key", label=code, key=code, **meta)


def play(ctx, *steps, device="desktop"):
    scenario = PlayScenario(name="首见操作", device=device, seed=816, steps=list(steps))
    entry, _ = asyncio.run(record_playtest(ctx, scenario))
    assert entry["ok"], entry["errors"]
    store, pid = ctx.services.storage, ctx.project_id
    report = verified_playtest_report(store, pid, entry["id"], entry["report_sha"])
    (i, shot), = candidates(report)
    assert i == len(steps) - 1
    return report, read_screen(store, pid, report, shot)


def test_cloud_post_isolates_hidden_labels_and_internal_state(archived):
    agent, _ = archived
    ctx = agent.ctx
    install(ctx, CLOUD)
    store, pid = ctx.services.storage, ctx.project_id
    for module in PRODUCTION_KIT:
        store.write_game_bytes(pid, f"vendor/{module}", (VENDOR_DIR / module).read_bytes())
    # Test copies only. Stop decorative drift to make individual pixels comparable.
    css = (CLOUD / "style.css").read_text("utf-8") + "\n*{animation:none!important}#balloon{translate:none!important}"
    store.write_game_bytes(pid, "style.css", css.encode())
    start = key("Enter", capture=True, duration_ms=300)
    send = key("Digit1", purpose="core", duration_ms=1500)
    first, visible = play(ctx, start, send)
    second, same = play(ctx, start, key("Digit2", purpose="core", duration_ms=1500))
    assert first["steps"][0]["observation"]["state"]["next"] == 5
    assert visible.messages() == same.messages()
    ctx.services.model.script = lambda *_: answer(forecast("Digit1"), forecast("Digit2", after=2))
    audit = run_audit(agent)
    assert audit["source"]["input_sha256"] == visible.fingerprint()
    assert ctx.services.model.requests[0]["messages"] == visible.messages()
    assert [(s["key"], s["before"], s["after"]) for s in audit["observations"]] == [
        ("Digit1", 1, 0), ("Digit2", 1, 2)]
    assert second["steps"][-1]["observation"]["state"]["fuel"] == 2
    original = (CLOUD / "main.js").read_text("utf-8")
    modified = original.replace("next:mail[n+1]??null", "next:999").replace('"下站"+mail[n+1]+"封"', '"隐藏答案999封"')
    assert "隐藏答案999封" in modified
    store.write_game_bytes(pid, "main.js", modified.encode())
    changed, hidden = play(ctx, start, send)
    assert changed["steps"][0]["observation"]["state"]["next"] == 999
    assert hidden.messages() == visible.messages()
    store.write_game_bytes(pid, "main.js", original.encode())
    store.write_game_bytes(pid, "style.css", (css + "\n#next b{visibility:hidden!important}").encode())
    masked, obscured = play(ctx, start, send)
    assert masked["steps"][0]["observation"]["state"]["next"] == 5
    assert obscured.fingerprint() != visible.fingerprint()


def test_ice_post_distinguishes_soft_snow_hard_ice_and_another_layout(archived):
    agent, _ = archived
    ctx = agent.ctx
    install(ctx, ICE)
    snow = [key("Enter", capture=True)]
    ice = [key("Enter"), key("Space", capture=True)]
    right = key("ArrowRight", purpose="core", duration_ms=500)
    soft, view = play(ctx, *snow, right)
    hard, frozen = play(ctx, *ice, right)
    assert view.fingerprint() != frozen.fingerprint()
    prediction = parse_predictions(answer(forecast("ArrowRight", before=0, after=1, field="position")))
    assert compare(soft, 1, prediction)["status"] == "match"
    assert compare(hard, 2, prediction)["status"] == "different"
    assert compare(hard, 2, prediction)["after"] == 3
    next_route = [key("Enter"), key("Space"), key("ArrowRight"), key("ArrowUp"), key("Enter", capture=True)]
    later, new_view = play(ctx, *next_route, right)
    assert new_view.fingerprint() != view.fingerprint()
    assert later["steps"][-2]["observation"]["state"]["level"] == 1
    assert compare(later, 5, prediction)["after"] == 1
    assert later["steps"][-1]["observation"]["state"]["destination"] == 1


def test_phone_touch_is_matched_only_to_the_button_in_the_original_view(archived):
    agent, _ = archived
    ctx = agent.ctx
    install(ctx, ICE)
    report, _ = play(ctx, dict(action="touch", selector="#start", label="开局", capture=True),
                     dict(action="touch", selector="#right", label="向右", purpose="core"), device="mobile")
    row = report["steps"][1]
    left, top, right, bottom = row["input_button"]
    point = [round((left + right) / 2), round((top + bottom) / 2)]
    # This fixture exercises the geometry join, not visual inference.
    item = dict(cue="右侧按钮", effect="滑到第一格", point=point, number=dict(field="position", before=0, after=1))
    assert compare(report, 1, parse_predictions(answer(item)))["status"] == "match"
    assert compare(report, 1, parse_predictions(answer(dict(item, point=[0, 0]))))["status"] == "unplayed"
    assert compare(report, 1, parse_predictions(answer(item, dict(item, point=[point[0]+1, point[1]]))))["status"] == "ambiguous"
