import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.llm import LLMError
from ruojing.runtime import read_progress
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import ContextWindow, model_messages
from ruojing.runtime.roles import Role
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolOutput, registry


def page(state, start, end, revision="a" * 64, path="src/rules.js", source="game"):
    request = call("read_file", path=path, offset=start - 1, limit=end - start + 1, source=source)
    text = "\n".join(f"{n:>5}| export function step{n}() {{}}" for n in range(start, end + 1))
    read_progress.observe(state, request, ToolOutput(text, observation_digest=revision))
    return request


def finish(state, *calls):
    state.update(successes=len(calls), failures=[])
    read_progress.finish_batch(state, calls, {})
    state["step"] += 1
    return state["read_progress"]["streak"] if "streak" in state["read_progress"] else 0


def test_overlap_requires_coverage_of_the_same_revision_and_survives_checkpoints():
    state = {"step": 1}
    assert finish(state, page(state, 1, 6), page(state, 8, 20)) == 0
    assert finish(state, page(state, 3, 10)) == 0  # missing line 7
    state = json.loads(json.dumps(state))
    assert finish(state, page(state, 2, 15), page(state, 1, 10)) == 1
    assert finish(state, page(state, 1, 9), page(state, 6, 12)) == 2
    assert "L1-20 step1, step2" in read_progress.index(state)
    assert finish(state, page(state, 1, 3, "b" * 64)) == 0
    assert "L1-3" in read_progress.index(state) and "L1-20" not in read_progress.index(state)
    assert finish(state, page(state, 1, 3, "b" * 64, source="quality")) == 0
    change = call("patch_files", files=[{"path": "src/rules.js", "action": "update"}])
    read_progress.observe(state, change, ToolOutput("ok"))
    assert finish(state, change) == 0 and read_progress.index(state) == ""
    for n in range(70):
        page(state, 1, 2, path=f"files/{n}.js")
    assert len(state["read_progress"]["files"]) == read_progress.MAX_FILES


def test_index_keeps_simple_parameter_names_without_defaults_comments_or_function_bodies():
    state = {}
    source = ("    1| export async function createState(seed, config) { return privateState; }\n"
              "    2| export function step(state,action) {} // hidden comment\n"
              "    3| export function render(ctx, theme = 'hidden value') {}\n"
              "    4| export function play({button, key}) {}")
    read_progress.observe(state, call("read_file", path="src/rules.js"),
                          ToolOutput(source, observation_digest="a" * 64))
    assert read_progress.index(json.loads(json.dumps(state))) == (
        '"src/rules.js" @aaaaaaaaaa L1-4 createState(seed, config), step(state, action), render, play')


def test_summary_index_does_not_authorize_an_edit(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("读过", "web", "2d")["id"]
    path = "src/rules.js"
    key = svc.storage.game_file_key(pid, path)
    ctx = ToolContext(svc, pid, state={"file_revisions": {key: "a" * 64}})
    state = {"step": 1}
    req = page(state, 1, 6)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": req.id, "type": "function", "function": {"name": req.name, "arguments": req.arguments}}
                ]}, {"role": "tool", "tool_call_id": req.id, "content": "source" * 5000}]
    stats = asyncio.run(ContextWindow(16000).compact(messages, [], ctx, [], read_index=read_progress.index(state)))
    assert stats["evicted_file_revisions"] == 1 and key not in ctx.state["file_revisions"]
    assert '"src/rules.js" @aaaaaaaaaa L1-6 step1' in messages[2]["content"]


