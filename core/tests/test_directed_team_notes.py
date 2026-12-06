"""定向团队笔记投递开关：默认关闭；开启后 post_note 支持 @任务/@角色 并在步骤边界自动投递与唤醒。"""
import asyncio
import json

import pytest
from pydantic import BaseModel

from conftest import call, reply, role_of, tool_results
from ruojing.config import Settings
from ruojing.runtime.agent import Agent
from ruojing.runtime.inbox import DIRECTED_NOTE_HEADER, RunInbox
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import SessionJournal, merge_notes, rollout_dir
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure, ToolRegistry, registry
from ruojing.tools.builtin import NoteArgs, post_note
from test_team import passing_build


def test_directed_notes_default_off_hides_mention_schema_and_validates_setting(services, tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert settings.get("agent.directed_team_notes") is False
    with pytest.raises(ValueError):
        settings.update({"agent": {"directed_team_notes": 1}})

    seen_schemas = []

    def script(messages, tools):
        for spec in tools:
            if spec["function"]["name"] == "post_note":
                seen_schemas.append(spec["function"]["parameters"]["properties"])
        return reply("完成")

    svc = services(script)
    pid = svc.storage.create_project("默认关闭定向笔记", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="designer", task_id="t1", state={"team_notes": []})
    asyncio.run(Agent(svc.roles["designer"], svc.model, registry, ctx, system="sys").run("记录"))
    assert seen_schemas
    assert "mention_task_ids" not in seen_schemas[0] and "mention_roles" not in seen_schemas[0]

    # 开启后工具参数中展示 mention_task_ids / mention_roles。
    seen_schemas.clear()
    ctx_on = ToolContext(svc, pid, role="designer", task_id="t1",
                         state={"team_notes": [], "runtime_settings": {**svc.settings.section("agent"), "directed_team_notes": True}})
    asyncio.run(Agent(svc.roles["designer"], svc.model, registry, ctx_on, system="sys").run("记录"))
    assert "mention_task_ids" in seen_schemas[0] and "mention_roles" in seen_schemas[0]


def test_directed_note_validation_and_self_mention_filtering(services):
    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("定向校验", "web", "2d")["id"]
    notes = []
    notified = []
    ctx = ToolContext(
        svc, pid, run_id="run_val", task_id="design", role="designer",
        state={"team_notes": notes, "runtime_settings": {**svc.settings.section("agent"), "directed_team_notes": True}},
        peer_tasks=lambda: [
            {"id": "design", "role": "designer", "title": "设计", "status": "running"},
            {"id": "build", "role": "web_engineer", "title": "实现", "status": "running"},
        ],
        notify_note=lambda: notified.append(True),
    )

    with pytest.raises(ToolFailure, match="不存在的任务"):
        asyncio.run(post_note(ctx, NoteArgs(kind="interface", text="约定", mention_task_ids=["missing_task"])))
    with pytest.raises(ToolFailure, match="无效专家角色"):
        asyncio.run(post_note(ctx, NoteArgs(kind="interface", text="约定", mention_roles=["producer"])))
    with pytest.raises(ToolFailure, match="无效专家角色"):
        asyncio.run(post_note(ctx, NoteArgs(kind="interface", text="约定", mention_roles=["unknown_role"])))

    # 仅 @ 自己时过滤掉自身，不产生无效定向通知。
    out_self = asyncio.run(post_note(ctx, NoteArgs(kind="decision", text="内部决定", mention_task_ids=["@design"])))
    assert "已定向通知" not in out_self and "mentions" not in notes[-1] and not notified

    # 合法 @任务 与 @角色（带 @ 前缀自动剥离并去重）。
    out = asyncio.run(post_note(ctx, NoteArgs(kind="interface", text="主角尺寸 64x64",
                                              mention_task_ids=["@build", "build"], mention_roles=["@web_engineer"])))
    assert "已定向通知：@build、@web_engineer" in out
    assert notes[-1]["mentions"] == {"task_ids": ["build"], "roles": ["web_engineer"]}
    assert notes[-1]["seq"] == 2 and len(notified) == 1

    # 相同调用重放（replay_safe）幂等，不重复记录也不重复触发通知。
    out_replay = asyncio.run(post_note(ctx, NoteArgs(kind="interface", text="主角尺寸 64x64",
                                                     mention_task_ids=["build"], mention_roles=["web_engineer"])))
    assert "已记录相同内容" in out_replay and len(notes) == 2 and len(notified) == 1


@pytest.mark.usefixtures("scripted_playtesting")
def test_directed_note_delivers_live_to_running_peer_without_polluting_steering(services):
    """两个并行任务运行中，美术通过 post_note @web_engineer 后，工程师在下一步边界自动收到，不触发人工 steering 计数。"""
    note_posted = asyncio.Event()
    engineer_started = asyncio.Event()
    engineer_saw_live_note = []

    async def main():
        async def chat(messages, tools=None, **kwargs):
            role = role_of(messages)
            done = tool_results(messages)
            if role.startswith("制作人"):
                return reply("", call("submit_plan", summary="并行制作", tasks=[
                    dict(id="art", role="artist", title="制定尺寸", instructions="记录精灵尺寸并通知工程师"),
                    dict(id="build", role="web_engineer", title="实现入口", instructions="写出 sprite_config.js",
                         required_artifacts=["sprite_config.js"]),
                ]))
            if role.startswith("2D 美术"):
                await asyncio.wait_for(engineer_started.wait(), 5)
                if not done:
                    return reply("", call("post_note", kind="interface", text="主角精灵统一 64x64，锚点底部中心",
                                          mention_roles=["@web_engineer"]))
                note_posted.set()
                return reply("美术规格完成")
            if role.startswith("HTML5"):
                # 首次请求可见同伴任务清单
                if not done:
                    assert "`art`" in messages[1]["content"]
                    engineer_started.set()
                    return reply("", call("list_files"))
                await asyncio.wait_for(note_posted.wait(), 5)
                if any("sprite_config.js" in item for item in done):
                    if not any("校验通过" in item or '"ok": true' in item for item in done):
                        return reply("", call("engine_validate"))
                    return reply("工程师完成")
                if any(DIRECTED_NOTE_HEADER in (m.get("content") or "") for m in messages if m["role"] == "user"):
                    engineer_saw_live_note.append([m["content"] for m in messages
                                                   if m["role"] == "user" and DIRECTED_NOTE_HEADER in (m.get("content") or "")])
                    return reply("", call("write_file", path="sprite_config.js", content="export const HERO_SIZE = 64;"))
                # 如果刚好赶上 note 尚未落盘，再做一步等待进入下一步边界。
                return reply("", call("list_files"))
            if role.startswith("QA"):
                if not done:
                    return reply("", call("read_file", path="sprite_config.js"), call("engine_validate"), call("engine_run"))
                return reply("", call("report_qa", passed=True, summary="通过"))
            return reply("完成")

        svc = services(lambda m, t: reply("unused"))
        svc.model.chat = chat
        svc.build = passing_build
        svc.settings.update({
            "concurrency": {"tasks": 2},
            "agent": {"directed_team_notes": True, "max_steps": 8},
        })
        pid = svc.storage.create_project("并行定向投递", "web", "2d")["id"]
        team = Team(svc)
        run = team.start(pid, "并行制作测试", mode="team", quality="low", expert_roles=["artist", "web_engineer", "qa"])
        await asyncio.wait_for(team.active[run["id"]], 10)
        return svc, run

    svc, run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert engineer_saw_live_note and "64x64" in engineer_saw_live_note[0][0]
    # 绝不污染人工 steering 队列。
    assert not run.get("steering")
    # 笔记本体不可变（不含 received_by），回执单独保存在 note_receipts，避免 merge_notes 重复。
    assert len(run["notes"]) == 1 and "received_by" not in run["notes"][0]
    assert "task:build" in run["note_receipts"]["1"]
    copy_notes = json.loads(json.dumps(run["notes"]))
    merge_notes(copy_notes, run["notes"])
    assert len(copy_notes) == 1
    saved = svc.storage.find_run(run["id"])
    assert any(ev["type"] == "agent.note_delivered" and ev["task_id"] == "build" for ev in saved["events"])
    build = next(t for t in saved["tasks"] if t["id"] == "build")
    assert build["diagnostics"]["directed_notes_received"] == 1


def test_directed_note_wakes_agent_parked_on_background_job(services, monkeypatch):
    """专家在等待后台任务期间（零 Token 挂起），同伴发出定向笔记可立即唤醒并在原步收到约定。"""
    import ruojing.runtime.jobs as jobs_module

    monkeypatch.setattr(jobs_module, "FOREGROUND_SECONDS", 0.02)
    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("唤醒后台等待", "web", "2d")["id"]
    reg = ToolRegistry()
    bg_release = asyncio.Event()
    woke_before_bg_done = []

    class Args(BaseModel):
        pass

    @reg.register("slow_asset", "slow background asset", Args, background_safe=True)
    async def slow_asset(ctx, args):
        await bg_release.wait()
        return "asset_ready.png"

    run = {"id": "run_wake", "notes": [], "steering": []}
    inbox = RunInbox(run)
    waiting_entered = asyncio.Event()
    orig_emit = svc.bus.publish

    def spy_emit(ev_type, project_id, data, **kw):
        if ev_type == "agent.waiting":
            waiting_entered.set()
        return orig_emit(ev_type, project_id, data, **kw)

    monkeypatch.setattr(svc.bus, "publish", spy_emit)

    async def main():
        step_calls = 0

        async def chat(messages, tools=None, **kwargs):
            nonlocal step_calls
            step_calls += 1
            if step_calls == 1:
                return reply("", call("slow_asset"))
            if step_calls == 2:
                return reply("等待后台资产生成完成。")
            if any(DIRECTED_NOTE_HEADER in (m.get("content") or "") for m in messages if m["role"] == "user"):
                if not woke_before_bg_done:
                    woke_before_bg_done.append(not bg_release.is_set())
                    bg_release.set()
                if any("asset_ready.png" in (m.get("content") or "") for m in messages if m["role"] == "user"):
                    return reply("已根据同伴笔记和生成资产完成。")
                return reply("已收到同伴笔记，继续等待资产收尾。")
            return reply("全部完成")

        svc.model.chat = chat
        ctx = ToolContext(
            svc, pid, run_id="run_wake", task_id="build", role="web_engineer", session_id="task:build",
            state={"runtime_settings": {**svc.settings.section("agent"), "directed_team_notes": True}},
            steering=lambda: inbox.messages("build"),
            wait_for_steering=lambda after, after_note=None: inbox.wait("build", after, role="web_engineer", after_note=after_note),
            directed_notes=lambda: inbox.directed_notes("build", "web_engineer"),
            mark_note_received=inbox.mark_note_received,
        )
        role = Role("web_engineer", "网页工程师", "HTML5 工程师", "", ["slow_asset"])
        agent_task = asyncio.create_task(Agent(role, svc.model, reg, ctx, system="sys").run("执行"))
        await asyncio.wait_for(waiting_entered.wait(), 5)
        # 在后台任务尚未结束前写入一条定向笔记并唤醒。
        run["notes"].append({
            "seq": 1, "task_id": "art", "role": "artist", "kind": "interface",
            "text": "背景图命名改为 bg_night.png", "mentions": {"task_ids": ["build"]}, "ts": "now",
        })
        inbox.notify()
        result = await asyncio.wait_for(agent_task, 5)
        return result

    result = asyncio.run(main())
    assert result.status == "completed"
    assert woke_before_bg_done == [True]
    assert result.diagnostics["directed_notes_received"] == 1


@pytest.mark.usefixtures("scripted_playtesting")
def test_preexisting_directed_note_in_brief_is_not_redelivered_and_crash_recovery_preserves_cursor(services):
    """上游完成后留下的定向笔记进入下游初始简报，不在第 1 步重复投递；崩溃恢复后游标保持准确。"""
    build_requests = []

    def script(messages, tools):
        role = role_of(messages)
        done = tool_results(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="串行交接", tasks=[
                dict(id="design", role="designer", title="设计", instructions="写下约定并 @build"),
                dict(id="build", role="web_engineer", title="实现", instructions="写模块",
                     depends_on=["design"], required_artifacts=["hud.js"]),
            ]))
        if role.startswith("游戏策划"):
            return reply("策划完成") if done else reply("", call("post_note", kind="interface",
                                                                 text="HUD 固定在顶部 48px", mention_task_ids=["build"]))
        if role.startswith("HTML5"):
            build_requests.append(messages)
            return reply("实现完成") if done else reply("", call("write_file", path="hud.js",
                                                                 content="export const HUD_HEIGHT = 48;"))
        if role.startswith("QA"):
            if not done:
                return reply("", call("read_file", path="hud.js"), call("engine_validate"), call("engine_run"))
            return reply("", call("report_qa", passed=True, summary="通过"))
        return reply("ok")

    svc = services(script)
    svc.build = passing_build
    svc.settings.update({"agent": {"directed_team_notes": True}})
    pid = svc.storage.create_project("去重与游标", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "串行测试", mode="team", quality="low", expert_roles=["designer", "web_engineer", "qa"])
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert build_requests
    # 初始 brief 里高亮显示了定向笔记
    assert "# 发给本任务的定向团队笔记" in build_requests[0][1]["content"]
    assert "HUD 固定在顶部 48px" in build_requests[0][1]["content"]
    # 不会在第一步再重复作为“收到并行同伴发给你的定向团队笔记”投递一次
    assert not any(DIRECTED_NOTE_HEADER in (m.get("content") or "") for req in build_requests for m in req)
    assert "task:build" in run["note_receipts"]["1"]

    # 验证 RunInbox.restore_receipts 可从 SessionJournal 的 note_seen 恢复回执。
    run_copy = {"id": run["id"], "notes": run["notes"], "steering": []}
    inbox = RunInbox(run_copy)
    root = rollout_dir(svc.storage, pid, run["id"])
    journals = [SessionJournal.existing(path) for path in root.glob("*.jsonl")]
    assert inbox.restore_receipts(journals) is True
    assert "task:build" in run_copy["note_receipts"]["1"]


