import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.llm import ChatResult, ToolCall  # noqa: E402


TEST_AUTH_TOKEN = "fixture-creator-token-only-for-tests-0123456789"


@pytest.fixture
def restricted_child_workspace(tmp_path):
    """Let the same Windows account access its fixtures after dropping admin rights."""
    if sys.platform == "win32":
        # pytest creates tmp_path with mode 0700. On an elevated runner the owner
        # can be Administrators, which the restricted child cannot use. Grant
        # only the current user access, keeping the mandatory integrity label.
        identity = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"])
        sid = identity.strip().rsplit(b",", 1)[-1].strip(b'"').decode("ascii")
        subprocess.run(["icacls.exe", str(tmp_path), "/grant", f"*{sid}:(OI)(CI)M"], check=True)


@pytest.fixture(autouse=True)
def offline_game_wiki(monkeypatch):
    """Ordinary production-task tests freeze a fixture SHA without contacting AtomGit."""
    from ruojing import game_wiki

    def serve(request):
        if request.url.path.endswith("/branches/main"):
            return httpx.Response(200, json={"commit": {"id": "f" * 40}})
        return httpx.Response(404)

    monkeypatch.setattr(game_wiki, "_client", lambda: httpx.Client(transport=httpx.MockTransport(serve)))


def enable_shared_context(service, pid):
    """Legacy library scenarios explicitly opt into the new project's shared context."""
    from ruojing.workspaces import WorkspaceUpdate
    current = service.workspaces.get(pid)
    service.workspaces.update(pid, WorkspaceUpdate(expected_version=current['version'],
        shared_skills=True, shared_memory=True, shared_knowledge=True))


def creator_client(monkeypatch, **kwargs):
    """Use production authentication with an explicit fixture credential, never bypass it."""
    from fastapi.testclient import TestClient
    from ruojing.app import app
    monkeypatch.setenv("RUOJING_AUTH_TOKEN", TEST_AUTH_TOKEN)
    monkeypatch.setenv("RUOJING_CREATOR_HOSTS", "127.0.0.1,localhost,::1,testserver")
    headers = {"Authorization": "Bearer " + TEST_AUTH_TOKEN, **kwargs.pop("headers", {})}
    return TestClient(app, headers=headers, **kwargs)


class FakeModel:
    """Scripted chat model: `script(messages, tools)` returns a ChatResult; every request is recorded."""

    def __init__(self, script):
        self.script = script
        self.requests = []

    async def chat(self, messages, tools=None, *, on_delta=None, model=None, on_retry=None, max_tokens=None,
                   on_tool_call=None, reasoning_effort=None, escalate_output=False):
        self.requests.append({"messages": json.loads(json.dumps(messages)),
                              "tools": [t["function"]["name"] for t in tools or []], "max_tokens": max_tokens,
                              "model": model, "reasoning_effort": reasoning_effort,
                              "escalate_output": escalate_output})
        result = self.script(messages, tools or [])
        if on_delta and result.content:
            on_delta(result.content)
        if on_tool_call and result.tool_calls:
            for idx, tc in enumerate(result.tool_calls):
                maybe = on_tool_call(tc, idx)
                if hasattr(maybe, "__await__"):
                    await maybe
        return result


def call(tool_name, **arguments):
    # Infrastructure scenarios use build checks as their explicit acceptance.
    # Behavioral tests supply their own contract; production has no such default.
    if tool_name == "submit_plan" and "acceptance" not in arguments:
        arguments["acceptance"] = dict(goal="测试夹具的工程验收", criteria=[
            dict(id="build_check", description="工程校验成功", method="engine_validate", procedure="调用工程校验并检查结果"),
            dict(id="run_check", description="工程运行成功", method="engine_run", procedure="调用运行并检查结果")])
    return ToolCall(id=f"call_{tool_name}_{len(json.dumps(arguments))}", name=tool_name, arguments=json.dumps(arguments, ensure_ascii=False))


def reply(text="", *calls):
    return ChatResult(content=text, tool_calls=list(calls), usage={"prompt_tokens": 10, "completion_tokens": 5})


