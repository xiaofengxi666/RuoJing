"""Isolated synthetic runtime/UI fixtures with no external model calls."""
import argparse
import asyncio
import json
import re
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from shutil import copyfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.always_on import AlwaysOn
from ruojing.events import now
from ruojing.llm import ChatResult, ToolCall
from ruojing.onboarding import OnboardingState
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services
from ruojing.task_changes import capture, record_change

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--stage-review", action="store_true", help="Seed independent stage approval and rejection runs")
args = parser.parse_args()


class BranchModel:
    def __init__(self):
        self.child_started = asyncio.Event()

    async def chat(self, messages, tools=None, **kwargs):
        prompt = next(m["content"] for m in messages if m["role"] == "user")
        if prompt.startswith("# 任务：操作方式\n"):
            answer = next((m["content"] for m in messages if m["role"] == "tool"), None)
            if answer:
                return ChatResult(content="已确认：" + answer)
            return ChatResult(tool_calls=[ToolCall("question", "ask_user", json.dumps(dict(
                scope="task", question="使用方向键还是 WASD？", options=["方向键", "WASD"]), ensure_ascii=False))])
        elif prompt.startswith("# 任务：地图制作\n"):
            await self.child_started.wait()
        elif prompt.startswith("# 任务：实现移动\n"):
            self.child_started.set()
        else:
            raise AssertionError("Unexpected runtime fixture task")
        return ChatResult(content="已完成当前步骤")


async def seed_runtime(svc, team):
    async def hold(_):
        await asyncio.Event().wait()
    pid = svc.storage.create_project("隔离界面夹具：待处理项目", "web", "2d")["id"]
    waiting = team.start(pid, "合成记录：请确认角色移动方式", mode="expert", role="designer",
                         max_run_tokens=900000, game_wiki_enabled=False)
    controls = team._task("controls", "designer", "操作方式", "请用户选定按键")
    controls["max_stage_tokens"] = 300000
    waiting.update(phase="tasks", tasks=[controls, team._task("map", "designer", "地图制作", "独立制作地图"),
                                        team._task("move", "designer", "实现移动", "按选定的按键实现", ["controls"])])
    async with asyncio.timeout(15):
        while controls["status"] != "waiting_for_user":
            if team.active.get(waiting["id"]) is None:
                raise RuntimeError(waiting.get("error") or str(controls))
            await asyncio.sleep(.02)
    # Keep later history and submission fixtures inert while this DAG stays live.
    team._execute = hold
    later = team.start(pid, "合成记录：后续已完成任务", mode="expert", role="designer")
    later.update(status="completed", created_at="2099-01-01T00:00:00+00:00")
    team._save(waiting)
    team._save(later)
    # Force the actionable run outside the first history page.
    for index in range(65):
        historical = {**later, "id": f"run_synthetic_history_{index:03}", "events": [],
                      "prompt": f"合成分页历史：{index:03}", "created_at": "2098-01-01T00:00:00+00:00"}
        if index == 0:
            historical["events"] = [svc.bus.publish("log", pid, {"level": "info", "message": f"历史行 {i:03}"},
                                                     run_id=historical["id"]) for i in range(705)]
        svc.storage.save_run(historical)
    retry_pid = svc.storage.create_project("隔离界面夹具：提交重试", "web", "2d")["id"]
    previous = team.start(retry_pid, "合成记录：已完成的起始任务", mode="expert", role="designer")
    previous["status"] = "completed"
    team._save(previous)
    return dict(project_id=pid, waiting_id=waiting["id"], retry_project=retry_pid)


class StageModel:
    async def chat(self, messages, tools=None, **kwargs):
        revision = next((str(m.get("content", "")) for m in messages if
                         "用户修改意见：把角色披风改成深蓝色" in str(m.get("content", ""))), "")
        if revision:
            if not any(m.get("role") == "tool" for m in messages):
                previous = re.search(r"上一版产物：[^\n]*?(ast_[a-f0-9]{12})", revision)
                assert previous, "Expected the previous delivery to include the night palette asset"
                return ChatResult(tool_calls=[ToolCall("revise-palette", "import_asset", json.dumps(
                    {"asset_id": previous[1], "target": "assets/hero-night.webp"}))])
            return ChatResult(content="已将深蓝色夜景方案应用到新版立绘。")
        return ChatResult(content="已按确认的任务范围完成本阶段。")


