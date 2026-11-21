"""Isolated knowledge UI fixture. Scripted model, no credentials or external requests.

Run from core after building web: python -B scripts/serve_knowledge_acceptance.py --output <new directory> --port <port>
The scripted expert reads one catalog entry through the real read_knowledge tool, so the run record is genuine.
"""
import argparse
import asyncio
import base64
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
import httpx
from fastapi import Request
from ruojing.app import app
from ruojing.library import KnowledgeInput
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services
import ruojing.knowledge_remote as remote
import ruojing.public_http as public_http

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)
target = {}
clock_offset = [0]


def remote_fixture(request):
    """Adapter contract fixture: no public network or user credentials."""
    revision, blob_sha = 'a' * 40, 'b' * 40
    if request.url.host == 'api.juejin.cn':
        return httpx.Response(200, json={'err_no': 0, 'data': [{'article_id': '7480925394184601634', 'article_info': {'user_id': '413072099914717'}}], 'has_more': False})
    if request.url.host == 'open.feishu.cn':
        if request.url.path.endswith('/tenant_access_token/internal'):
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': 'ephemeral-fixture-token'})
        if request.url.path.endswith('/get_node'):
            data = {'node': {'obj_type': 'docx', 'obj_token': 'DocToken'}}
        elif request.url.path.endswith('/raw_content'):
            data = {'content': '只使用授权资产。\n[规范](https://example.org/rules#license)\n[缺失页](knowledge:missing-doc)'}
        else:
            data = {'document': {'title': '飞书素材授权', 'revision_id': 3}}
        return httpx.Response(200, json={'code': 0, 'data': data})
    if request.url.host == 'juejin.cn':
        return httpx.Response(200, text='<h1 class="article-title">掘金制作经验</h1><div id="article-root"><h2>验收</h2><p>每次交付先试玩核心循环。</p></div>')
    if '/commits/' in request.url.path:
        return httpx.Response(200, json={'sha': revision})
    if '/branches/' in request.url.path:
        return httpx.Response(200, json={'commit': {'id': revision}})
    if '/RuoJing-wiki/contents/search/' in request.url.path:
        name = request.url.path.split('/contents/')[1]
        files = {
            'search/index.json': [{'path': 'wiki/classes/class_characterbody2d.md', 'title': 'CharacterBody2D',
                                   'topic': '节点', 'excerpt': '2D 角色移动与碰撞'}],
            'search/unity/manifest.json': ['search/unity/001.json'],
            'search/unity/001.json': [{'url': 'https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Rigidbody.html',
                                      'title': 'Rigidbody', 'topic': '物理', 'excerpt': 'Unity 物理 API'}],
        }
        if name not in files:
            return httpx.Response(404)
        raw = json.dumps(files[name]).encode()
        sha = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        return httpx.Response(200, json={'type': 'file', 'path': name, 'encoding': 'base64',
                                         'content': base64.b64encode(raw).decode(), 'sha': sha})
    if '/git/trees/' in request.url.path:
        return httpx.Response(200, json={'tree': [{'path': 'README.md', 'sha': blob_sha, 'type': 'blob', 'mode': '100644'}]})
    if '/git/blobs/' in request.url.path:
        return httpx.Response(200, json={'sha': blob_sha, 'encoding': 'base64', 'content': base64.b64encode('# 仓库制作规范\n保存资源授权与出处。'.encode()).decode()})
    return httpx.Response(404)


remote._client = lambda: httpx.Client(transport=httpx.MockTransport(remote_fixture))
public_http.fetch_public = lambda url, **kw: {'status': 200, 'text': '<h2 id="license">授权</h2>', 'url': url}


@app.post('/api/fixture/knowledge/advance')
async def advance_clock(request: Request):
    clock_offset[0] += 901
    await asyncio.to_thread(request.app.state.services.library.sources.tick)
    return {'ok': True}


# The production SPA fallback was mounted during app import; fixture API goes before it.
app.router.routes.insert(0, app.router.routes.pop())


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        if not any(tool.get('function', {}).get('name') == 'read_knowledge' for tool in tools or []):
            return ChatResult(content='本次未启用知识库，按任务要求完成隔离验收。')
        if any(message["role"] == "tool" for message in messages):
            return ChatResult(content="已按知识中的跳跃参数完成。此为隔离 UI 验收模型，无真实游戏修改。")
        arguments = json.dumps({"knowledge_id": target["id"], "focus": "土狼时间"}, ensure_ascii=False)
        return ChatResult(tool_calls=[ToolCall(id="call_read", name="read_knowledge", arguments=arguments)])


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(root, model=Model())
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    from ruojing.submissions import TaskGateway
    from ruojing.always_on import AlwaysOn
    application.state.gateway = TaskGateway(svc, team)
    application.state.always_on = AlwaysOn(svc, application.state.gateway)
    original_clock = svc.library.sources._clock
    svc.library.sources._clock = lambda: original_clock() + clock_offset[0]
    project = svc.storage.create_project("知识按需查阅验收 · 平台跳跃", "web", "2d")
    pid = project["id"]
    from ruojing.workspaces import WorkspaceUpdate
    workspace = svc.workspaces.get(pid)
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=workspace['version'], shared_knowledge=True))
    save = lambda **body: svc.library.save("knowledge", KnowledgeInput(status="published", **body))
    save(title="项目约定", content="按钮使用圆角，主色暖橙。", source="用户要求", project_id=pid)
    jump = save(title="平台跳跃手感规范", tags=["跳跃", "手感"], source="策划案 v3", engines=["web", "godot"],
                content="## 跳跃高度\n" + "起跳速度与重力共同决定跳跃高度。" * 120
                        + "\n## 土狼时间\n离开平台 0.1 秒内仍允许起跳。\n## 跳跃缓冲\n落地前 0.12 秒内的跳跃输入有效。")
    save(title="跳跃音效风格", content="跳跃使用短促清脆的音效。", source="音频规范", roles=["sound_designer"])
    save(title="Godot 跳跃节点", content="跳跃使用 CharacterBody2D。", source="引擎文档", engines=["godot"])
    target["id"] = jump["id"]
    run = team.start(pid, "做一个平台跳跃游戏，优化跳跃手感", "expert", "web_engineer")
    await team.active[run["id"]]
    (root / "manifest.json").write_text(json.dumps(dict(project_id=pid, run_id=run["id"], jump_id=jump["id"]),
                                                   ensure_ascii=False), "utf-8")
    svc.library.sources.start()
    try:
        yield
    finally:
        await svc.library.sources.close()
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
