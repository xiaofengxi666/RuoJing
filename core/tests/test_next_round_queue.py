import asyncio

import pytest

from conftest import reply
from ruojing.runtime.rollout import RunPaused
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


def enqueue(team, previous, prompt):
    body = RunInput(prompt=prompt, conversation_id=previous["conversation_id"],
                    queue_after_run_id=previous["id"], mode="expert", role="designer")
    return team.gateway.submit(previous["project_id"], body, request_id=prompt)


def test_followups_wait_through_pause_and_run_in_submission_order(services):
    svc = services(lambda *_: reply("完成"))
    pid = svc.storage.create_project("独立轮次", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        visits = []

        async def work(run):
            visits.append(run["prompt"])
            if len(visits) == 1:
                raise RunPaused("暂停以供核对", "user_pause")
            team._set_status(run, "completed")

        team._execute_project = work
        first = team.start(pid, "制作角色")
        await team.active[first["id"]]
        assert first["status"] == "interrupted"
        second = enqueue(team, first, "调整界面")
        third = enqueue(team, first, "加入音效")
        assert enqueue(team, first, "调整界面")["id"] == second["id"]
        await asyncio.sleep(0)
        assert visits == ["制作角色"]
        assert second["status"] == third["status"] == "queued"
        assert first["steering"] == []
        team.resume(first["id"])
        await asyncio.wait_for(asyncio.gather(*team.active.values()), timeout=10)
        assert visits == ["制作角色", "制作角色", "调整界面", "加入音效"]
        for run in (second, third):
            saved = svc.storage.find_run(run["id"])
            assert saved["status"] == "completed" and saved["queue_after_run_id"] == first["id"]

    asyncio.run(scenario())


def test_restored_followup_waits_for_predecessor_and_skips_cancelled_middle(services):
    svc = services(lambda *_: reply("完成"))
    pid = svc.storage.create_project("队列重启", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)

        async def pause(_run):
            raise RunPaused("等待手动恢复", "user_pause")

        team._execute_project = pause
        first = team.start(pid, "修改角色")
        await team.active[first["id"]]
        discarded = enqueue(team, first, "删除关卡")
        retained = enqueue(team, first, "调整画面")
        await asyncio.sleep(0)
        assert await team.cancel(discarded["id"])
        await team.shutdown()

        restored = Team(services(lambda *_: reply("完成")))
        visits = []

        async def work(run):
            visits.append(run["id"])
            restored._set_status(run, "completed")

        restored._execute_project = work
        await restored.restore()
        await asyncio.sleep(0)
        assert set(restored.active) == {retained["id"]}
        assert restored.get(retained["id"])["status"] == "queued"
        assert restored.get(discarded["id"])["status"] == "cancelled"
        assert not visits
        pending = restored.active[retained["id"]]
        assert await restored.cancel(first["id"])
        await asyncio.wait_for(pending, timeout=10)
        assert visits == [retained["id"]]
        assert restored.get(retained["id"])["status"] == "completed"

    asyncio.run(scenario())


def test_followup_requires_a_predecessor_from_the_same_chat_and_project(services):
    svc = services(lambda *_: reply("完成"))
    pid = svc.storage.create_project("角色设计", "web", "2d")["id"]
    other = svc.storage.create_project("独立游戏", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        first = team.start(pid, "初次制作")
        other_chat = svc.storage.conversations.create(pid)["active_id"]
        foreign_chat = svc.storage.conversations.active_id(other)
        for project_id, chat_id in ((pid, other_chat), (other, foreign_chat), (pid, None)):
            with pytest.raises(ValueError, match="同一项目和聊天"):
                team.gateway.submit(project_id, RunInput(prompt="后续音效", conversation_id=chat_id,
                                                         queue_after_run_id=first["id"]))
        assert set(team.active) == {first["id"]}
        assert await team.cancel(first["id"])

    asyncio.run(scenario())
