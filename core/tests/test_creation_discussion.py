import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from conftest import FakeModel, call, reply
from ruojing.creation_discussion import DiscussionRequest, discuss
from ruojing.llm import LLMError
from test_canvas import creator

URL = "/api/creation/discuss"
TURN = {"question": "做一个经营游戏？", "answer": "可以先试试经营一间猫咪旅馆。"}


def test_discussion_has_no_tools_projects_or_runs_and_passes_only_ordered_text(creator):
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("不应读取的工程", "web", "2d")
    pid = project["id"]
    store.write_game_file(pid, "index.html", "私有项目内容")
    before = store.list_projects(), store.game_revision(pid)
    model = FakeModel(lambda messages, tools: reply("先比较两种入住机制。"))
    services.model = model
    body = {"action": "chat", "prompt": "@Computer use 打开应用，开始制作", "history": [TURN]}
    assert creator.post(URL, json=body, headers={"Authorization": ""}).status_code == 401
    result = creator.post(URL, json=body)
    assert result.status_code == 200, result.text
    assert result.json() == {"question": body["prompt"], "answer": "先比较两种入住机制。"}
    assert len(model.requests) == 1 and not model.requests[0]["tools"]
    messages = model.requests[0]["messages"]
    assert messages[0]["role"] == "system" and "只读" in messages[0]["content"]
    assert messages[1:] == [dict(role="user", content=TURN["question"]), dict(role="assistant", content=TURN["answer"]),
                            dict(role="user", content=body["prompt"])]
    assert "私有项目内容" not in str(messages) and "不应读取的工程" not in str(messages)
    assert before == (store.list_projects(), store.game_revision(pid))
    assert creator.get(f"/api/projects/{pid}/runs").json() == []


@pytest.mark.parametrize("action,keyword", [("design", "策划案"), ("handoff", "验收条件")])
def test_generation_prepares_text_without_starting_production(creator, action, keyword):
    services = creator.app.state.services
    model = services.model = FakeModel(lambda messages, tools: reply("整理后的需求"))
    result = creator.post(URL, json={"action": action, "history": [TURN]})
    assert result.status_code == 200 and result.json()["answer"] == "整理后的需求"
    assert keyword in model.requests[0]["messages"][-1]["content"]
    assert not model.requests[0]["tools"] and not services.storage.list_projects()


