import asyncio
import base64

from conftest import reply

from ruojing.runtime.tools import ToolContext, registry

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")


def test_view_image_sends_assets_and_project_images_to_the_vision_model(services):
    svc = services(lambda messages, tools: reply("画面里有一只猫"))
    svc.settings.update({"llm": {"vision_model": "vision-x"}})
    project = svc.storage.create_project("看图", "web", "2d")
    pid = project["id"]

    asset_path = svc.storage.new_asset_path(pid, "image", ".png", "cat")
    asset_path.write_bytes(PNG)
    asset = svc.storage.add_asset(pid, "image", asset_path, name="cat", source="test")
    svc.storage.write_game_bytes(pid, "images/hero.png", PNG)
    shot = svc.storage.project_dir(pid) / "runtime/playtests/evidence/frame.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(PNG)
    ctx = ToolContext(svc, pid, role="artist")

    async def call(arguments):
        return await registry.call(ctx, "view_image", arguments, ["view_image"])

    ok, output = asyncio.run(call({"asset_id": asset["id"], "question": "是什么？"}))
    assert ok and output.text == "画面里有一只猫"
    request = svc.model.requests[-1]
    assert request["model"] == "vision-x"
    assert request["max_tokens"] == 1600
    content = request["messages"][0]["content"]
    assert content[0]["type"] == "text" and "是什么" in content[0]["text"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")

    ok, output = asyncio.run(call({"path": "images/hero.png"}))
    assert ok and output.text == "画面里有一只猫"

    ok, output = asyncio.run(call({"path": "runtime/playtests/evidence/frame.png"}))
    assert ok and output.text == "画面里有一只猫"

    ok, output = asyncio.run(call({"asset_id": asset["id"], "reference_path": "images/hero.png",
                                   "question": "差异在哪？"}))
    assert ok and output.text == "画面里有一只猫"
    content = svc.model.requests[-1]["messages"][0]["content"]
    assert len(content) == 3
    assert "参考图" in content[0]["text"] and "当前" in content[0]["text"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[2]["image_url"]["url"].startswith("data:image/png;base64,")

    ok, output = asyncio.run(call({"path": "images/hero.png", "reference_asset_id": asset["id"]}))
    assert ok and output.text == "画面里有一只猫"

    ok, output = asyncio.run(call({"asset_id": "ast_missing"}))
    assert not ok and "找不到该图片资产" in output.text
    ok, output = asyncio.run(call({"asset_id": asset["id"], "reference_asset_id": "ast_missing"}))
    assert not ok and "找不到参考图资产" in output.text
    ok, output = asyncio.run(call({"path": "../secret.png"}))
    assert not ok and "找不到图片文件" in output.text
    ok, output = asyncio.run(call({"path": "images/hero.png", "asset_id": asset["id"]}))
    assert not ok and "必须且只能" in output.text
    ok, output = asyncio.run(call({"asset_id": asset["id"], "reference_asset_id": asset["id"],
                                   "reference_path": "images/hero.png"}))
    assert not ok


import pytest


@pytest.mark.parametrize("base_url,setting,expected", [
    # deepseek-flash 自动思考时实测把 1600 的输出全部用于推理、正文为空，视觉请求改为关闭思考。
    ("https://api.deepseek.com", "auto", "off"),
    ("https://api.deepseek.com", "low", "low"),  # 用户手动指定的强度不变
    ("https://example.test/v1", "auto", "auto"),  # 不支持思考控制的端点不受影响
])
def test_vision_tool_calls_turn_off_automatic_reasoning(services, base_url, setting, expected):
    svc = services(lambda messages, tools: reply("画面里有一只猫"))
    svc.settings.update({"llm": {"base_url": base_url, "model": "deepseek-flash", "vision_model": "",
                                 "reasoning_effort": setting}})
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "images/hero.png", PNG)
    records = []
    ctx = ToolContext(svc, pid, role="artist", record_model_call=records.append)
    ok, output = asyncio.run(registry.call(ctx, "view_image", {"path": "images/hero.png"}, ["view_image"]))
    assert ok and output.text == "画面里有一只猫"
    assert svc.model.requests[-1]["reasoning_effort"] == expected
    assert records[-1].get("reasoning_effort", "auto") == expected
    assert "finish_reason" in records[-1]
    # 不带图片的工具内模型请求保持原设置
    asyncio.run(ctx.chat([{"role": "user", "content": "只有文字"}], max_tokens=100))
    assert svc.model.requests[-1]["reasoning_effort"] == setting
