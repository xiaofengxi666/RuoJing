import asyncio

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.runtime.team import MAX_PLAN_REVISIONS, Team

QUESTION = dict(id="style", question="美术风格选哪种？", options=["像素风", "扁平卡通", "霓虹线条"], recommended=0,
                reason="像素风最适合小体量")


def plan(summary):
    return dict(summary=summary, questions=[QUESTION], tasks=[
        dict(id="design", role="designer", title="GDD", instructions="写 GDD"),
        dict(id="game", role="web_engineer", title="实现", instructions="写代码", depends_on=["design"]),
    ])


def make_script(briefs):
    """The producer plans; every other expert blocks so the run stays alive after approval."""
    def script(messages, tools):
        if role_of(messages).startswith("制作人"):
            if tool_results(messages):
                return reply("ok")
            brief = messages[1]["content"]
            briefs.append(brief)
            version = brief.count("这是第") and int(brief.split("这是第 ")[1].split(" ")[0]) or 1
            return reply("", call("submit_plan", **plan(f"第 {version} 版方案")))
        return None
    return script


async def blocking_chat_for_experts(svc):
    original = svc.model.chat
    gate = asyncio.Event()

    async def chat(messages, tools=None, **kwargs):
        if not role_of(messages).startswith("制作人"):
            await gate.wait()
        return await original(messages, tools, **kwargs)
    svc.model.chat = chat


async def until(predicate, timeout=5):
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


def test_plan_waits_for_approval_and_revises_with_answers(services):
    briefs = []
    svc = services(make_script(briefs))
    pid = svc.storage.create_project("review", "web", "2d")["id"]
    events = []

    async def main():
        await blocking_chat_for_experts(svc)
        team = Team(svc)
        run = team.start(pid, "做一个躲避小游戏", review_plan=True)
        await until(lambda: run["status"] == "awaiting_approval")
        view = team.proposal_view(run)
        assert view["round"] == 1 and view["summary"] == "第 1 版方案" and view["questions"][0]["id"] == "style"
        assert run["tasks"] == [] and run["phase"] == "review"
        assert "questions 中提出最多 3 个选择题" in briefs[0]
        with pytest.raises(ValueError, match="等待确认"):
            team.steer(run["id"], "加个 Boss", "req1")

        # A non-recommended answer turns "approve" into a revision.
        decision = team.decide_plan(run["id"], "approve", answers={"style": 2})
        assert decision["action"] == "revise" and "霓虹线条" in decision["feedback"]
        await until(lambda: run["status"] == "awaiting_approval" and run["proposal"]["round"] == 2)
        assert "这是第 2 版计划" in briefs[1] and "霓虹线条" in briefs[1] and "第 1 版方案" in briefs[1]
        assert "plan:r2" in run["session_usage"]
        assert run["proposal"]["history"][0]["summary"] == "第 1 版方案"

        team.decide_plan(run["id"], "approve")
        await until(lambda: run["phase"] == "tasks" and run["status"] == "running")
        assert run["plan_summary"] == "第 2 版方案" and "proposal" not in run
        assert {"design", "game"} <= {t["id"] for t in run["tasks"]}
        assert run["acceptance"]
        events.extend(e["type"] for e in svc.bus.history(run["id"]))
        assert await team.cancel(run["id"])
        return run

    run = asyncio.run(main())
    assert run["status"] == "cancelled"
    assert events.index("plan.proposed") < events.index("plan.decided") < events.index("plan.created")


def test_decisions_are_validated_and_revisions_are_bounded(services):
    briefs = []
    svc = services(make_script(briefs))
    pid = svc.storage.create_project("bounded", "web", "2d")["id"]

    async def main():
        await blocking_chat_for_experts(svc)
        team = Team(svc)
        run = team.start(pid, "做一个小游戏", review_plan=True)
        await until(lambda: run["status"] == "awaiting_approval")
        for kwargs, message in ((dict(action="revise"), "修改意见"), (dict(action="approve", answers={"x": 0}), "不存在"),
                                (dict(action="approve", answers={"style": 3}), "选项无效"),
                                (dict(action="delete"), "未知")):
            with pytest.raises(ValueError, match=message):
                team.decide_plan(run["id"], **kwargs)
        # Choosing the recommended option is plain approval material, not a revision request.
        with pytest.raises(ValueError, match="修改意见"):
            team.decide_plan(run["id"], "revise", answers={"style": 0})
        for round_no in range(1, MAX_PLAN_REVISIONS + 1):
            team.decide_plan(run["id"], "revise", feedback=f"第 {round_no} 次修改")
            await until(lambda: run["status"] == "awaiting_approval" and run["proposal"]["round"] == round_no + 1)
        with pytest.raises(ValueError, match="请批准当前计划"):
            team.decide_plan(run["id"], "revise", feedback="再改一次")
        assert len(briefs) == MAX_PLAN_REVISIONS + 1
        assert await team.cancel(run["id"])
        with pytest.raises(ValueError, match="没有等待确认"):
            team.decide_plan(run["id"], "approve")
        return run

    assert asyncio.run(main())["status"] == "cancelled"