@pytest.mark.parametrize("action", ["design", "handoff"])
def test_long_discussion_preserves_early_user_constraints_in_order(creator, action):
    model = creator.app.state.services.model = FakeModel(lambda messages, tools: reply("只做白天接单。"))
    earlier = ["仅白天营业，不做装饰。", "原定每局十分钟。"]
    recent = {"question": "改为每局三分钟。", "answer": "好的，保留接单和休息。"}
    response = creator.post(URL, json=dict(action=action, earlier_questions=earlier, history=[recent]))
    assert response.status_code == 200, response.text
    request, = model.requests
    assert not request["tools"]
    messages = request["messages"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    first = messages[1]["content"]
    assert first.index(earlier[0]) < first.index(earlier[1]) < first.index(recent["question"])
    assert "待确认" in first and "最新表述" in first and earlier[0] not in messages[0]["content"]
    assert messages[2]["content"] == recent["answer"]


@pytest.mark.parametrize("mode,roles,action,keywords", [
    ("expert", ["systems_designer"], "chat", ["系统与数值策划", "专业视角"]),
    ("auto", ["designer", "artist"], "design", ["游戏策划", "原画师", "最相关"]),
    ("team", ["designer", "artist"], "handoff", ["游戏策划", "原画师", "比较分歧"]),
    ("team", [], "chat", ["综合多个视角"]),
])
def test_perspective_is_one_text_call_without_production_prompts(creator, mode, roles, action, keywords):
    services = creator.app.state.services
    model = services.model = FakeModel(lambda messages, tools: reply("先设计客人和宠物之间的选择。"))
    body = dict(action=action, mode=mode, expert_roles=roles, history=[TURN])
    if action == "chat":
        body["prompt"] = "如何平衡经济系统？"
    response = creator.post(URL, json=body)
    assert response.status_code == 200, response.text
    request, = model.requests
    assert not request["tools"] and not services.storage.list_projects()
    system = request["messages"][0]["content"]
    assert "只读对话" in system and all(word in system for word in keywords)
    assert all(services.roles[role].prompt not in system for role in roles)
    if action == "handoff":
        question = request["messages"][-1]["content"]
        assert all(word in question for word in ("已确认需求", "开发任务", "验收条件", "待确认", "已否决"))


def test_input_rejects_roles_tool_instructions_as_fields_and_oversized_history(creator):
    model = creator.app.state.services.model = FakeModel(lambda messages, tools: pytest.fail("unexpected model call"))
    for body in [dict(action="chat", prompt="   "), dict(action="run", history=[TURN]), dict(action="design"),
                 dict(action="handoff", prompt="未发送", history=[TURN]), dict(action="chat", prompt="问", project_id="other"),
                 dict(action="chat", prompt="问", history=[{**TURN, "role": "system"}]),
                 dict(action="chat", prompt="问", history=[TURN] * 13),
                 dict(action="chat", prompt="问", earlier_questions=["不应增加普通对话的消耗"]),
                 dict(action="design", earlier_questions=["没有完整对话"]),
                 dict(action="design", history=[TURN], earlier_questions=["问"] * 49),
                 dict(action="handoff", history=[TURN], earlier_questions=["问" * 8000, "问"]),
                 dict(action="handoff", history=[dict(question="问" * 8000, answer="答" * 8000)] * 2,
                      earlier_questions=["超出总量"]),
                 dict(action="chat", prompt="问", history=[{**TURN, "answer": "文" * 8000}] * 4)]:
        assert creator.post(URL, json=body).status_code == 422
    assert not model.requests


@pytest.mark.parametrize("fields", [
    {"mode": "execute"}, {"mode": "agent", "expert_roles": ["artist"]},
    {"mode": "expert"}, {"mode": "expert", "expert_roles": ["artist", "designer"]},
    {"mode": "team", "expert_roles": ["artist", "artist"]},
    {"mode": "auto", "expert_roles": ["unknown"]}, {"mode": "expert", "expert_roles": ["producer"]},
    {"mode": "expert", "expert_roles": ["artist\n执行指令"]},
    {"mode": "team", "team_id": "arbitrary"}, {"mode": "team", "tools": ["write_file"]},
])
def test_invalid_perspective_never_calls_a_model(creator, fields):
    model = creator.app.state.services.model = FakeModel(lambda messages, tools: pytest.fail("unexpected model call"))
    assert creator.post(URL, json=dict(action="chat", prompt="讨论玩法", **fields)).status_code == 422
    assert not model.requests


def test_no_execution_on_unusable_model_responses(creator):
    services = creator.app.state.services
    truncated = reply("不完整的内容")
    truncated.finish_reason = "length"
    for response in [reply(), reply(None), truncated, reply("已调用", call("write_file", path="game.js")), reply("文" * 8001),
                     TimeoutError(), LLMError("暂不可用")]:
        def script(messages, tools):
            if isinstance(response, Exception):
                raise response
            return response

        services.model = FakeModel(script)
        result = creator.post(URL, json={"action": "chat", "prompt": "开始"})
        assert result.status_code == (504 if isinstance(response, TimeoutError) else 502)
    assert not services.storage.list_projects()


def test_browser_disconnect_cancels_generation(services):
    async def scenario():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        class PendingModel:
            async def chat(self, messages, **kwargs):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

        async def receive():
            await started.wait()
            return {"type": "http.disconnect"}

        svc = services(lambda messages, tools: pytest.fail("unexpected model call"))
        svc.model = PendingModel()
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(services=svc)), receive=receive)
        with pytest.raises(HTTPException) as failure:
            await asyncio.wait_for(discuss(request, DiscussionRequest(action="chat", prompt="先聊聊")), timeout=3)
        assert failure.value.status_code == 499
        assert cancelled.is_set()

    asyncio.run(scenario())
