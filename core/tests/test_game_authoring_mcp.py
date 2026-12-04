"""A scripted author drives the real MCP, Core and browser on a two-stage puzzle."""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

from conftest import TEST_AUTH_TOKEN, call, reply, role_of, tool_results
from ruojing.runtime.workflows import needs_web_planning
from ruojing.services import Services
from test_workspace_transports import live_core


HTML = """<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Two doors</title><main><h1>Two doors</h1><p id="hint"></p>
<button id="left">Left door</button><button id="right">Right door</button></main>
<script type="module" src="./src/main.js"></script></html>"""
RULES = """export function createState(seed) { return {level: 1, phase: 'playing', first: seed % 2}; }
export function step(state, action) {
  if (state.phase !== 'playing' || !['left', 'right'].includes(action)) return state;
  const door = (state.first + state.level - 1) % 2 === 0 ? 'left' : 'right';
  if (action !== door) return {...state, phase: 'lost'};
  return state.level === 2 ? {...state, phase: 'won'} : {...state, level: 2};
}"""
MAIN = """import {createState, step} from './rules.js';
window.__ruojingRules = {createState, step};
let state = createState(0);
function render() {
  document.querySelector('#hint').textContent = state.phase === 'playing'
    ? (state.level === 1 ? 'Follow the left-hand mark.' : 'Now follow the right-hand mark.') : state.phase;
}
for (const button of document.querySelectorAll('button')) {
  button.onclick = () => { state = step(state, button.id); render(); };
}
window.__ruojingInspect = () => ({...state});
render();"""

CONTRACT = dict(goal="两关解谜实际通关", scope="game", web_coverage=dict(
    devices=["desktop", "mobile"], areas=["progress", "ending"]), criteria=[
        dict(id="puzzle", description="实际解开两关", method="playtest", procedure="先选左门进入第二关，再选右门通关。")])


def puzzle_scenario(device):
    action = "touch" if device == "mobile" else "click"
    return dict(name="两关解谜", device=device, steps=[
        dict(action=action, selector="#left", label="进入第二关",
             expect=dict(area="progress", criterion_id="puzzle", path="level", operator="equals", value=2)),
        dict(action=action, selector="#right", label="完成第二关",
             expect=dict(area="ending", criterion_id="puzzle", path="phase", operator="equals", value="won"))])


def author(messages, tools):
    if isinstance(messages[0]["content"], list):
        return reply(json.dumps(dict(observations="Scripted screenshot review", issues=[], limitations="Test fixture")))
    role, done = role_of(messages), tool_results(messages)
    if role.startswith("制作人"):
        return reply("", call("submit_plan", summary="接入两关规则和操作界面", acceptance=CONTRACT,
            tasks=[dict(id="build", role="web_engineer", title="制作两关网页解谜", instructions="实现两关规则及输入。",
                        skill_ids=["gamedev-puzzle"])]))
    if role.startswith("HTML5"):
        if not done:
            return reply("", call("use_skill", skill_id="gamedev-puzzle"),
                         call("read_file", path="index.html"), call("read_file", path="src/main.js"))
        if not any(m.get("tool_calls") and any(c["function"]["name"] == "write_file"
                   for c in m["tool_calls"]) for m in messages):
            return reply("", call("write_file", path="src/rules.js", content=RULES),
                         call("write_file", path="index.html", content=HTML),
                         call("write_file", path="src/main.js", content=MAIN),
                         call("engine_validate"))
        return reply("两关已接入。")
    if role.startswith("游戏体验"):
        if len(done) < 2:
            return reply("", call("play_game", **puzzle_scenario("mobile" if done else "desktop")))
        ids = [json.loads(text)["id"] for text in done[:2]]
        if len(done) < 4:
            return reply("", call("review_playtest", evidence_id=ids[len(done) - 2], focus="查看两关通关画面"))
        return reply("", call("report_experience", passed=True, summary="桌面与手机已完成两关", evidence_ids=ids))
    if role.startswith("QA"):
        if not done:
            return reply("", call("engine_validate"), call("engine_run"))
        return reply("", call("report_qa", passed=True, summary="两关规则与交互已验证"))
    return reply("完成")


@pytest.mark.parametrize(("prompt", "expected"), [
    ("制作一个两关的解谜游戏", True), ("Build a two-level puzzle", True),
    ("制作卡牌连锁与组合结算", True), ("为单页原型加一个开始按钮", False),
    ("做单关解谜，不需要多关卡", False), ("只修改现有两关解谜的按钮颜色", False),
    ("修复两关解谜游戏的重开按钮", False), ("把第二关的提示文字改为黄色", False)])
def test_web_planning_scope(prompt, expected):
    assert needs_web_planning(prompt) is expected


