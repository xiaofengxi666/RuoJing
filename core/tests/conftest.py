import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.llm import ChatResult, ToolCall  # noqa: E402


class FakeModel:
    """Scripted chat model: `script(messages, tools)` returns a ChatResult; every request is recorded."""

    def __init__(self, script):
        self.script = script
        self.requests = []

    async def chat(self, messages, tools=None, *, on_delta=None, model=None):
        self.requests.append({"messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools or []]})
        result = self.script(messages, tools or [])
        if on_delta and result.content:
            on_delta(result.content)
        return result


def call(name, **arguments):
    return ToolCall(id=f"call_{name}_{len(json.dumps(arguments))}", name=name, arguments=json.dumps(arguments, ensure_ascii=False))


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
def services(tmp_path):
    from ruojing import tools  # noqa: F401
    from ruojing.services import Services
    from ruojing.tools import builtin  # noqa: F401

    def make(script):
        return Services.create(tmp_path, model=FakeModel(script))

    return make
