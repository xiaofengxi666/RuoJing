import asyncio

from PIL import Image

from conftest import reply
from ruojing.runtime.agent import Agent
from ruojing.runtime.tools import ToolContext, registry
from test_api import client


def test_steering_image_receipts_and_project_scope(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        async def blocked(*args, **kwargs):
            await asyncio.Event().wait()

        services = http.app.state.services
        services.model.chat = blocked
        storage = services.storage
        pid = storage.create_project("图片补充", "web", "2d")["id"]
        other = storage.create_project("另一个项目", "web", "2d")["id"]
        run = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="分析角色配色", mode="expert", role="designer")).json()
        url = f"/api/runs/{run['id']}/steering"

        def register(project_id, name, kind="image"):
            path = storage.new_asset_path(project_id, kind, ".png")
            Image.new("RGB", (3, 2), "purple").save(path)
            return storage.add_asset(project_id, kind, path, name=name, source="upload")

        first = register(pid, "参考图一.png")
        second = register(pid, "参考图二.png")
        foreign = register(other, "外部图.png")
        wrong_kind = register(pid, "模型", "model")
        bad = register(pid, "损坏.png")
        storage.asset_path(pid, bad).write_bytes(b"invalid PNG content")
        refs = [dict(kind="asset", ref=image["id"]) for image in [first, second]]
        body = dict(request_id="image-only", attachment_refs=refs)
        response = http.post(url, json=body)
        assert response.status_code == 200, response.text
        item = response.json()
        assert item["text"] == ""
        assert [image["ref"] for image in item["attachments"]] == [first["id"], second["id"]]
        assert item["attachments"][0]["url"] == first["url"] and item["attachments"][0]["width"] == 3
        assert http.post(url, json=body).json() == item
        assert http.post(url, json={**body, "attachment_refs": refs[::-1]}).status_code == 409
        for invalid in ([dict(kind="asset", ref=image["id"])] for image in (foreign, wrong_kind, bad)):
            assert http.post(url, json=dict(request_id="invalid", attachment_refs=invalid)).status_code == 409
        assert http.post(url, json=dict(request_id="invalid", attachment_refs=[dict(kind="file", ref="../a.png")])).status_code == 409
        assert http.post(url, json=dict(request_id="empty", text="  ")).status_code == 422
        assert http.post(url, json=dict(request_id="too-many", attachment_refs=refs * 6)).status_code == 422
        assert storage.find_run(run["id"])["steering"] == [item]
        assert http.get(f"/api/runs/{run['id']}").json()["steering"] == [item]
        assert http.post(f"/api/runs/{run['id']}/cancel").status_code == 200
        assert http.post(url, json=body).json()["attachments"] == item["attachments"]


def test_working_agent_receives_image_references_and_view_tool(services):
    requests = []

    def answer(messages, tools):
        requests.append((messages.copy(), tools))
        return reply("已检查参考图")

    svc = services(answer)
    pid = svc.storage.create_project("专家收图", "web", "2d")["id"]
    item = dict(id="image-input", seq=1, text="调整主色", attachments=[
        dict(kind="asset", ref="ast_reference", name="配色.png", asset_kind="image")])
    ctx = ToolContext(svc, pid, task_id="design", session_id="task:design", steering=lambda: [item])
    agent = Agent(svc.roles["designer"], svc.model, registry, ctx, system="设计师")
    asyncio.run(agent.run("设计角色"))
    messages, tools = requests[0]
    message = next(m for m in messages if m["role"] == "user" and "调整主色" in m["content"])
    assert "配色.png" in message["content"] and "asset_id=ast_reference" in message["content"]
    assert any(tool["function"]["name"] == "view_image" for tool in tools)
    assert item["received_by"] == ["task:design"]