def test_two_stage_game_over_stdio(services, monkeypatch):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    svc = services(author)
    if not svc.engines["web"].browser():
        pytest.skip("需要 Edge 或 Chrome")
    svc.library.toggle_pack_skills(["gamedev-puzzle"], True)
    monkeypatch.setenv("RUOJING_HOME", str(svc.storage.root.parent))
    monkeypatch.setattr(Services, "create", lambda: svc)

    async def exercise(url):
        params = mcp.StdioServerParameters(command=sys.executable, args=["-m", "ruojing.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]), env={"RUOJING_CORE_URL": url,
            "RUOJING_AUTH_TOKEN": TEST_AUTH_TOKEN, "PYTHONUTF8": "1"})
        async with stdio_client(params) as streams, mcp.ClientSession(*streams) as session:
            await session.initialize()

            async def invoke(tool, **args):
                response = await session.call_tool(tool, args)
                assert not response.isError, response.content
                return response.structuredContent or json.loads(response.content[0].text)

            async def finished(run_id):
                async with asyncio.timeout(150):
                    while True:
                        run = await invoke("get_run", run_id=run_id)
                        if run["status"] in {"completed", "incomplete", "failed", "interrupted", "cancelled", "awaiting_approval"}:
                            assert run["status"] == "completed", (run.get("error"), [
                                (task["id"], task["status"], task.get("result"), task.get("error")) for task in run["tasks"]])
                            return run
                        await asyncio.sleep(.2)

            workflow = "ruojing://workflow/game/start"
            assert workflow in {str(item.uri) for item in (await session.list_resources()).resources}
            assert "submit_task" in (await session.read_resource(workflow)).contents[0].text
            templates = (await invoke("list_game_templates"))["result"]
            template = next(t for t in templates if t["engine"] == "web")
            copy = await invoke("remix_game_template", template_id=template["id"], remix={"name": "Template test copy"})
            assert copy["project"]["template_source"]["id"] == template["id"]
            project = dict(name="Two doors", engine="web", dimension="2d", request_id="two-doors")
            pid = (await invoke("create_workspace", project=project))["id"]
            assert (await invoke("create_workspace", project=project))["id"] == pid
            conflict = await session.call_tool("create_workspace", {"project": {**project, "name": "Different draft"}})
            assert conflict.isError and "409" in conflict.content[0].text
            task = await invoke("submit_task", project_id=pid, prompt="制作一个两关的解谜游戏", mode="auto",
                                quality="low", review_plan=False, production_route="html", request_id="make-two-doors")
            run = await finished(task["id"])
            assert run["routing"]["strategy"] == "team"
            assert any(t.get("skill_ids") == ["gamedev-puzzle"] for t in run["tasks"])
            assert any(s["skill_id"] == "gamedev-puzzle" and s["role"] == "web_engineer" for s in run["skill_loads"])
            preview = await invoke("game_preview", project_id=pid)
            async with httpx.AsyncClient(trust_env=False) as browser:
                assert "Two doors" in (await browser.get(preview["url"])).text
            suite = dict(seed=0, routes=[
                dict(name="solve", actions=["left", "right"], expect={"phase": "won", "level": 2}),
                dict(name="wrong door", actions=["right"], expect={"phase": "lost"}),
                dict(name="invalid input", actions=["jump"], expect={"phase": "playing", "level": 1})])
            result = await invoke("game_check_rules", project_id=pid, suite=suite)
            assert result["ok"] and all(route["repeatable"] for route in result["routes"])
            wrong = await invoke("game_check_rules", project_id=pid, suite=dict(seed=1, routes=[suite["routes"][0]]))
            assert not wrong["ok"] and wrong["routes"][0]["checks"][0]["actual"] == "lost"
            played = await invoke("game_use", project_id=pid, scenario=puzzle_scenario("desktop"))
            assert played["ok"] and played["revision"] == result["revision"]
            frame = await session.call_tool("game_frame", {"project_id": pid, "evidence_id": played["id"], "frame": 0})
            assert not frame.isError and frame.content[0].mimeType == "image/png"
            delivery = await invoke("game_delivery", project_id=pid)
            verification = dict(request_id="verify-two-doors", source_run_id=run["id"],
                                expected_revision=delivery["current_revision"], acceptance=CONTRACT)
            verifying = await invoke("verify_game", project_id=pid, verification=verification)
            assert (await invoke("verify_game", project_id=pid, verification=verification))["id"] == verifying["id"]
            await finished(verifying["id"])
            verdict = await invoke("game_delivery", project_id=pid)
            assert verdict["accepted"] and verdict["run_id"] == verifying["id"]
            assert verdict["current_revision"] == played["revision"]
            stale = await session.call_tool("verify_game", {"project_id": pid, "verification": {
                **verification, "request_id": "stale-verification", "expected_revision": "0" * 64}})
            assert stale.isError and "409" in stale.content[0].text

    with live_core(monkeypatch) as url:
        asyncio.run(exercise(url))
