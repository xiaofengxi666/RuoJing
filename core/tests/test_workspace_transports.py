"""Frontend adapters must preserve Core's snapshots, conflicts and approval gates."""
import asyncio
import ast
import base64
import json
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from conftest import TEST_AUTH_TOKEN, call, creator_client, reply, role_of, tool_results
from ruojing.cli import execute, main, parser
from ruojing.cli import execute as execute_cli
from ruojing.client import CoreClient
from ruojing.library import SkillInput
from ruojing.runtime.rollout import JournalError, SessionJournal
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.submissions import RunInput


class ApiCore(CoreClient):
    """Exercise the production routes and gateway through the isolated ASGI service."""
    def __init__(self, http):
        self.http = http

    def request(self, method, path, body=None, *, timeout=30):
        response = self.http.request(method, path, json=body)
        if not response.is_success:
            raise ValueError(f"{response.status_code}: {response.json()['detail']}")
        return response.json()


def adapter(channel, core):
    if channel == "cli":
        return lambda argv: execute(parser().parse_args(argv), core)
    pytest.importorskip("mcp")
    from ruojing.mcp_server import create_server
    server = create_server(core)

    def invoke(name, **arguments):
        content = asyncio.run(server.call_tool(name, arguments))
        return json.loads(content[0].text)
    return invoke


