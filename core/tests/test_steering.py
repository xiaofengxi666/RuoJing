import asyncio
import json
from threading import Event

import pytest
from pydantic import BaseModel

from conftest import call, reply, role_of, tool_results
from ruojing.events import EventBus
from ruojing.runtime.agent import Agent
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolRegistry, registry


def test_input_arriving_during_inference_discards_unexecuted_tool_decision(services):
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("steer", "web", "2d")["id"]
    reg, writes, queue, requests = ToolRegistry(), [], [], []

    class Args(BaseModel):
        pass

    @reg.register("write", "mutation", Args)
    async def write(ctx, args):
        writes.append(1)
        return "written"

    async def main():
        entered, release = asyncio.Event(), asyncio.Event()

        async def chat(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            if len(requests) == 1:
                entered.set()
                await release.wait()
                return reply("", call("write"))
            return reply("已按新要求完成")

        svc.model.chat = chat
        ctx = ToolContext(svc, pid, steering=lambda: queue)
        task = asyncio.create_task(Agent(Role("test", "test", "test", "", ["write"]), svc.model, reg, ctx, system="s").run("原始任务"))
        await asyncio.wait_for(entered.wait(), 5)
        queue.append(dict(id="one", seq=1, text="不要修改文件，只提供建议"))
        release.set()
        result = await asyncio.wait_for(task, 5)
        assert result.status == "completed"

    asyncio.run(main())
    assert writes == [] and len(requests) == 2
    assert "不要修改文件" in requests[-1][-1]["content"]
    assert not any(m.get("tool_calls") for m in requests[-1])


def test_tool_finishes_then_input_checkpoint_survives_restart_without_duplication(services):
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("restart input", "web", "2d")["id"]
    reg, writes, queue, requests = ToolRegistry(), [], [], []
    role = Role("test", "test", "test", "", ["write", "obsolete"])

    class Args(BaseModel):
        pass

    async def main():
        tool_entered, finish_tool, second_request = asyncio.Event(), asyncio.Event(), asyncio.Event()

        @reg.register("write", "mutation", Args)
        async def write(ctx, args):
            writes.append(1)
            tool_entered.set()
            await finish_tool.wait()
            return "written"

        @reg.register("obsolete", "mutation", Args)
        async def obsolete(ctx, args):
            writes.append("must not run")
            return "obsolete"

        async def chat(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            if len(requests) == 1:
                return reply("", call("write"), call("obsolete"))
            second_request.set()
            await asyncio.Event().wait()

        svc.model.chat = chat
        def agent():
            ctx = ToolContext(svc, pid, run_id="run_input", session_id="task:one", steering=lambda: queue)
            return Agent(role, svc.model, reg, ctx, system="s")
        running = asyncio.create_task(agent().run("original"))
        await asyncio.wait_for(tool_entered.wait(), 5)
        queue.append(dict(id="one", seq=1, text="保留文件并补充说明"))
        finish_tool.set()
        await asyncio.wait_for(second_request.wait(), 5)
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)

        async def resumed(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            return reply("done")
        svc.model.chat = resumed
        assert (await agent().run("original")).status == "completed"

    asyncio.run(main())
    assert writes == [1]
    assert sum("保留文件并补充说明" in str(m.get("content")) for m in requests[-1]) == 1
    outputs = [m for m in requests[-1] if m["role"] == "tool"]
    assert len(outputs) == 2 and outputs[1]["content"].startswith("未执行")


def test_team_accepts_durably_deduplicates_and_restores_queued_input(services, monkeypatch):
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("durable queue", "web", "2d")["id"]

    async def main():
        entered = asyncio.Event()
        async def blocked(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()
        svc.model.chat = blocked
        team = Team(svc)
        run = team.start(pid, "设计建议", "expert", "designer")
        await asyncio.wait_for(entered.wait(), 5)
        original_save = team._save
        def fail_save(run):
            raise OSError("disk full")
        monkeypatch.setattr(team, "_save", fail_save)
        with pytest.raises(OSError):
            team.steer(run["id"], "还未保存", "failed")
        assert not run["steering"]
        monkeypatch.setattr(team, "_save", original_save)
        item = team.steer(run["id"], "追加键盘操作规范", "retry-id")
        assert team.steer(run["id"], item["text"], "retry-id") == item
        with pytest.raises(ValueError):
            team.steer(run["id"], "不同内容", "retry-id")
        assert svc.storage.find_run(run["id"])["steering"] == [item]
        await team.shutdown()
        async def chat(messages, tools=None, **kwargs):
            assert "追加键盘操作规范" in str(messages)
            return reply("done")
        svc.model.chat = chat
        svc.bus = EventBus()
        restored = Team(svc)
        await restored.restore()
        await asyncio.wait_for(asyncio.gather(*list(restored.active.values())), 10)
        final = restored.get(run["id"])
        assert final["status"] == "completed", final["error"]
        assert len(final["steering"]) == 1 and final["steering"][0]["status"] == "scheduled"
        assert len(final["tasks"]) == 2
        assert restored.steer(run["id"], item["text"], "retry-id")["id"] == "retry-id"
        with pytest.raises(ValueError):
            restored.steer(run["id"], "已完成后的新要求", "new-id")

    asyncio.run(main())


@pytest.mark.usefixtures("scripted_playtesting")
def test_late_summary_input_creates_new_work_and_new_summary(services):
    from test_team import passing_build
    svc = services(team_script)
    svc.build = passing_build
    pid = svc.storage.create_project("late input", "web", "2d")["id"]

    async def main():
        summary_entered, release = asyncio.Event(), asyncio.Event()
        team = Team(svc)
        original = team._summarize
        async def summarize(run, project):
            # Summaries now use saved task facts without a model request. Keep
            # testing input at the actual summary boundary, not an LLM prompt.
            if not summary_entered.is_set():
                summary_entered.set()
                await release.wait()
            return await original(run, project)
        team._summarize = summarize
        run = team.start(pid, "制作小游戏", quality="low")
        await asyncio.wait_for(summary_entered.wait(), 30)
        stamp = run["tasks"][0]["finished_at"]
        team.steer(run["id"], "把键盘交互也纳入设计", "late")
        release.set()
        await asyncio.wait_for(team.active[run["id"]], 10)
        assert run["status"] == "completed", run["error"]
        assert run["tasks"][0]["finished_at"] == stamp
        assert run["steering"][0]["status"] == "scheduled"
        assert "changed" in run["steering"][0]["tasks"]
        assert "changed" in run["summary"]

    asyncio.run(main())


def team_script(messages, tools):
    role = role_of(messages)
    if role.startswith("制作人"):
        supplemental = "新增任务" in messages[1]["content"]
        name = "changed" if supplemental else "build"
        return reply("", call("submit_plan", summary="plan", tasks=[dict(id=name, role="web_engineer", title=name, instructions="实现")]))
    if role.startswith("QA"):
        if not tool_results(messages):
            return reply("", call("engine_validate"), call("engine_run"))
        return reply("", call("report_qa", passed=True, summary="通过", issues=[]))
    return reply("完成")


@pytest.mark.usefixtures("scripted_playtesting")
def test_team_supplement_keeps_completed_tasks_and_requires_fresh_qa(services):
    from test_team import passing_build
    svc = services(team_script)
    svc.build = passing_build
    pid = svc.storage.create_project("team steering", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        original = team._summarize
        injected = False
        before = {}
        async def summarize(run, project):
            nonlocal injected
            if not injected:
                injected = True
                before.update({t["id"]: t["finished_at"] for t in run["tasks"]})
                team.steer(run["id"], "补充手机操作说明", "mobile")
            return await original(run, project)
        team._summarize = summarize
        run = team.start(pid, "小游戏", quality="low")
        await asyncio.wait_for(team.active[run["id"]], 15)
        assert run["status"] == "completed", run["error"]
        tasks = {t["id"]: t for t in run["tasks"]}
        assert "changed" in tasks and tasks[run["final_qa_id"]]["qa"]["passed"]
        assert run["final_qa_id"] not in before
        assert all(tasks[key]["finished_at"] == stamp for key, stamp in before.items())
        assert run["recovery"] == dict(replans=0, fixes=0)

    asyncio.run(main())


def test_steering_api_validation_retry_and_terminal_conflict(tmp_path, monkeypatch):
    from test_api import client
    with client(tmp_path, monkeypatch) as http:
        async def blocked(*args, **kwargs):
            await asyncio.Event().wait()
        http.app.state.services.model.chat = blocked
        pid = http.post("/api/projects", json=dict(name="steering API", engine="web", dimension="2d")).json()["id"]
        run = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="设计建议", mode="expert", role="designer")).json()
        url = f"/api/runs/{run['id']}/steering"
        body = dict(text="增加触屏操作", request_id="request-1")
        accepted = http.post(url, json=body)
        assert accepted.status_code == 200
        repeated = http.post(url, json=body).json()
        assert {key: repeated[key] for key in ("id", "seq", "text", "created_at")} == {
            key: accepted.json()[key] for key in ("id", "seq", "text", "created_at")}
        assert http.post(url, json={**body, "text": "其他要求"}).status_code == 409
        for invalid in ({**body, "text": " "}, {**body, "text": "x" * 4001}, {**body, "request_id": "../x"}, {**body, "extra": True}):
            assert http.post(url, json=invalid).status_code == 422
        assert len(http.get(f"/api/runs/{run['id']}").json()["steering"]) == 1
        assert http.post("/api/runs/missing/steering", json=body).status_code == 404
        http.post(f"/api/runs/{run['id']}/cancel")
        assert http.post(url, json={**body, "request_id": "late"}).status_code == 409


def test_targeted_steering_api_validates_ownership_and_idempotency(tmp_path, monkeypatch):
    from test_api import client
    with client(tmp_path, monkeypatch) as http:
        entered = Event()

        async def blocked(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        http.app.state.services.model.chat = blocked
        pid = http.post("/api/projects", json=dict(name="synthetic targeted input", engine="web", dimension="2d")).json()["id"]
        run = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="设计建议", mode="expert", role="designer")).json()
        rid = run["id"]
        # Starting a run queues it. Only target a task once the expert is actually running.
        assert entered.wait(5)
        current = http.get(f"/api/runs/{rid}").json()
        target = current["tasks"][0]["id"]
        url = f"/api/runs/{rid}/steering"
        body = dict(text="补充角色配色", request_id="targeted", target_task_id=target)
        response = http.post(url, json=body)
        assert response.status_code == 200 and response.json()["target_task_id"] == target
        assert http.post(url, json=body).json() == response.json()
        assert http.post(url, json={**body, "target_task_id": None}).status_code == 409
        assert http.post(url, json={**body, "request_id": "invalid", "target_task_id": "another-run-task"}).status_code == 409
        assert http.post(url, json={**body, "request_id": "empty", "target_task_id": ""}).status_code == 422
        saved = http.app.state.services.storage.find_run(rid)
        assert saved["steering"][0]["target_task_id"] == target
        http.post(f"/api/runs/{rid}/cancel")


def test_steering_extends_agent_max_steps_budget(services):
    steering = []

    def script(messages, tools):
        done = len(tool_results(messages))
        if done == 2 and not steering:
            steering.append({"id": "s1", "seq": 1, "text": "继续补充更多步骤", "status": "queued"})
        return reply("", call("list_files")) if done < 6 else reply("顺利完成")

    svc = services(script)
    project = svc.storage.create_project("step bonus", "web", "2d")
    ctx = ToolContext(svc, project["id"], run_id="run_bonus", task_id="build", session_id="task:build")
    ctx.steering = lambda: steering
    # 初始 max_steps=3 在第 2 步收到 steering 后会自动扩充步数配额，顺利跑完 6 步。
    agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s", max_steps=3)
    result = asyncio.run(agent.run("x"))
    assert result.status == "completed" and result.steps == 7
    assert agent.max_steps > 3
    steered = next(event for event in svc.bus.history("run_bonus") if event["type"] == "agent.steered")
    assert steered["data"]["reader"] == "task:build"


def test_steering_edit_and_withdraw_api(tmp_path, monkeypatch):
    from test_api import client
    with client(tmp_path, monkeypatch) as http:
        entered = Event()

        async def blocked(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        http.app.state.services.model.chat = blocked
        pid = http.post("/api/projects", json=dict(name="steer edit", engine="web", dimension="2d")).json()["id"]
        run = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="设计建议", mode="expert", role="designer")).json()
        rid = run["id"]
        assert entered.wait(5)
        item = http.post(f"/api/runs/{rid}/steering", json=dict(text="初始补充", request_id="req-edit")).json()
        assert item["status"] == "queued"

        updated = http.patch(f"/api/runs/{rid}/steering/req-edit", json=dict(text="修改后的补充要求"))
        assert updated.status_code == 200
        assert updated.json()["text"] == "修改后的补充要求"

        withdrawn = http.delete(f"/api/runs/{rid}/steering/req-edit")
        assert withdrawn.status_code == 200
        assert withdrawn.json()["status"] == "withdrawn"

        # 撤回后不能再次编辑或撤回
        assert http.patch(f"/api/runs/{rid}/steering/req-edit", json=dict(text="再改")).status_code == 409
        assert http.delete(f"/api/runs/{rid}/steering/req-edit").status_code == 409
        http.post(f"/api/runs/{rid}/cancel")


