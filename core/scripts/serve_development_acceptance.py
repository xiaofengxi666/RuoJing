"""Explicitly isolated synthetic model for browser acceptance. Never calls a provider."""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.llm import ChatResult, ToolCall  # noqa: E402
from ruojing.services import Services  # noqa: E402
from ruojing.app import app  # noqa: E402


class AcceptanceModel:
    async def chat(self, messages, tools=None, **kwargs):
        await asyncio.sleep(.25)
        if str(messages[0].get("content", "")).startswith("你是若境生态开发助手"):
            source = messages[-1]["content"].split("当前草稿：\n", 1)[1].split("\n本次需求：\n", 1)[0]
            artifact = json.loads(source)
            artifact["name"] = "合成测试 · 手机交付检查"
            if "skills" in artifact:
                artifact["skills"][0]["instructions"] += "\n合成测试步骤：核对暂停、恢复和触控按钮。"
            else:
                artifact["instructions"] += "\n合成测试步骤：核对暂停、恢复和触控按钮。"
            result = dict(artifact=artifact, summary="隔离验收的合成模型回复：已补充暂停、恢复与手机触控检查。",
                          trial_prompt="在合成测试工程中检查开始、暂停与重开，不增加新关卡。")
            return ChatResult(content=json.dumps(result, ensure_ascii=False), usage={"prompt_tokens": 80, "completion_tokens": 60})
        if any(tool["function"]["name"] == "submit_plan" for tool in tools or []) and not any(m["role"] == "tool" for m in messages):
            plan = dict(summary="隔离验收的合成计划，等待用户确认。", tasks=[dict(id="fixture_game", role="web_engineer",
                        title="合成试运行任务", instructions="核对已有工程的开始和重开。")],
                        acceptance=dict(goal="合成夹具中的工程检查", criteria=[dict(id="fixture_build", description="工程可检查",
                                        method="engine_validate", procedure="运行工程校验并记录结果。")]))
            return ChatResult(tool_calls=[ToolCall(id="fixture_plan", name="submit_plan", arguments=json.dumps(plan, ensure_ascii=False))],
                              usage={"prompt_tokens": 60, "completion_tokens": 40})
        return ChatResult(content="隔离验收：合成计划已提交。", usage={"prompt_tokens": 20, "completion_tokens": 10})


original_create = Services.create


def create_services(cls, root=None, model=None, **kwargs):
    return original_create(root=root, model=AcceptanceModel(), **kwargs)


if __name__ == "__main__":
    if os.environ.get("RUOJING_DEVELOPMENT_FIXTURE") != "isolated-synthetic":
        raise SystemExit("This acceptance server requires its isolated fixture environment.")
    Services.create = classmethod(create_services)
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