def test_waiting_plan_survives_restart_without_replanning(services):
    briefs = []
    svc = services(make_script(briefs))
    pid = svc.storage.create_project("restart", "web", "2d")["id"]

    async def first():
        team = Team(svc)
        run = team.start(pid, "做一个小游戏", review_plan=True)
        await until(lambda: run["status"] == "awaiting_approval")
        await team.shutdown()
        return run["id"]

    rid = asyncio.run(first())
    assert svc.storage.find_run(rid)["status"] == "interrupted" and len(briefs) == 1

    async def second():
        await blocking_chat_for_experts(svc)
        team = Team(svc)
        await team.restore()
        run = team.runs[rid]
        await until(lambda: run["status"] == "awaiting_approval")
        assert run["proposal"]["round"] == 1 and len(briefs) == 1
        team.decide_plan(rid, "approve")
        await until(lambda: run["phase"] == "tasks")
        assert await team.cancel(rid)

    asyncio.run(second())


def test_revised_plan_uses_feedback_to_find_methods_in_the_original_snapshot(services):
    svc = services(make_script([]))
    pid = svc.storage.create_project('断桥与机关', 'web', '2d')['id']
    jump, puzzle = 'craft-jump-feel', 'craft-puzzle-clues'
    svc.library.toggle_pack_skills([jump, puzzle], True)

    async def exercise():
        team = Team(svc)
        run = team.start(pid, '起跳滞空', review_plan=True, expert_roles=['designer', 'web_engineer'])
        try:
            await until(lambda: run['status'] == 'awaiting_approval')
            original = svc.model.requests[-1]['messages'][0]['content']
            svc.library.toggle_pack_skills([puzzle], False)
            team.decide_plan(run['id'], 'revise', feedback='补足谜题线索')
            await until(lambda: run['status'] == 'awaiting_approval' and run['proposal']['round'] == 2)
            revised = svc.model.requests[-1]['messages'][0]['content']
            assert jump in original and puzzle not in original
            assert puzzle in revised and jump not in revised
            assert not run.get('skill_loads')
        finally:
            await team.cancel(run['id'])

    asyncio.run(exercise())


def test_without_review_questions_are_dropped_and_run_proceeds(services):
    briefs = []
    svc = services(make_script(briefs))
    pid = svc.storage.create_project("direct", "web", "2d")["id"]

    async def main():
        await blocking_chat_for_experts(svc)
        team = Team(svc)
        run = team.start(pid, "做一个小游戏")
        await until(lambda: run["phase"] == "tasks")
        assert "questions 中提出" not in briefs[0] and "proposal" not in run and team.proposal_view(run) is None
        assert await team.cancel(run["id"])

    asyncio.run(main())


def test_plan_decision_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    from conftest import creator_client
    with creator_client(monkeypatch) as creator:
        pid = creator.post("/api/projects", json={"name": "接口", "engine": "web", "dimension": "2d"}).json()["id"]
        team = creator.app.state.team
        team.runs["run_x"] = {"id": "run_x", "project_id": pid, "status": "running"}
        try:
            response = creator.post("/api/runs/run_x/plan", json={"action": "approve"})
            assert response.status_code == 409 and "没有等待确认" in response.json()["detail"]
            assert creator.post("/api/runs/run_x/plan", json={"action": "skip"}).status_code == 422
            assert creator.get("/api/runs/run_x").json()["plan_proposal"] is None
        finally:
            team.runs.clear()
        assert creator.post("/api/runs/run_missing/plan", json={"action": "approve"}).status_code == 404
