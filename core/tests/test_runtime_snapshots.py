"""Reviewed wire contracts. See docs/ci-validation.md for updating an individual snapshot."""
import asyncio
import json
import os
from pathlib import Path

from conftest import call, creator_client, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry

SNAPSHOTS = Path(__file__).with_name("snapshots")


def assert_snapshot(name, value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    text = text.rstrip() + "\n"
    path = SNAPSHOTS / name
    if os.environ.get("RUOJING_UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    assert path.exists(), f"Missing reviewed baseline: {path}"
    assert text == path.read_text("utf-8"), f"Review protocol changes before updating {path.name}"


def test_web_engineer_system_prompt_snapshot(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("快照工程", "web", "2d")
    assert_snapshot("web_engineer_system.md", Team(svc)._system(svc.roles["web_engineer"], project))


def test_runtime_tool_schema_snapshot(services):
    services(lambda messages, tools: reply("unused"))
    names = registry.names()
    specs = registry.specs(names)
    assert [spec["function"]["name"] for spec in specs] == names
    assert_snapshot("runtime_tool_schemas.json", specs)


def assert_http_contract(name, app):
    document = app.openapi()
    paths = {}
    for path, item in document["paths"].items():
        methods = {}
        for method, operation in item.items():
            if method not in {"get", "post", "put", "patch", "delete", "head", "options", "trace"}:
                methods[method] = operation  # Shared path parameters and references.
                continue
            fields = {k: v for k, v in operation.items()
                      if k not in {"summary", "description", "operationId", "tags", "externalDocs"}}
            fields["responses"] = {
                status: {k: v for k, v in response.items() if k != "description"}
                for status, response in operation["responses"].items()
            }
            methods[method] = fields
        paths[path] = methods
    contract = {k: v for k, v in document.items() if k in {"openapi", "components", "security", "webhooks"}}
    assert_snapshot(name, {**contract, "paths": paths})


def test_creator_openapi_snapshot():
    from ruojing.app import app
    assert_http_contract("creator_openapi.json", app)


def test_project_responses_expose_frontend_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    details = {"name": "契约项目", "engine": "web", "dimension": "2d", "description": "项目列表与详情"}
    with creator_client(monkeypatch) as http:
        response = http.post("/api/projects", json=details)
        assert response.status_code == 200, response.text
        created = response.json()
        pid = created["id"]
        assert isinstance(pid, str) and pid
        detail = http.get(f"/api/projects/{pid}")
        listing = http.get("/api/projects")
        assert detail.status_code == listing.status_code == 200
        only_project, = listing.json()
        expected = {**details, "id": pid, "preview_url": f"/play/{pid}/index.html"}
        for project in (created, detail.json(), only_project):
            assert {k: project[k] for k in expected} == expected
            for field in ("created_at", "updated_at"):
                assert isinstance(project[field], str) and project[field]


def test_storefront_openapi_and_response_contract(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from ruojing.payments.alipay import PayConfig
    from ruojing.payments.public_app import create_storefront

    product = {"id": "snapshot_game", "title": "协议测试", "description": "独立商店",
               "price_cents": 990, "support": "support@example.com"}
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    (tmp_path / "product.json").write_text(json.dumps(product, ensure_ascii=False), encoding="utf-8")
    storefront = create_storefront(tmp_path, PayConfig(mode="demo"))
    with TestClient(storefront, base_url="http://localhost", headers={"X-Ruojing-Store": "1"}) as http:
        assert_http_contract("storefront_openapi.json", http.app)
        response = http.get("/api/store")
        assert response.status_code == 200
        assert response.json() == dict(product=product, mode="demo", ready=True, issue="",
                                       trial=False, entitled=False, order=None)


def test_write_read_events_and_messages_snapshot(services, monkeypatch):
    from ruojing import events
    monkeypatch.setattr(events, "now", lambda: "2026-10-23T00:00:00.000+00:00")

    def script(messages, tools):
        outputs = tool_results(messages)
        if not outputs:
            return reply("写入文件", call("write_file", path="note.txt", content="可回放的内容"))
        if len(outputs) == 1:
            return reply("检查文件", call("read_file", path="note.txt"))
        return reply("文件已经写入并回读确认。")

    svc = services(script)
    project = svc.storage.create_project("事件快照", "web", "2d")
    ctx = ToolContext(svc, project["id"], run_id="run_snapshot", task_id="t1", role="web_engineer")
    agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="固定测试系统提示")
    result = asyncio.run(agent.run("写文件并检查"))
    assert result.status == "completed" and not result.tool_errors

    recorded = svc.bus.history("run_snapshot")
    for event in recorded:
        event["project_id"] = "prj_snapshot"
        # Real durations are deliberately excluded; payload fields and event order
        # remain checked. No real model, browser, timer or external service is used.
        if "elapsed_ms" in event["data"]:
            event["data"]["elapsed_ms"] = 0
    assert_snapshot("write_read_events.json", recorded)
    assert_snapshot("write_read_messages.json", agent.messages)