def test_directed_note_arriving_during_final_reply_lets_agent_inspect_before_exiting(services):
    """当专家正在生成无工具的最终回复时收到同伴定向笔记，不提前退出而是先核对笔记再结束。"""
    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("终态防漏", "web", "2d")["id"]
    run = {"id": "run_final", "notes": [], "steering": []}
    inbox = RunInbox(run)
    requests = []

    async def main():
        entered, release = asyncio.Event(), asyncio.Event()

        async def chat(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            if len(requests) == 1:
                entered.set()
                await release.wait()
                return reply("原本准备直接结束的回复")
            return reply("已核对定向笔记并更新结论")

        svc.model.chat = chat
        ctx = ToolContext(
            svc, pid, run_id="run_final", task_id="build", role="web_engineer", session_id="task:build",
            state={"runtime_settings": {**svc.settings.section("agent"), "directed_team_notes": True}},
            directed_notes=lambda: inbox.directed_notes("build", "web_engineer"),
            mark_note_received=inbox.mark_note_received,
        )
        task = asyncio.create_task(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="sys", max_steps=4).run("收尾"))
        await asyncio.wait_for(entered.wait(), 5)
        run["notes"].append({
            "seq": 1, "task_id": "designer", "role": "designer", "kind": "issue",
            "text": "结算页缺少重开按钮", "mentions": {"roles": ["web_engineer"]}, "ts": "now",
        })
        release.set()
        return await asyncio.wait_for(task, 5)

    result = asyncio.run(main())
    assert result.status == "completed" and "已核对定向笔记" in result.text
    assert len(requests) == 2
    assert any("结算页缺少重开按钮" in (m.get("content") or "") for m in requests[-1])


def test_watch_describes_directed_note_and_delivery_events():
    from ruojing.watch import describe

    note_text = describe({
        "type": "team.note",
        "data": {"text": "角色尺寸 64x64", "mentions": {"task_ids": ["build"], "roles": ["web_engineer"]}},
    }, {})
    assert "→ @build、@web_engineer" in note_text and "角色尺寸 64x64" in note_text
    delivered_text = describe({"type": "agent.note_delivered", "data": {"count": 2}}, {})
    assert "已收到 2 条并行同伴的定向团队笔记" == delivered_text
