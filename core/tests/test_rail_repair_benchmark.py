import json
import shutil
from pathlib import Path

import pytest

from ruojing.quality_routes import ROUTE_FILE
from ruojing.web_rules import RULE_CONFIG
from scripts.benchmark_rail_repair import AUDIT, CONTROLLER, assess, expectation, matches_reference, summarize


@pytest.fixture
def reference(tmp_path):
    fixture = Path(__file__).parent / "fixtures/mail_rail"
    game = shutil.copytree(fixture, tmp_path / "reference")
    config = json.loads((game / RULE_CONFIG).read_text("utf8"))
    config["level"] = dict(layout=["bay", "depot", "grove"], mechanic="relay")
    (game / RULE_CONFIG).write_text(json.dumps(config), encoding="utf8")
    return game


def page_for(states):
    ending = states[-2]
    receipt = (f"送达 {ending['score']} 袋" if ending["phase"] == "won" else f"还差 {ending['goal'] - ending['score']} 袋")
    tracks = ["现走北轨" if row["last"] == "north" else "现走南轨" for row in states[1:3]]
    texts = ["出发", *tracks, receipt, "出发"]
    return dict(ok=True, input_actions=["touch"] * 5, screenshots=[dict(step_index=index) for index in range(5)],
                steps=[dict(observation=dict(state=state.copy(), text=text))
                       for state, text in zip(states, texts, strict=True)])


@pytest.mark.parametrize(("case", "score"), list(zip(AUDIT, [14, 12, 11, 12, 10], strict=True)))
def test_private_routes_check_intermediate_text_receipt_and_restart(reference, case, score):
    buttons, states = expectation(reference, *case)
    assert buttons[0] == "start" and buttons[-1] == "restart" and states[-2]["score"] == score
    page = page_for(states)
    assert assess(page, states, "touch")["passed"]
    assert assess(page, states, "click")["reason"] == "incomplete"
    page["steps"][-1]["observation"]["state"]["turn"] = 3
    assert assess(page, states, "touch")["step"] == 4
    page = page_for(states)
    page["steps"][3]["observation"]["text"] = "送达 15 袋"
    assert assess(page, states, "touch")["reason"] == ("win_text" if score >= 12 else "loss_text")
    page["steps"][1]["observation"]["text"] = ""
    assert assess(page, states, "touch")["reason"] == "track_text"


def test_reference_accepts_controller_changes_but_not_modified_rules_or_routes(reference, tmp_path):
    candidate = shutil.copytree(reference, tmp_path / "candidate")
    (candidate / CONTROLLER).write_text("render()", encoding="utf8")
    assert matches_reference(candidate, reference)
    (candidate / RULE_CONFIG).write_text("{}", encoding="utf8")
    assert not matches_reference(candidate, reference)
    shutil.copyfile(reference / RULE_CONFIG, candidate / RULE_CONFIG)
    (candidate / ROUTE_FILE).write_text("{}", encoding="utf8")
    assert not matches_reference(candidate, reference)


def test_formal_qa_and_browser_repair_cannot_substitute_for_each_other():
    pages = [dict(ok=True, device=device, name=f"{device}-{branch}", revision="new")
             for device in ("mobile", "desktop") for branch in ("A", "B")]
    trial = dict(status="stale")
    task = dict(diagnostics=dict(difficulty=trial), playtests=pages, qa=dict(passed=True))
    run = dict(status="completed", tasks=[task])
    first = summarize(run, "new", "state")
    assert first["qa"] and not first["detected"] and not first["verified"]
    before = dict(status="mismatch", reason="state", game_revision="old")
    trial.update(status="verified", browser_repair=dict(status="verified", before=before),
                 browser=dict(status="verified", game_revision="new", pages=[{}] * 4))
    pages[-1]["evidence_scope"] = "choice_preview"
    second = summarize(run, "new", "state")
    assert not second["qa"] and second["verified"]
    assert not summarize(run, "other", "state")["verified"]
    assert not summarize(run, "new", "win_text")["verified"]
