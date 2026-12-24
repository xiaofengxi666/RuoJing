"""Separate candidate revisions, evidence retries and recovery checkpoints."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.benchmark import FIXTURE
from ruojing.delivery import current_delivery
from ruojing.runtime import candidate_review
from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT
from ruojing.verification import TOOLS
from test_candidate_review import edit, execute, start_route
from test_free_delivery import GAME, route, run_game


@pytest.mark.parametrize("fresh", [False, True])
def test_restored_working_copy_needs_a_new_target_check(services, fresh):
    turns = [start_route(), reply("", call("read_file", path="src/main.js")),
             edit("phase = 'playing'", "phase = 'broken'", "src/main.js"), start_route()]
    if fresh:
        turns.append(start_route())
    svc = services(lambda *_: turns.pop(0) if turns else reply("请验收恢复后的版本"))
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "确认开始游戏的操作逻辑")
    task, = run["tasks"]
    original, failed, *rechecks = task["playtests"]
    recovery, = run["champion"]["restores"]
    assert recovery["requires_recheck"] and recovery["from_revision"] == failed["revision"]
    assert original["revision"] == recovery["restored_revision"] == svc.storage.game_revision(run["project_id"])
    assert run["retired_playtests"] == [original["id"]]
    final = task["diagnostics"]["candidates"][-1]
    assert final["evidence"] == [r["id"] for r in rechecks]
    assert final["delivery_eligible"] is fresh
    assert current_delivery(svc.storage, run["project_id"])["accepted"] is fresh, run["error"]


@pytest.mark.parametrize("mode", ["success", "last_call", "missing", "write"])
def test_third_submission_can_only_add_evidence(services, mode):
    source = (FIXTURE / "src/main.js").read_text("utf-8") + "\n// recovered\n"
    turns = [reply("", call("read_file", path="src/main.js"))]
    for version in ("const broken1=;", "const broken2=;", source):
        turns.extend([reply("", call("write_file", path="src/main.js", content=version)), reply("提交本版")])
    readonly = []

    def script(messages, tools):
        if turns:
            return turns.pop(0)
        readonly.append({t["function"]["name"] for t in tools})
        if len(readonly) == 1:
            assert "仅可对同一快照补测一次" in str(messages)
            if mode == "write":
                return reply("", call("write_file", path="src/main.js", content="const fourth = true;"))
            if mode in {"success", "last_call"}:
                return start_route()
        return reply("补测结束")

    svc = services(script)
    svc.settings.update({"llm": {"vision_model": ""}})
    if mode == "last_call":
        svc.settings.update({"agent": {"max_steps": 8}})
    run = execute(svc, "修复开始游戏的操作逻辑")
    task, = run["tasks"]
    assert readonly and all("play_game" in names and names <= TOOLS for names in readonly)
    assert len(readonly) <= 2
    if mode == "last_call":
        assert len(readonly) == 1 and len(svc.model.requests) == 8
    first, second, final = task["diagnostics"]["candidates"]
    assert [first["round"], second["round"], final["round"]] == [1, 2, 3]
    assert [first["repairs"], second["repairs"], final["repairs"]] == [0, 1, 2]
    assert svc.storage.read_game_file(run["project_id"], "src/main.js") == source
    assert final["revision"] == svc.storage.game_revision(run["project_id"])
    assert final["snapshot"] == "candidate_" + final["revision"]
    assert final["final_recheck"] and final["rechecks"] == 1
    assert [a["status"] for a in final["assessments"]] == ["incomplete", final["status"]]
    passed = mode in {"success", "last_call"}
    assert final["delivery_eligible"] is passed
    assert task["termination_reason"] == ("verified_delivery" if passed else "candidate_limit"), run["error"]
    assert current_delivery(svc.storage, run["project_id"])["accepted"] is passed
    if passed:
        assert final["evidence"] and final["assessments"][0]["evidence"] == []
        for change in (dict(delivery_eligible=False), dict(evidence=[]), dict(status="returned")):
            altered = deepcopy(task)
            altered["diagnostics"]["candidates"][-1].update(change)
            assert candidate_review.verify_increment(svc.storage, run, altered)[0] == "incomplete"


@pytest.mark.parametrize("first_play", [True, False])
def test_final_free_creation_preview_cannot_open_another_repair_turn(services, first_play):
    turns = []
    for version in ("const broken1=;", "const broken2=;", GAME):
        turns.append(reply("", call("write_file", path="src/main.js", content=version)))
        if version == GAME and first_play:
            turns.append(reply("", route("desktop"), route("mobile")))
        turns.append(reply("提交本版"))
    seen, reviewed = [], []

    def script(messages, tools):
        if not tools:
            reviewed.append(messages)
            return reply('{"observations":"游戏按钮可见。","limitations":"只看截图。","issues":[]}')
        if turns:
            return turns.pop(0)
        seen.append({tool["function"]["name"] for tool in tools})
        if not first_play and len(seen) == 1:
            return reply("", route("desktop"), route("mobile"))
        return reply("补测完成")

    svc = services(script)
    svc.settings.update(dict(llm=dict(model="gpt-4o-mini", vision_model="qwen-vl-max", model_limits=[])))
    run = run_game(svc)
    assert all(names <= TOOLS for names in seen), seen
    assert bool(seen) is not first_play and len(reviewed) == 2
    assert current_delivery(svc.storage, run["project_id"])["accepted"], run["error"]
    first, second, final = run["tasks"][0]["diagnostics"]["candidates"]
    assert final["round"] == 3 and final["rechecks"] == int(not first_play)
    assert final["delivery_eligible"] and [first["status"], second["status"]] == ["incomplete"] * 2


@pytest.mark.parametrize("obstacle", ["pages", "undo_pages", "time", "steps", "tokens", "changed", "repeat", "failure", "none"])
def test_evidence_retry_is_bounded_by_existing_budget(monkeypatch, obstacle):
    state = dict(step=5, route_budget_exhausted=obstacle == "tokens")
    ctx = SimpleNamespace(state=dict(acceptance={}, used_playtest_pages=PLAYTEST_PAGE_LIMIT if obstacle.endswith("pages") else 4))
    candidate = dict(revision="r3", round=3, contract_hash=contract_hash({}), final_recheck=obstacle == "repeat",
                     findings=[dict(area="undo" if obstacle == "undo_pages" else "target", level="unverified"),
                               dict(area="visual", level="P1" if obstacle == "failure" else "P2")])
    result = SimpleNamespace(diagnostics=dict(candidates=[candidate]))

    def budget():
        if obstacle == "time":
            raise TimeoutError

    agent = SimpleNamespace(ctx=ctx, result=result, execution=state, max_steps=4 if obstacle == "steps" else 9,
                            _check_budget=budget, _checkpoint=lambda: None)
    monkeypatch.setattr(candidate_review, "_current", lambda *_: obstacle != "changed")
    monkeypatch.setattr("ruojing.runtime.free_delivery.feedback", lambda *_: None)
    if obstacle == "time":
        with pytest.raises(TimeoutError):
            candidate_review.offer_final_recheck(agent, "待验证")
    else:
        assert candidate_review.offer_final_recheck(agent, "待验证") is (obstacle == "none")
    assert ("candidate_recheck" in state) is (obstacle == "none")
