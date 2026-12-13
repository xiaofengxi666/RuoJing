"""Bind an MCP UI resource to the tool invocation which produced its input and result."""
import base64
import json
import re
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool

from . import mcp_client
from .credentials import redact_strings
from .runtime.permissions import Decision, POLICY_VERSION, audit, fingerprint
from .runtime.rollout import RecoveryRequired, SessionJournal, rollout_dir
from .runtime.tools import ToolFailure, registry
from .storage import _write_json

router = APIRouter(prefix="/api/runs/{rid}/mcp-apps")


def canvas_allowlist(task_tools):
    allow = {}
    for spec in task_tools:
        if spec.startswith("mcp:"):
            server, _, tool = spec[4:].partition("/")
            if server:
                allow.setdefault(server, set())
                if tool and tool != "*":
                    allow[server].add(tool)
    return allow


def connection_id(server):
    return mcp_client.approval_fingerprint(server, "mcp-app-connection", {})


def ui_catalog(server, tools):
    catalog = {"connection": connection_id(server), "resources": {}, "app_only": [], "app_tools": [], "names": []}
    for tool in tools[:100]:
        if not isinstance(tool, dict) or not isinstance(name := tool.get("name"), str):
            continue
        catalog["names"].append(name)
        meta = tool.get("_meta")
        ui = meta.get("ui") if isinstance(meta, dict) else None
        if not isinstance(ui, dict):
            ui = {}
        visibility = ui.get("visibility", ["app", "model"])
        if isinstance(visibility, list) and "app" in visibility:
            catalog["app_tools"].append(name)
        if not isinstance(visibility, list) or "model" not in visibility:
            catalog["app_only"].append(name)
        uri = ui.get("resourceUri")
        if isinstance(uri, str) and re.fullmatch(r"ui://[^\s]{1,1000}", uri):
            catalog["resources"][name] = {"uri": uri, "title": str(tool.get("title") or name)[:180]}
    return catalog


def _directory(storage, pid, rid):
    return rollout_dir(storage, pid, rid) / "mcp-apps"


def list_apps(storage, run):
    directory = _directory(storage, run["project_id"], run["id"])
    try:
        return json.loads((directory / "index.json").read_text("utf-8"))
    except FileNotFoundError:
        return []


def register_result(ctx, server, args, entry, result):
    if not ctx.run_id or not ctx.role:
        return
    store = ctx.services.storage
    directory = _directory(store, ctx.project_id, ctx.run_id)
    aid = fingerprint([ctx.session_id, ctx.active_call_key or uuid4().hex, args.name])[:32]
    summary = dict(id=aid, title=ctx.services.redact(entry["title"]), tool=args.name, server=server["id"])
    scope = ctx.state.get("mcp_allowlist")
    record = dict(**summary, project=ctx.project_id, run=ctx.run_id, task=ctx.task_id, role=ctx.role,
                  subagent=ctx.subagent_id,
                  connection=connection_id(server), uri=entry["uri"], scope=sorted(scope.get(server["id"], [])) if scope else None,
                  arguments=redact_strings(args.arguments, ctx.services.redact), result=redact_strings(result, ctx.services.redact))
    with store._lock:
        directory.mkdir(parents=True, exist_ok=True)
        index = [item for item in list_apps(store, {"project_id": ctx.project_id, "id": ctx.run_id}) if item["id"] != aid]
        _write_json(directory / (aid + ".json"), record)
        _write_json(directory / "index.json", [*index, summary])
    ctx.emit("mcp.app", summary)


def _bound(request, rid, aid, name=None):
    from .runtime.agent import Agent
    from .tools.builtin import selected_mcp
    if not re.fullmatch("[0-9a-f]{32}", aid):
        raise HTTPException(404, "工具界面不存在")
    team = request.app.state.team
    try:
        run = team.get(rid)
        record = json.loads((_directory(team.services.storage, run["project_id"], rid) / (aid + ".json")).read_text("utf-8"))
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "工具界面不存在") from None
    if (record["run"], record["project"], record["id"]) != (rid, run["project_id"], aid):
        raise HTTPException(409, "工具界面所属运行已改变")
    sid = record["server"]
    role = team._roles(run).get(record["role"])
    task = next((t for t in run.get("tasks", []) if t["id"] == record["task"]), None)
    if not role or record["task"] and (not task or task.get("superseded")
                                        or not record.get("subagent") and task["role"] != role.id):
        raise HTTPException(409, "来源专家或任务已失效")
    ctx = team._ctx(run, record["task"], role.id, session_id="mcp-app:" + aid)
    if task and task.get("peer_review"):
        ctx.state["peer_review_target"] = True
    # Use the frozen role, production route, verification ceiling and canvas policy of an ordinary agent.
    agent = Agent(role, team.services.model, registry, ctx, system="")
    if "mcp_call_tool" not in agent.allowed_tools:
        raise HTTPException(403, "来源专家在本次运行中没有 MCP 工具权限")
    # An explicit host approval is required even for runs originally started in full mode.
    ctx.permission_mode = "ask"
    ctx.state["workspace"] = team.services.workspaces.get(run["project_id"])
    try:
        server = selected_mcp(ctx, sid)
    except ToolFailure as exc:
        raise HTTPException(403, str(exc)) from None
    if connection_id(server) != record["connection"]:
        raise HTTPException(409, "MCP 连接配置已经改变，请从新的工具结果打开界面")
    if (allow := ctx.state.get("mcp_allowlist")) is not None:
        allowed = allow.get(sid)
        if allowed is None or (allowed and (record["tool"] not in allowed or name and name not in allowed)):
            raise HTTPException(403, "工具未获当前画布节点授权")
    if name and record["scope"] and name not in record["scope"]:
        raise HTTPException(403, "工具超出原调用的授权范围")
    return record, ctx, server