def test_fold_only_pages_still_visible_at_the_same_path_and_revision(services):
    def read(path, version, start, end):
        text = "\n".join(f"{n:>5}| " + "x" * 300 for n in range(start, end + 1))
        return dict(role="tool", content=text, _read_page=[path, version, start, end])

    first = read("src/main.js", "v1", 1, 40)
    second = read("src/main.js", "v1", 41, 60)
    overlap = read("src/main.js", "v1", 15, 58)
    overlap["content"] += "\n…（还有 2 行）"
    history = [first, second, overlap, read("src/main.js", "v2", 15, 58), read("other.js", "v1", 15, 58)]
    projected, saved = read_progress.fold_visible(history)
    assert saved > 10000 and "内容未变" in projected[2]["content"]
    assert projected[2]["content"].endswith("…（还有 2 行）")
    assert projected[:2] == history[:2] and projected[3:] == history[3:]
    assert all("_read_page" not in item for item in model_messages(projected))
    assert read_progress.fold_visible(history[1:])[1] == 0
    pruned = dict(first, content='[较早工具输出已归档；用 read_tool_output(reference="out_' + "a" * 32 + '") 回读。]')
    assert read_progress.fold_visible([pruned, second, overlap])[1] == 0
    changed = dict(overlap, content=overlap["content"].replace("x", "y", 1))
    assert read_progress.fold_visible([first, second, changed])[1] == 0
    window = ContextWindow(160000, auto_compact_token_limit=6000)
    svc = services(lambda *_: reply())
    ctx = ToolContext(svc, svc.storage.create_project("同一版", "web", "2d")["id"])
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for i, tool in enumerate(history[:3]):
        messages.extend([{"role": "assistant", "content": "", "tool_calls": [
            {"id": str(i), "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        ]}, dict(tool, tool_call_id=str(i))])
    assert not window.fits(messages, [], model="deepseek-flash")
    assert asyncio.run(window.compact(messages, [], ctx, [], model="deepseek-flash", fold_reads=True)) is None
    assert "x" * 300 in messages[-1]["content"]


def test_agent_varied_reads_narrow_only_one_step_and_keep_targeted_read_and_edit(services):
    def script(messages, tools):
        turn = len(svc.model.requests)
        if turn <= 6:
            return reply("", call("read_file", path="src/main.js", offset=turn - 1, limit=80 - turn))
        if turn == 7:
            return reply("", call("write_file", path="ok.js", content="export const ok = true;"))
        return reply("本次只写了文件。")

    svc = services(script)
    project = svc.storage.create_project("重复读取", "web", "2d")
    svc.ensure_scaffold(project["id"])
    ctx = ToolContext(svc, project["id"], role="agent", task_id="build",
                      state=dict(single_agent=True, agent_game_gate=1))
    role = Role("agent", "制作", "", "", ["read_file", "read_project", "write_file", "play_game", "search_files"])
    agent = Agent(role, svc.model, registry, ctx, system="做游戏", max_steps=12)
    result = asyncio.run(agent.run("制作游戏"))
    requests = svc.model.requests
    assert result.diagnostics["read_progress"]["longest_streak"] == 5
    assert result.diagnostics["folded_read_chars"] > 0
    assert not any("_read_page" in m for request in requests for m in request["messages"])
    assert "内容未变" in requests[2]["messages"][-1]["content"]
    assert "连续 3 轮" in requests[4]["messages"][-1]["content"]
    assert "连续 5 轮" in requests[6]["messages"][-1]["content"]
    assert {"read_file", "write_file", "play_game"} <= set(requests[6]["tools"])
    assert not set(requests[6]["tools"]).intersection(read_progress.PAUSED)
    assert "read_project" in requests[5]["tools"] and "read_project" in requests[7]["tools"]
    assert not any("连续 5 轮" in str(m.get("content")) for m in requests[7]["messages"])
    assert svc.storage.read_game_file(project["id"], "ok.js") == "export const ok = true;"


def test_real_compaction_keeps_read_index_but_restores_missing_source_on_demand(services):
    def script(messages, tools):
        step = len(svc.model.requests)
        if step <= 2:
            return reply("", call("read_file", path=("src/rules.js", "src/view.js")[step - 1]))
        if step <= 5:
            return reply("", call("read_file", path="src/rules.js", offset=step - 3, limit=14 - step))
        return reply("已完成查阅。")

    svc = services(script)
    svc.settings.update({"agent": {"auto_compact_token_limit": 0, "context_budget": 16000, "llm_compaction": False}})
    pid = svc.storage.create_project("跨压缩", "web", "2d")["id"]
    for name in ("rules", "view"):
        svc.storage.write_game_file(pid, f"src/{name}.js", "\n".join(
            f"export const {name}{i} = {i}; //" + "x" * 64 for i in range(100)))
    ctx = ToolContext(svc, pid, role="agent", task_id="build", state=dict(single_agent=True, agent_game_gate=1))
    role = Role("agent", "制作", "", "", ["read_file", "write_file"])
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system="制作", max_steps=8).run("核对玩法"))
    requests = svc.model.requests
    assert result.diagnostics["context_compactions"] >= 1
    checkpoint = requests[2]["messages"][2]["content"]
    assert "已读文件" in checkpoint and "L1-100 rules0" in checkpoint
    assert "export const rules0" in tool_results(requests[3]["messages"])[-1]
    assert "内容未变" in tool_results(requests[4]["messages"])[-1]
    assert any("连续 3 轮" in m["content"] for m in requests[5]["messages"] if m["role"] == "user")


@pytest.mark.parametrize("changed", [False, True])
def test_second_submission_can_recover_an_untouched_web_starter_after_model_error(services, changed):
    def script(messages, tools):
        raise LLMError("model request failed", code="model_error")

    svc = services(script)
    svc.settings.update({"agent": {"web_creation_focus": True, "web_art_direction": False}})
    pid = svc.storage.create_project("开局", "web", "2d")["id"]

    async def execute():
        team = Team(svc)
        async def start(prompt):
            run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="ultra",
                             game_wiki_enabled=False, knowledge_enabled=False,
                             generation_options={"image": False, "model3d": False})
            await team.active[run["id"]]
            return run
        first = await start("从零制作一款月球考古游戏。")
        assert first["status"] == "failed" and first["game_production"]["creation_focus"]
        if changed:
            svc.storage.write_game_file(pid, "user.js", "export const userEdit = true;")
        before = svc.storage.game_revision(pid)
        retry = await start("从零制作一款月球考古游戏，请交付完整游戏并实机验收。")
        assert retry["admission_sequence"] == 2
        assert bool(retry["game_production"].get("creation_focus")) == (not changed)
        diagnostics = retry["tasks"][0]["diagnostics"]
        if changed:
            assert "creation_context" not in diagnostics
        else:
            assert diagnostics["creation_context"] == {"status": "ready", "reads": 3}
            assert 'lookup_api(query="vendor")' in svc.model.requests[-1]["messages"][0]["content"]
        assert svc.storage.game_revision(pid) == before
    asyncio.run(execute())