def wait_run(http, rid, predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run = http.get('/api/runs/' + rid).json()
        if predicate(run):
            return run
        time.sleep(.02)
    raise AssertionError(run)


@contextmanager
def live_core(monkeypatch):
    """watch 需要真实的 WebSocket 连接：在随机端口启动生产应用，鉴权不做任何旁路。"""
    import uvicorn
    from ruojing.app import app
    monkeypatch.setenv('RUOJING_AUTH_TOKEN', TEST_AUTH_TOKEN)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    thread = threading.Thread(target=server.run, kwargs=dict(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, 'Core 未能启动'
        time.sleep(.02)
    monkeypatch.setenv('RUOJING_AUTH_TOKEN', TEST_AUTH_TOKEN)  # Core 启动时会从环境中取走凭据
    try:
        yield f'http://127.0.0.1:{sock.getsockname()[1]}'
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()


class RecordingCore(CoreClient):
    """记录经 /api/ws 实时收到的帧，用来区分实时推送与快照补齐。"""
    def __init__(self, url):
        super().__init__(url, TEST_AUTH_TOKEN)
        self.frames = []
        self.listening = threading.Event()  # watch 已订阅、补齐快照并开始等待推送

    @contextmanager
    def events(self, project_id):
        with super().events(project_id) as stream:
            receive = stream.recv

            def recv(timeout):
                self.listening.set()
                frame = receive(timeout)
                if frame is not None:
                    self.frames.append(frame)
                return frame
            stream.recv = recv
            yield stream


def test_mcp_direct_submission_declares_full_task_contract_without_optional_sdk():
    source = Path(__file__).resolve().parents[1] / 'ruojing' / 'mcp_server.py'
    function = next(node for node in ast.walk(ast.parse(source.read_text('utf-8')))
                    if isinstance(node, ast.FunctionDef) and node.name == 'submit_task')
    names = {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}
    assert set(RunInput.model_fields) <= names
    assert {'permission_mode', 'full_access_confirmed'} <= names


def test_mcp_discovery_exposes_full_task_contract_and_write_annotations():
    pytest.importorskip('mcp')
    from ruojing.mcp_server import create_server
    tools = {tool.name: tool for tool in asyncio.run(create_server(object()).list_tools())}
    assert set(RunInput.model_fields) <= tools['submit_task'].inputSchema['properties'].keys()
    assert tools['submit_task'].inputSchema['properties']['mode']['enum'] == ['agent', 'auto', 'team', 'expert']
    assert {'expert_roles', 'generation_options'} <= tools['submit_task'].inputSchema['properties'].keys()
    assert 'expected_revision' in tools['update_memory'].inputSchema['required']
    assert 'expected_version' in tools['set_schedule_enabled'].inputSchema['required']
    for name in ('decide_plan', 'resume_run', 'create_schedule', 'update_memory', 'undo_dream', 'distill_skill'):
        assert tools[name].annotations.readOnlyHint is False
    for name in ('list_runs', 'list_schedules', 'list_dreams', 'get_memories'):
        assert tools[name].annotations.readOnlyHint is True


def test_external_agent_uses_canvas_generation_and_game_frames_over_stdio(services, monkeypatch):
    from contextlib import AsyncExitStack
    from unittest.mock import AsyncMock
    from ruojing.providers.image import GeneratedImage, OpenAIImages
    from test_canvas_generation import PNG

    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    svc = services(lambda *_: reply("unused"))
    monkeypatch.setattr(Services, "create", lambda: svc)
    svc.settings.update({"image": {"default": "openai", "openai": {"api_key": "fixture-only"}}})
    image_provider = AsyncMock(return_value=[GeneratedImage(PNG)])
    monkeypatch.setattr(OpenAIImages, "generate", image_provider)
    pid = svc.storage.create_project("外部智能体", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "index.html", "<!doctype html><title>Fixture</title><button>Ready</button>")

    async def exercise(url):
        params = mcp.StdioServerParameters(command=sys.executable, args=["-m", "ruojing.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]), env={"RUOJING_CORE_URL": url,
            "RUOJING_AUTH_TOKEN": TEST_AUTH_TOKEN, "PYTHONUTF8": "1"})
        async with AsyncExitStack() as stack:
            streams = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(mcp.ClientSession(*streams))
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert {"canvas_check", "canvas_save", "generate_canvas_media", "get_generation", "game_use", "game_frame"} <= names

            async def invoke(tool, **args):
                result = await session.call_tool(tool, {"project_id": pid, **args})
                assert not result.isError, result.content
                return json.loads(result.content[0].text)

            assert (await invoke("canvas_check"))["revision"] is None
            doc = {"nodes": [{"id": "cover", "type": "image", "name": "封面", "x": 1, "y": 1, "data": {"prompt": "游戏封面"}}]}
            revision = (await invoke("canvas_save", doc=doc, expected_revision=None))["revision"]
            conflict = await session.call_tool("canvas_save", {"project_id": pid, "doc": {"nodes": []}, "expected_revision": None})
            assert conflict.isError and "409" in conflict.content[0].text
            args = dict(node_id="cover", expected_revision=revision, request_id="stdio-job")
            job = await invoke("generate_canvas_media", **args)
            assert (await invoke("generate_canvas_media", **args))["id"] == job["id"]
            for _ in range(50):
                job = await invoke("get_generation", job_id=job["id"])
                if job["status"] not in {"queued", "running"}:
                    break
                await asyncio.sleep(.05)
            assert job["status"] == "completed", job
            image_provider.assert_awaited_once()
            asset, = job["assets"]
            assert asset["kind"] == "image" and asset["meta"]["canvas_generation_job_id"] == job["id"]
            assert svc.storage.asset_path(pid, svc.storage.get_asset(pid, asset["id"])).read_bytes() == PNG
            if not svc.engine_for(svc.storage.get_project(pid)).browser():
                pytest.skip("本机没有可用于 MCP 截图验收的浏览器")
            result = await invoke("game_use", scenario={"name": "读取首屏", "steps": [{"action": "inspect", "label": "首屏",
                "expect": {"area": "start", "source": "text", "operator": "contains", "value": "Ready"}}]})
            assert result["ok"] and result["checks"][0]["passed"], result
            frame = await session.call_tool("game_frame", {"project_id": pid, "evidence_id": result["id"], "frame": 0})
            assert not frame.isError and frame.content[0].mimeType == "image/png"
            assert base64.b64decode(frame.content[0].data).startswith(b"\x89PNG")

    with live_core(monkeypatch) as url:
        asyncio.run(exercise(url))


def test_cli_preserves_every_task_field_for_submission_and_scheduling():
    class Capture:
        def submit(self, pid, task, **metadata):
            self.sent = task  # submit 只输出运行概要，按实际发送的内容断言
            return {}

        def request(self, method, path, body=None):
            if path == '/api/settings':
                return {'creation': {'mode': 'agent'}}
            return body['task']

    def execute(args, core):
        result = execute_cli(args, core)
        return core.sent if args.command == 'submit' else result

    options = ['p', '检查配色', '--mode', 'expert', '--role', 'designer', '--team-id', 'team_x',
               '--skill', 'skill_a', '--skill', 'skill_b', '--quality', 'low', '--goal-mode',
               '--review-plan', '--no-knowledge', '--file', 'palette.json', '--asset', 'ast_x',
               '--max-run-tokens', '100000']
    task = execute(parser().parse_args(['submit', *options]), Capture())
    scheduled = execute(parser().parse_args(['schedule', *options, '--name', '回归',
                        '--at', '2026-10-16T09:00:00+08:00']), Capture())
    assert task == scheduled == RunInput(prompt='检查配色', mode='expert', role='designer', team_id='team_x',
        skill_ids=['skill_a', 'skill_b'], quality='low', goal_mode=True, review_plan=True, knowledge_enabled=False,
        max_run_tokens=100000,
        attachments=[dict(kind='file', ref='palette.json'), dict(kind='asset', ref='ast_x')]).model_dump()
    assert execute(parser().parse_args(['submit', 'p', '自动匹配技能']), Capture())['skill_ids'] is None
    assert execute(parser().parse_args(['submit', 'p', '不加载技能', '--no-skills']), Capture())['skill_ids'] == []
    repair = execute(parser().parse_args(['submit', 'p', '修复编译', '--mode', 'expert', '--role', 'dsl_engineer',
                                          '--tool-profile', 'dsl_repair']), Capture())
    assert repair['tool_profile'] == 'dsl_repair'
    full = execute(parser().parse_args(['submit', 'p', '访问可信主机目录',
        '--permission-mode', 'full', '--confirm-full-access']), Capture())
    assert full['permission_mode'] == 'full' and full['full_access_confirmed'] is True
    with pytest.raises(ValidationError, match='明确确认'):
        execute(parser().parse_args(['submit', 'p', '访问可信主机目录', '--permission-mode', 'full']), Capture())
    assert task['permission_mode'] == scheduled['permission_mode'] == 'auto'
    assert task['full_access_confirmed'] == scheduled['full_access_confirmed'] is False


def test_cli_creates_workspace_through_core_validation(services, monkeypatch, tmp_path_factory):
    svc = services(lambda *_: reply('完成'))
    monkeypatch.setattr(Services, 'create', lambda: svc)
    svc.settings.update({'creation': {'quality': 'medium'}})
    with creator_client(monkeypatch) as http:
        invoke = adapter('cli', ApiCore(http))
        default = invoke(['create', '配色实验'])
        assert (default['engine'], default['dimension'], default['quality']) == ('web', '2d', 'medium')
        assert default['workspace_path'] is None  # 未指定位置时沿用设置，此处为内部数据目录
        parent = tmp_path_factory.mktemp('games')
        custom = invoke(['create', '跑酷', '--engine', 'godot', '--dimension', '3d', '--quality', 'low',
                         '--description', '三维跑酷', '--directory', str(parent)])
        assert (custom['engine'], custom['dimension'], custom['quality'], custom['description']) == (
            'godot', '3d', 'low', '三维跑酷')
        assert Path(custom['workspace_path']).parent == parent
        with pytest.raises(ValueError, match='不支持所选维度'):
            invoke(['create', '原生', '--engine', 'aot', '--dimension', '3d'])
        assert {project['id'] for project in invoke(['workspaces'])} == {default['id'], custom['id']}


def test_cli_watch_streams_live_events_until_the_run_ends(services, monkeypatch, capsys):
    gate = threading.Event()
    svc = services(lambda *_: reply('配色已核对'))
    original = svc.model.chat

    async def chat(*args, **kwargs):
        await asyncio.to_thread(gate.wait, 10)
        return await original(*args, **kwargs)

    svc.model.chat = chat
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with live_core(monkeypatch) as url:
        core = RecordingCore(url)
        pid = core.request('POST', '/api/projects', dict(name='跟踪', engine='web', dimension='2d'))['id']
        rid = core.submit(pid, dict(prompt='检查配色', mode='expert', role='designer'),
                          channel='cli', request_id='watch')['id']
        assert main(['--url', url, 'watch', rid, '--timeout', '0.3']) == 5
        assert '运行仍在继续' in capsys.readouterr().err
        with ThreadPoolExecutor(1) as pool:
            from ruojing.watch import watch
            following = pool.submit(watch, core, rid)
            # 模型在 watch 开始等待推送后才返回，之后的事件只能经 /api/ws 实时到达
            assert core.listening.wait(5) and not following.done()
            gate.set()
            assert following.result(10) == 0
        out = capsys.readouterr().out
        assert '配色已核对' in out and '运行状态：已完成' in out
        assert any(frame['run_id'] == rid and frame['type'] == 'agent.message' for frame in core.frames)
        # 已结束的运行直接按快照输出并退出；--json 每行一个事件
        assert main(['--url', url, 'watch', rid, '--json']) == 0
        lines = capsys.readouterr().out.splitlines()
        events = [json.loads(line) for line in lines]
        assert events and all(event['run_id'] == rid for event in events)
        assert events[-1]['type'] == 'run.status' and events[-1]['data']['status'] == 'completed'


def test_cli_watch_stops_with_distinct_exit_code_for_plan_approval(services, monkeypatch, capsys):
    svc = services(lambda *_: reply('', call('submit_plan', summary='配色方案',
                   tasks=[dict(id='palette', role='designer', title='检查配色', instructions='检查配色')])))
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with live_core(monkeypatch) as url:
        assert main(['--url', url, 'create', '审批跟踪']) == 0
        pid = json.loads(capsys.readouterr().out)['id']
        assert main(['--url', url, 'submit', pid, '检查配色', '--mode', 'auto', '--review-plan', '--request-id', 'plan']) == 0
        rid = json.loads(capsys.readouterr().out)['id']
        assert main(['--url', url, 'watch', rid]) == 4
        captured = capsys.readouterr()
        assert '等待确认' in captured.out and '[designer] 检查配色' in captured.out
        assert f'ruojing approve {rid}' in captured.err
        assert main(['--url', url, 'cancel', rid]) == 0


@pytest.mark.parametrize('channel', ['web', 'cli', 'im', 'mcp'])
def test_all_entries_freeze_same_project_context_and_reject_changed_retries(services, monkeypatch, channel):
    svc = services(lambda *_: reply('已核对'))
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        pid = http.post('/api/projects', json=dict(name='入口一致性', engine='web', dimension='2d')).json()['id']
        other = svc.storage.create_project('另一个项目', 'web', '2d')['id']
        svc.storage.write_game_file(pid, 'palette.json', '{"theme":"blue"}')
        skill = svc.workspaces.save_skill(pid, SkillInput(name='本项目配色', description='验收配色', instructions='仅使用蓝色'))
        foreign = svc.workspaces.save_skill(other, SkillInput(name='外部方法', description='外部', instructions='不得注入'))
        memory = svc.storage.memory.add(pid, '配色使用蓝色')
        task = dict(prompt='检查配色', mode='expert', role='designer', skill_ids=[skill['id']], quality='low',
                    goal_mode=True, review_plan=False, knowledge_enabled=False, attachments=[dict(kind='file', ref='palette.json')])
        core = ApiCore(http)
        invoke = adapter(channel, core) if channel in {'cli', 'mcp'} else None

        def submit(prompt='检查配色', selected=skill['id']):
            body = {**task, 'prompt': prompt, 'skill_ids': [selected]}
            if channel == 'cli':
                return invoke(['submit', pid, prompt, '--mode', 'expert', '--role', 'designer', '--skill', selected,
                    '--quality', 'low', '--goal-mode', '--no-knowledge', '--file', 'palette.json', '--request-id', 'same-request'])
            if channel == 'mcp':
                return invoke('submit_task', project_id=pid, request_id='same-request', **body)
            return core.request('POST', f'/api/projects/{pid}/' + ('messages' if channel == 'im' else 'runs'),
                                {**body, 'request_id': 'same-request'})

        # Reject a foreign skill before it can become a frozen reference.
        with pytest.raises(Exception, match='不存在'):
            submit(selected=foreign['id'])
        run = submit()
        assert submit()['id'] == run['id']
        with pytest.raises(Exception, match='409'):
            submit(prompt='改变需求')
        result = wait_run(http, run['id'], lambda r: r['status'] == 'completed')
        assert result['submission']['channel'] == channel
        assert result['quality'] == 'low' and result['goal_mode']
        assert result['context']['workspace']['project_id'] == pid
        assert result['context']['skills'][0]['id'] == skill['id']
        assert result['context']['project_memories'][0]['id'] == memory['id']
        assert result['attachments'][0]['ref'] == 'palette.json'
        assert foreign['id'] not in json.dumps(result['context'])
        assert len(svc.storage.list_runs(pid)) == 1


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_memory_and_schedule_changes_obey_core_versions(services, monkeypatch, channel):
    svc = services(lambda *_: reply('完成'))
    pid = svc.storage.create_project('版本一致性', 'web', '2d')['id']
    other = svc.storage.create_project('隔离项目', 'web', '2d')['id']
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        core = ApiCore(http)
        invoke = adapter(channel, core)
        memory = (invoke(['memory-add', pid, '蓝色']) if channel == 'cli'
                  else invoke('add_memory', project_id=pid, text='蓝色'))

        def edit(version, restore=False, target=pid):
            if channel == 'cli':
                return invoke(['memory-restore' if restore else 'memory-edit', target, memory['id'],
                    '--version', str(version), *(['--revision', '1'] if restore else ['--text', '红色'])])
            return invoke('update_memory', project_id=target, memory_id=memory['id'], expected_revision=version,
                          **({'restore_revision': 1} if restore else {'text': '红色'}))

        assert edit(1)['revision'] == 2
        with pytest.raises(Exception, match='409'):
            edit(1)
        with pytest.raises(Exception, match='404'):
            edit(2, target=other)
        assert edit(2, restore=True)['text'] == '蓝色'
        assert core.request('GET', f'/api/projects/{other}/memories')['items'] == []
        start = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        job = (invoke(['schedule', pid, '检查配色', '--mode', 'expert', '--role', 'designer', '--name', '回归', '--at', start,
                       '--every', '60', '--count', '2']) if channel == 'cli'
               else invoke('create_schedule', project_id=pid, schedule=dict(name='回归', start_at=start, interval_seconds=60,
                    max_runs=2, task=dict(prompt='检查配色', mode='expert', role='designer'))))

        def toggle(version, enabled):
            if channel == 'cli':
                return invoke(['schedule-resume' if enabled else 'schedule-pause', pid, job['id'], '--version', str(version)])
            return invoke('set_schedule_enabled', project_id=pid, schedule_id=job['id'], expected_version=version, enabled=enabled)

        assert not toggle(1, False)['enabled']
        with pytest.raises(Exception, match='409'):
            toggle(1, True)
        assert toggle(2, True)['enabled']
        if channel == 'cli':
            invoke(['schedule-delete', pid, job['id'], '--version', '3'])
        else:
            invoke('delete_schedule', project_id=pid, schedule_id=job['id'], expected_version=3)
        assert core.request('GET', f'/api/projects/{pid}/schedules') == []


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_plan_feedback_replans_before_explicit_approval(services, monkeypatch, channel):
    def script(messages, _):
        return reply('', call('submit_plan', summary='配色方案', tasks=[dict(id='palette', role='designer', title='配色', instructions='检查配色')]))
    svc = services(script)
    original = svc.model.chat

    async def chat(messages, *args, **kwargs):
        if not role_of(messages).startswith('制作人'):
            await asyncio.Event().wait()
        return await original(messages, *args, **kwargs)

    svc.model.chat = chat
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        pid = http.post('/api/projects', json=dict(name='审批', engine='web', dimension='2d')).json()['id']
        core = ApiCore(http)
        invoke = adapter(channel, core)
        run = core.submit(pid, dict(prompt='检查配色', review_plan=True), channel='web', request_id='plan')
        wait_run(http, run['id'], lambda r: r['status'] == 'awaiting_approval')
        decision = (invoke(['approve', run['id'], '--feedback', '保留蓝色']) if channel == 'cli' else
                    invoke('decide_plan', run_id=run['id'], decision=dict(action='approve', feedback='保留蓝色')))
        assert decision['action'] == 'revise'
        current = wait_run(http, run['id'], lambda r: r['status'] == 'awaiting_approval' and r['proposal']['round'] == 2)
        assert current['tasks'] == []
        if channel == 'cli':
            invoke(['approve', run['id']])
        else:
            invoke('decide_plan', run_id=run['id'], decision=dict(action='approve'))
        wait_run(http, run['id'], lambda r: r['status'] == 'running' and bool(r['tasks']))
        core.request('POST', f"/api/runs/{run['id']}/cancel", {})


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_resume_never_infers_a_decision_for_unconfirmed_writes(services, monkeypatch, tmp_path, channel):
    svc = services(lambda messages, _: reply('完成') if tool_results(messages) else
                   reply('', call('write_file', path='once.txt', content='once')))
    pid = svc.storage.create_project('恢复边界', 'web', '2d')['id']
    append = SessionJournal.append

    def fail(self, kind, data):
        if kind == 'tool.completed':
            raise JournalError('interrupted before recording result')
        append(self, kind, data)

    monkeypatch.setattr(SessionJournal, 'append', fail)

    async def start():
        team = Team(svc)
        run = team.start(pid, '写入一次', 'expert', 'web_engineer')
        await team.active[run['id']]
        assert run['status'] == 'interrupted' and run['pending_calls']
        return run

    run = asyncio.run(start())
    marker = svc.storage.game_dir(pid) / 'once.txt'
    stamp = marker.stat().st_mtime_ns
    monkeypatch.setattr(SessionJournal, 'append', append)
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        core = ApiCore(http)
        invoke = adapter(channel, core)
        unresolved = (invoke(['resume', run['id']]) if channel == 'cli' else invoke('resume_run', run_id=run['id']))
        assert unresolved['status'] == 'interrupted' and unresolved['pending_calls']
        assert marker.stat().st_mtime_ns == stamp
        pending = core.request('GET', '/api/runs/' + run['id'])['pending_calls'][0]
        resolutions = [dict(session_id=pending['session_id'], key=pending['key'], decision='skip')]
        if channel == 'cli':
            path = tmp_path / 'resolutions.json'
            path.write_text(json.dumps(resolutions), 'utf-8-sig')
            invoke(['resume', run['id'], '--resolutions-file', str(path)])
        else:
            invoke('resume_run', run_id=run['id'], resolutions=resolutions)
        wait_run(http, run['id'], lambda r: r['status'] == 'completed')
        assert marker.stat().st_mtime_ns == stamp


def test_cli_submit_and_run_omit_frozen_harness_content_unless_full():
    """CLI 常由上层 AI 调用：默认输出不带全部角色提示词与引擎规范，--full 保留完整快照。"""
    run = dict(id="run_x", project_id="prj_x", status="queued", mode="auto", harness_id="default", harness_sha="abc",
               harness=dict(id="default", sha256="abc", content={"roles": {"web_engineer": "x" * 50_000}}),
               tasks=[dict(id="t1", role="web_engineer", status="pending", title="实现", prompt="p" * 5000)],
               runtime_settings={"max_steps": 24}, context={"skills": []})
    sent = []
    core = SimpleNamespace(submit=lambda *a, **kw: sent.append("submit") or run,
                           request=lambda *a: sent.append(a) or run)
    brief = execute(parser().parse_args(["submit", "prj_x", "做个小游戏", "--mode", "auto"]), core)
    assert brief == dict(id="run_x", project_id="prj_x", status="queued", mode="auto", harness_id="default",
                         harness_sha="abc", tasks=[dict(id="t1", role="web_engineer", status="pending", title="实现")])
    assert execute(parser().parse_args(["submit", "prj_x", "做个小游戏", "--mode", "auto", "--full"]), core) is run
    shown = execute(parser().parse_args(["run", "run_x"]), core)
    assert shown["harness"] == dict(id="default", sha256="abc") and shown["tasks"] == run["tasks"]
    assert "content" in run["harness"]  # 不修改 Core 返回的对象
    assert execute(parser().parse_args(["run", "run_x", "--full"]), core) is run


@pytest.mark.parametrize('mode', ['agent', 'auto', 'team'])
def test_cli_uses_configured_creation_mode_unless_explicit(mode):
    sent, reads = [], []

    def request(method, path, body=None):
        reads.append(path)
        if path == '/api/settings':
            return {'creation': {'mode': mode}}
        return body['task']

    core = SimpleNamespace(submit=lambda pid, task, **kw: sent.append(task) or {}, request=request)
    execute(parser().parse_args(['submit', 'p', '默认制作']), core)
    assert sent[-1]['mode'] == mode and reads == ['/api/settings']
    scheduled = execute(parser().parse_args(['schedule', 'p', '定时制作', '--name', '回归',
                        '--at', '2026-11-16T09:00:00+08:00']), core)
    assert scheduled['mode'] == mode
    reads.clear()
    execute(parser().parse_args(['submit', 'p', '指定制作', '--mode', 'expert', '--role', 'designer']), core)
    assert sent[-1]['mode'] == 'expert' and reads == []


def test_cli_resume_and_runs_are_compact_and_preserve_recovery_details():
    run = dict(id='run_x', project_id='prj_x', status='interrupted',
               harness={'content': '提示词' * 50000}, events=[{'data': '事件' * 50000}],
               context={'skills': ['参考' * 50000]}, usage={'prompt_tokens': 435699, 'completion_tokens': 24900},
               pending_calls=[{'session_id': 'task:task', 'key': '1:0', 'tool': 'write_file',
                               'arguments': json.dumps({'content': '代码' * 50000}), 'message': '待核对' * 5000}],
               token_budget={'limit': 600000, 'used': 460599}, pause_reason='run_token_budget',
               tasks=[dict(id='task', role='web_engineer', title='实现', status='running', prompt='任务' * 5000)])
    core = SimpleNamespace(request=lambda method, path, body=None: [run] if path.endswith('/runs') else run)
    for argv in (['resume', 'run_x'], ['runs', 'prj_x'], ['run', 'run_x', '--brief']):
        result = execute(parser().parse_args(argv), core)
        brief = result[0] if isinstance(result, list) else result
        assert brief['usage'] == run['usage']
        pending = brief['pending_calls'][0]
        assert pending['session_id'] == 'task:task' and pending['key'] == '1:0'
        assert pending['arguments_omitted'] and 'arguments' not in pending and len(pending['message']) <= 1001
        assert brief['pending_details_command'] == 'ruojing run run_x --full'
        assert brief['token_budget'] == run['token_budget']
        assert len(json.dumps(result, ensure_ascii=False).encode('utf-8')) < 4000
        assert not {'harness', 'events', 'context'} & brief.keys()
        assert 'prompt' not in brief['tasks'][0]
    assert execute(parser().parse_args(['resume', 'run_x', '--full']), core) is run
    assert execute(parser().parse_args(['runs', 'prj_x', '--full']), core) == [run]
    assert run['harness']['content'] and run['events']


def test_cli_initial_token_budget_is_frozen_and_idempotent(services, monkeypatch):
    svc = services(lambda *_: pytest.fail('预算不足不得调用模型'))
    svc.settings.update({'agent': {'max_run_tokens': 2000}})
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        core = ApiCore(http)
        pid = core.request('POST', '/api/projects', dict(name='首次预算', engine='web', dimension='2d'))['id']
        argv = ['submit', pid, '检查配色', '--max-run-tokens', '1', '--request-id', 'initial-budget']
        run = execute(parser().parse_args(argv), core)
        assert run['max_run_tokens'] == 1
        paused = wait_run(http, run['id'], lambda r: r['status'] == 'interrupted')
        assert paused['mode'] == 'agent' and paused['pause_reason'] == 'run_token_budget'
        assert paused['token_budget']['limit'] == paused['runtime_settings']['max_run_tokens'] == 1
        assert svc.settings.get('agent.max_run_tokens') == 2000
        assert execute(parser().parse_args(argv), core)['id'] == run['id']
        with pytest.raises(Exception, match='409'):
            execute(parser().parse_args([*argv[:4], '2', *argv[5:]]), core)