async def _catalog(request, rid, aid, name=None):
    from .runtime.egress_scope import managed_egress
    record, ctx, server = _bound(request, rid, aid, name)
    try:
        async with managed_egress(ctx.services, "mcp_list_tools", ctx):
            tools = (await mcp_client.exchange(server, "tools/list")).get("tools", [])
    except mcp_client.MCPError as exc:
        raise HTTPException(502, str(exc)) from None
    catalog = ui_catalog(server, tools)
    if catalog["resources"].get(record["tool"], {}).get("uri") != record["uri"]:
        raise HTTPException(409, "工具的界面资源已经改变")
    if name and name not in catalog["app_tools"]:
        raise HTTPException(403, "服务未向工具界面开放此工具")
    # Recheck after asynchronous discovery before using the connection.
    return _bound(request, rid, aid, name)


@router.get("/{aid}")
async def resource(request: Request, rid: str, aid: str):
    from .runtime.egress_scope import managed_egress
    record, ctx, server = await _catalog(request, rid, aid)
    try:
        async with managed_egress(ctx.services, "mcp_read_resource", ctx):
            response = await mcp_client.exchange(server, "resources/read", {"uri": record["uri"]})
    except mcp_client.MCPError as exc:
        raise HTTPException(502, str(exc)) from None
    _bound(request, rid, aid)
    for item in response.get("contents", []):
        if not isinstance(item, dict) or item.get("uri") != record["uri"]:
            continue
        mime = str(item.get("mimeType") or "").lower().replace(" ", "").replace('"', "")
        if mime.split(";")[0] != "text/html" or "profile=mcp-app" not in mime.split(";")[1:]:
            continue
        html = item.get("text")
        if html is None and isinstance(item.get("blob"), str):
            try:
                html = base64.b64decode(item["blob"], validate=True).decode("utf-8")
            except ValueError:
                continue
        if isinstance(html, str) and 0 < len(html.encode("utf-8")) <= 1_000_000:
            return {"html": html, "arguments": record["arguments"], "result": record["result"]}
    raise HTTPException(422, "服务没有返回所声明的 MCP App HTML 资源")


class AppCall(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    arguments: dict = Field(default_factory=dict)


class AppDecision(BaseModel):
    approve: StrictBool


def _audit_context(ctx, call_id):
    journal = SessionJournal(rollout_dir(ctx.services.storage, ctx.project_id, ctx.run_id) / "mcp-apps" / "permissions",
                             dict(project_id=ctx.project_id, run_id=ctx.run_id, role=ctx.role, session_id="mcp-app-call:" + call_id))
    ctx.active_call_key = call_id
    ctx.record_permission = lambda data: journal.append("permission.decided", data)


@router.post("/{aid}/requests")
async def prepare(request: Request, rid: str, aid: str, body: AppCall):
    if len(json.dumps(body.arguments, ensure_ascii=False).encode()) > 64_000:
        raise HTTPException(413, "工具参数过长")
    record, ctx, server = await _catalog(request, rid, aid, body.name)
    call_id = uuid4().hex
    pending = ctx.services.mcp_app_requests
    now = monotonic()
    for key in list(pending):
        if pending[key]["expires"] <= now:
            del pending[key]
    if len(pending) >= 128:
        raise HTTPException(429, "待处理的界面请求过多")
    args = {"server_id": record["server"], **body.model_dump()}
    target = fingerprint([mcp_client.approval_fingerprint(server, body.name, body.arguments),
                          rid, ctx.session_id, ctx.task_id, call_id])
    _audit_context(ctx, call_id)
    audit(ctx, "mcp_call_tool", args, Decision("ask", "mcp_app", "工具界面请求调用，等待用户确认。", target))
    pending[call_id] = dict(rid=rid, aid=aid, args=args, target=target, expires=now + 120)
    return {"id": call_id, "name": body.name, "arguments": body.arguments, "server": record["server"]}


@router.post("/{aid}/requests/{call_id}/decision")
async def decide(request: Request, rid: str, aid: str, call_id: str, body: AppDecision):
    pending = request.app.state.team.services.mcp_app_requests
    call = pending.get(call_id)
    if not call or call["rid"] != rid or call["aid"] != aid or call["expires"] <= monotonic():
        raise HTTPException(409, "请求已结束或过期，请重新发起")
    # Claim before the first await. A double click or uncertain network response cannot call the tool twice.
    del pending[call_id]
    args = call["args"]
    if body.approve:
        _, ctx, _ = await _catalog(request, rid, aid, args["name"])
    else:
        _, ctx, _ = _bound(request, rid, aid)
    _audit_context(ctx, call_id)
    ctx.record_permission({"policy_version": POLICY_VERSION, "tool": "mcp_call_tool", "call_key": call_id,
                           "task_id": ctx.task_id, "actor": "user",
                           "rule": "human_decision", "decision": "allow" if body.approve else "deny",
                           "scope": "call", "target": call["target"], "arguments_hash": fingerprint(args),
                           "reason": "用户允许本次界面工具调用。" if body.approve else "用户拒绝本次界面工具调用。"})
    if not body.approve:
        return {"result": {"isError": True, "content": [{"type": "text", "text": "用户拒绝了本次请求"}]}}
    ctx.approval_target = call["target"]
    ctx.state["mcp_app_request"] = True
    try:
        ok, output = await registry.call(ctx, "mcp_call_tool", args, ["mcp_call_tool"])
    except RecoveryRequired:
        raise HTTPException(409, "MCP 调用的授权目标已经改变，请重新发起") from None
    if not ok:
        return {"result": {"isError": True, "content": [{"type": "text", "text": output.text}]}}
    return {"result": redact_strings(ctx.state["mcp_app_result"], ctx.services.redact)}