async def seed_stage_review(svc, team, title, *, mixed=False):
    """Seed a delivered illustration, then let the production scheduler issue and resolve its gate."""
    from PIL import Image
    media = Path(__file__).resolve().parents[2] / "web" / "public"
    store = svc.storage
    pid = store.create_project(title, "web", "2d")["id"]
    from ruojing.workspaces import WorkspaceUpdate
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=1, shared_mcps=True))
    run = team.start(pid, "确认主角立绘后开始场景制作", mode="expert", role="artist")
    hero = team._task("hero", "artist", "主角立绘", "交付星灵的角色图和配色说明")
    scene = team._task("scene", "designer", "场景制作", "将已确认的立绘放入场景", ["hero"])
    run.update(phase="tasks", tasks=[hero, scene])
    expected_gates = {("review:hero", "approve_task_result")}
    if mixed:
        audio = team._task("audio", "sound_designer", "场景音效", "确认后编写星灵的场景音效说明")
        audio["approval"] = True
        run["tasks"].append(audio)
        expected_gates.add(("approval:audio", "approve_task"))
    ctx = team._ctx(run, "hero", "artist")
    # Keep the actual change journal so the browser can retrieve and display a line diff.
    with Image.open(media / "star-spirit.webp") as img, BytesIO() as preview:
        img.thumbnail((512, 512))
        img.save(preview, format="PNG")
        files = [("assets/hero.png", preview.getvalue(), None), ("style.md", "主角使用浅色轮廓，夜景保留星光。\n".encode(), None)]
    with capture(lambda *change: record_change(ctx, *change)):
        store.write_game_files(pid, files)
    for path, data, _ in files:
        ctx.emit("file.changed", {"path": path, "size": len(data)})
    night = store.new_asset_path(pid, "image", ".webp")
    copyfile(media / "star-spirit-night.webp", night)
    asset = store.add_asset(pid, "image", night, name="星灵 · 夜景配色", source="fixture")
    hero.update(review_after=True, review_pending=True, result="星灵立绘与夜景配色已交付，待确认后用于首个场景。",
                artifacts=["hero.png", "style.md", asset["id"]], changes=ctx.state["file_changes"])
    skill = dict(task_id=hero["id"], role=hero["role"], session_id=ctx.session_id, ts=now(), skill_id="character-art")
    run["skill_loads"] = [dict(**skill, name="角色造型设计", version=2)]
    run["skill_reference_reads"] = [dict(**skill, path="references/palette.md", offset=0, chars=28)]
    team._save(run)
    await team.active[run["id"]]
    gates = {(item["session_id"], item["tool"]) for item in run["pending_calls"]}
    assert run["status"] == "interrupted" and gates == expected_gates, (run["error"], gates)
    return dict(project_id=pid, run_id=run["id"])


async def seed_mcp(svc, team, source):
    from ruojing.capabilities import MCPInput
    from ruojing.tools.builtin import MCPListArgs, MCPCallArgs, mcp_list_tools, mcp_call_tool

    server = svc.library.save("mcps", MCPInput(name="Blender 视口夹具", description="隔离的视口资源与两张截图",
        transport="stdio", command=sys.executable, args=["-B", str(Path(__file__).with_name("viewport_app_fixture.py").resolve())],
        enabled=True, trusted=True, roles=["artist"]))
    run = team.get(source["run_id"])
    ctx = team._ctx(run, "hero", "artist")
    await mcp_list_tools(ctx, MCPListArgs(server_id=server["id"]))
    await mcp_call_tool(ctx, MCPCallArgs(server_id=server["id"], name="get_viewport_screenshot"))
    return {**source, "server_id": server["id"]}


@asynccontextmanager
async def lifespan(application):
    svc = Services.create(args.output, model=StageModel() if args.stage_review else BranchModel())
    team = Team(svc)
    scheduler = AlwaysOn(svc, team.gateway)
    application.state.access = Access()
    application.state.services, application.state.team = svc, team
    application.state.onboarding = OnboardingState(svc.settings)
    application.state.gateway, application.state.always_on = team.gateway, scheduler
    if args.stage_review:
        manifest = dict(stage_review=await seed_stage_review(svc, team, "星灵 · 角色确认"),
                        stage_reject=await seed_stage_review(svc, team, "星灵 · 拒绝验收"),
                        stage_mixed=await seed_stage_review(svc, team, "星灵 · 并行阶段确认", mixed=True))
        manifest["stage_mcp"] = await seed_mcp(svc, team, manifest["stage_review"])
    else:
        manifest = await seed_runtime(svc, team)
    (args.output / "manifest.json").write_text(json.dumps(manifest), "utf-8")
    scheduler.start()
    try:
        yield
    finally:
        await scheduler.close()
        await team.shutdown()
        svc.preview.close()


@app.post("/api/fixture/overflow/{rid}")
async def overflow(rid: str):
    """A normal load burst must request a snapshot refresh on a live connection."""
    team = app.state.team
    run = team.get(rid)
    run.update(status="completed", summary="合成记录：同步后的完成状态")
    team._save(run)
    for index in range(2050):
        app.state.services.bus.publish("fixture.activity", run["project_id"], {"index": index})
    return {"synthetic": True}


# Keep this fixture-only route ahead of the production SPA's catch-all mount.
app.router.routes.insert(0, app.router.routes.pop())
app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