def test_combine_steering_batch_merges_plain_followups_and_respects_gates():
    from ruojing.runtime.inbox import combine_steering_batch, format_steering_batch

    items = [
        {"id": "s1", "seq": 1, "text": "把主角速度调快", "attachments": [{"name": "ref.png", "ref": "a1"}]},
        {"id": "s2", "seq": 2, "text": "同时降低重力"},
        {"id": "s3", "seq": 3, "text": "补一个二段跳"},
        {"id": "s4", "seq": 4, "text": "参考这张背景", "attachments": [{"name": "bg.png", "ref": "a2"}]},
        {"id": "s5", "seq": 5, "text": "只改 UI 字体", "target_task_id": "ui"},
        {"id": "s6", "seq": 6, "text": "按钮加圆角", "target_task_id": "ui"},
    ]
    merged = combine_steering_batch(items)
    assert len(merged) == 3
    assert merged[0]["combined_seqs"] == [1, 2, 3]
    assert merged[0]["combined_ids"] == ["s1", "s2", "s3"]
    assert merged[0]["text"] == "把主角速度调快\n\n同时降低重力\n\n补一个二段跳"
    assert merged[1]["id"] == "s4" and "combined_seqs" not in merged[1]
    assert merged[2]["combined_seqs"] == [5, 6] and merged[2]["target_task_id"] == "ui"

    # Held/edited items in skip_ids act as merge boundaries.
    held = combine_steering_batch(items[:3], skip_ids={"s2"})
    assert len(held) == 3

    formatted = format_steering_batch(items[:3])
    assert formatted.startswith("[1..3] 把主角速度调快")
    assert "asset_id=a1" in formatted


