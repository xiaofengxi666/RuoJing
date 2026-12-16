import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing import web_navigation
from ruojing.runtime import tuning_review
from ruojing.runtime.team import Team
from ruojing.submissions import Submission
from ruojing.tuning_impact import TuningImpactRequest, tuning_impact
from test_canvas import creator
from test_plan_review import blocking_chat_for_experts, make_script, until
from test_tuning_impact import available, change, endpoint, studio


@pytest.mark.parametrize("staged", [False, True])
def test_tuning_approval_binds_snapshot_and_round_and_routes_by_role(services, monkeypatch, staged):
    briefs = []
    svc = services(make_script(briefs))
    svc.settings.update({"agent": {"staged_run_workspace": staged}})
    store = svc.storage
    pid = studio(store)
    store.memory.add(pid, "tuning:jump_speed 仅供作者对照的文字")
    if not web_navigation._runtime(svc.settings):
        pytest.skip("requires Node and TypeScript")

    async def main():
        await blocking_chat_for_experts(svc)
        team = Team(svc)
        original = change(store, pid)
        impact = await tuning_impact(svc, pid, TuningImpactRequest(**original))
        review = original | dict(snapshot=impact.snapshot)
        body = Submission(prompt="预查跳跃速度，保留旧版要求", review_plan=True, tuning_review=review)
        run = team.gateway.submit(pid, body, request_id="jump")
        rid = run["id"]
        try:
            await until(lambda: run["status"] in {"awaiting_approval", "failed"}, timeout=12)
            assert run["status"] == "awaiting_approval", run.get("error")
            assert not run["tasks"] and change(store, pid) == original
            proposal = team.proposal_view(run)
            assert proposal["tuning_impact"]["read_count"] == 2
            assert "仅供作者" not in str(proposal)
            assert "jump_speed >= 500" in briefs[0]
            with pytest.raises(ValueError, match="轮次"):
                team.decide_plan(rid, "approve")
            team.decide_plan(rid, "revise", "先保留首跳", review_hash=proposal["review_hash"])
            await until(lambda: run["status"] == "awaiting_approval" and run["proposal"]["round"] == 2, timeout=12)
            token = team.proposal_view(run)["review_hash"]
            assert token != proposal["review_hash"]
            with pytest.raises(ValueError, match="轮次"):
                team.decide_plan(rid, "approve", review_hash=proposal["review_hash"])
            path = store.baselines.path(pid)
            saved = path.read_bytes()
            path.write_bytes(b"[]")
            with pytest.raises(ValueError, match="体验锁"):
                team.decide_plan(rid, "approve", review_hash=token)
            path.write_bytes(saved)
            source = store.game_dir(pid) / "index.html"
            saved = source.read_bytes()
            source.write_bytes(saved + b" ")
            with pytest.raises(ValueError, match="工程"):
                team.decide_plan(rid, "approve", review_hash=token)
            source.write_bytes(saved)
            if staged:
                staged_file = Path(run["staged_candidate"]) / "index.html"
                staged_file.write_bytes(saved + b" ")
                with pytest.raises(ValueError, match="工程"):
                    team.decide_plan(rid, "approve", review_hash=token)
                staged_file.write_bytes(saved)
            assert not run["tasks"]
            team.decide_plan(rid, "approve", review_hash=token)
            await until(lambda: run["phase"] == "tasks" and run["status"] == "running")
            assert run["approved_review_hash"] == token
            contexts = {t["role"]: team._brief(run, t).split("# 调参预查", 1)[-1].split("\n")[2]
                        for t in run["tasks"] if t["role"] in {"designer", "web_engineer"}}
            assert "index.html" in contexts["web_engineer"] and '"line":42' in contexts["web_engineer"]
            assert "land" in contexts["designer"] and "index.html" not in contexts["designer"]
            qa = tuning_review.impact_brief(team._ctx(run, None, "qa"), run)
            assert "lost" in qa and "index.html" not in qa and "Space" in qa and '"duration_ms":300' in qa
            assert not tuning_review.impact_brief(SimpleNamespace(role="artist"), run)
            disabled = SimpleNamespace(role="web_engineer", roles={"web_engineer": SimpleNamespace(tools=[])})
            assert not tuning_review.impact_brief(disabled, run)
            monkeypatch.setattr(tuning_review.permissions, "evaluate", lambda ctx, name, args:
                                SimpleNamespace(action="deny" if args["path"] == "index.html" else "allow"))
            filtered = tuning_review.impact_brief(team._ctx(run, "game", "web_engineer"), run)
            assert "index.html" not in filtered and "land" not in filtered
        finally:
            await team.cancel(rid)

    asyncio.run(main())


def test_tuning_review_api_rejects_drift_and_incompatible_mode(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    original = change(store, pid)
    impact = creator.post(endpoint(pid), json=original).json()
    body = dict(prompt="调参预查", tuning_review=original | dict(snapshot=impact["snapshot"]))
    runs = f"/api/projects/{pid}/runs"
    assert creator.post(runs, json=body).status_code == 400
    assert creator.post(runs, json=body | dict(mode="agent", review_plan=True)).status_code == 400
    store.memory.add(pid, "tuning:jump_speed 不得影响首跳")
    assert creator.post(runs, json=body | dict(review_plan=True)).status_code == 409
    assert not store.list_runs(pid)