def tool_results(messages):
    return [m["content"] for m in messages if m["role"] == "tool"]


def role_of(messages):
    system = messages[0]["content"]
    for line in system.splitlines():
        if line.startswith("# 你的角色："):
            return line.removeprefix("# 你的角色：")
    return ""


@pytest.fixture
def team_cli_peer(monkeypatch):
    command = (sys.executable, "-u", str(Path(__file__).parent / "fixtures" / "team_cli.py"))
    monkeypatch.setattr("ruojing.runtime.codex_agent.codex_app_server_command", lambda: command)
    monkeypatch.setattr("ruojing.runtime.claude_code.claude_code_command", lambda _: command)


@pytest.fixture
def services(tmp_path):
    from ruojing import tools  # noqa: F401
    from ruojing.services import Services
    from ruojing.tools import builtin  # noqa: F401

    instances = []

    def make(script):
        service = Services.create(tmp_path, model=FakeModel(script))
        instances.append(service)
        return service

    yield make
    for service in instances:
        service.preview.close()


@pytest.fixture
def scripted_playtesting(monkeypatch):
    """Existing team regressions use a controlled browser/vision adapter, but real evidence gates.

    Real Chromium and failure detection are separately exercised in test_playtesting.py.
    No production gate or team task is bypassed by this fixture.
    """
    import base64
    from ruojing.engines.web import WebEngine
    from ruojing.tools import playtest

    async def browser(_browser, game_dir, output, scenario, *,
                      allowed_files=None, production=False, require_performance=True, require_audio=True, extra_pages=2,
                      teaching_window=None):
        if allowed_files is not None:
            assert scenario.entry in allowed_files and (game_dir / scenario.entry).is_file()
        output.mkdir(parents=True, exist_ok=True)
        (output / "frame.png").write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"))
        return dict(name=scenario.name, device=scenario.device, ok=True, steps=[], initial={},
            checks=[dict(area=area, label=area, passed=True, actual="observed") for area in ("start", "controls", "progress", "ending", "restart")],
            screenshots=[dict(file="frame.png", label="受控浏览器夹具")], errors=[], blocked_requests=[],
            input_actions=["touch" if scenario.device == "mobile" else "key"])

    original = FakeModel.chat

    async def chat(self, messages, tools=None, **kwargs):
        if isinstance(messages[0]["content"], list):
            return reply(json.dumps(dict(observations="受控视觉评审", issues=[], limitations="静态图不能证明趣味性"), ensure_ascii=False))
        if "# 你的角色：游戏体验 /" not in messages[0]["content"]:
            return await original(self, messages, tools, **kwargs)
        self.requests.append({"messages": json.loads(json.dumps(messages)),
            "tools": [tool["function"]["name"] for tool in tools or []], "max_tokens": kwargs.get("max_tokens")})
        done = tool_results(messages)
        if len(done) < 2:
            return reply("", call("play_game", name="受控玩法流程", device="desktop" if not done else "mobile",
                steps=[dict(action="inspect", label="受控输入由浏览器适配器提供")]))
        records = [json.loads(text) for text in done[:2]]
        if any(not record["ok"] for record in records):
            return reply("", call("report_experience", passed=False, summary="重开按钮无效",
                evidence_ids=[record["id"] for record in records], issues=[dict(severity="major", owner="web_engineer",
                    detail="结算后点击重开，phase 仍为 lost，应恢复 playing；请修复重开按钮。")]))
        if len(done) < 4:
            return reply("", call("review_playtest", evidence_id=records[len(done) - 2]["id"], focus="检查布局与反馈"))
        return reply("", call("report_experience", passed=True, summary="受控玩法断言与截图检查通过",
            evidence_ids=[record["id"] for record in records], unverified=["长期趣味性需真人试玩"]))

    monkeypatch.setattr(WebEngine, "browser", lambda _: "fixture-browser")
    monkeypatch.setattr(playtest, "run_scenario", browser)
    monkeypatch.setattr(FakeModel, "chat", chat)
    return browser