def test_steering_delivery_modes_steer_queue_and_interject(services):
    from ruojing.runtime.inbox import format_steering_batch, has_interrupting_steering, normalize_delivery_mode

    q_item = dict(id="q1", seq=1, text="下轮再改配色", delivery_mode="queue")
    s_item = dict(id="s1", seq=2, text="现在调整速度", delivery_mode="steer")
    i_item = dict(id="i1", seq=3, text="立刻停止删除", delivery_mode="interject")
    assert normalize_delivery_mode(q_item) == "queue"
    assert normalize_delivery_mode(dict(id="x", seq=4, text="默认")) == "steer"
    assert not has_interrupting_steering([q_item])
    assert has_interrupting_steering([q_item, s_item])
    assert not has_interrupting_steering([s_item], include_steer=False)
    assert has_interrupting_steering([i_item], include_steer=False)
    rendered = format_steering_batch([s_item, i_item])
    assert "[3] [紧急插话] 立刻停止删除" in rendered

    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("queue-mode", "web", "2d")["id"]
    reg, writes, queue, requests = ToolRegistry(), [], [], []

    class Args(BaseModel):
        pass

    @reg.register("write", "mutation", Args)
    async def write(ctx, args):
        writes.append(1)
        return "written"

    async def main():
        entered, release = asyncio.Event(), asyncio.Event()

        async def chat(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            if len(requests) == 1:
                entered.set()
                await release.wait()
                return reply("", call("write"))
            return reply("完成")

        svc.model.chat = chat
        ctx = ToolContext(svc, pid, steering=lambda: queue)
        task = asyncio.create_task(Agent(Role("test", "test", "test", "", ["write"]), svc.model, reg, ctx, system="s").run("原始任务"))
        await asyncio.wait_for(entered.wait(), 5)
        queue.append(dict(id="q1", seq=1, text="排入下一轮的补充", delivery_mode="queue"))
        release.set()
        result = await asyncio.wait_for(task, 5)
        assert result.status == "completed"

    asyncio.run(main())
    assert writes == [1]


