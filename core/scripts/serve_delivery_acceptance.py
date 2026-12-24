"""Isolated production app with deterministic models and REAL Chromium playtesting.

Verification and the scripted restart repair use the actual scheduler/tools/gates.
Vision responses are controlled and do not measure model quality or aesthetics.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.always_on import AlwaysOn
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows
from ruojing.llm import ChatResult, LLMError, ToolCall
from ruojing.onboarding import OnboardingState
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
args = parser.parse_args()
instance = dict(id=uuid.uuid4().hex, process_id=os.getpid())
REPAIR_PROMPT = '修复重开后计数未清零，并在桌面和手机上实际试玩。'


@app.get('/api/delivery-fixture/instance')
async def fixture_instance():
    return instance


# The production app already mounted its static UI fallback. This authenticated
# fixture-only route must precede that fallback to identify the live process.
app.router.routes.insert(0, app.router.routes.pop())


def response(tool_name=None, **arguments):
    calls = [ToolCall(id='fixture_' + tool_name, name=tool_name, arguments=json.dumps(arguments, ensure_ascii=False))] if tool_name else []
    return ChatResult(content='', tool_calls=calls, usage={'prompt_tokens': 10, 'completion_tokens': 5})


def scenario(device, criterion_id=None):
    pointer = 'touch' if device == 'mobile' else 'click'
    def step(action, label, area, path, value, **extra):
        return dict(action=action, label=label, duration_ms=100,
            expect=dict(area=area, path=path, value=value, criterion_id=criterion_id), **extra)
    steps = [dict(action='inspect', label='读取可见界面', duration_ms=0,
                  expect=dict(area='layout', source='text', operator='contains', value='星格寻路')),
             step(pointer, '开始', 'start', 'phase', 'playing', selector='[data-action=start]', capture=True)]
    for index, direction in enumerate(['right', 'right', 'down', 'down']):
        extra = dict(selector=f'[data-action={direction}]') if device == 'mobile' else dict(key='Arrow' + direction.title())
        steps.append(step(pointer if device == 'mobile' else 'key', direction,
            'ending' if index == 3 else 'controls' if index == 0 else 'progress',
            'phase' if index == 3 else 'moves', 'won' if index == 3 else index + 1, capture=index == 3, **extra))
    steps += [dict(action='inspect', label='读取胜利反馈', duration_ms=0,
                   expect=dict(area='feedback', source='text', operator='contains', value='你赢了')),
              step(pointer, '重开', 'restart', 'moves', 0, selector='[data-action=restart]', capture=True),
              step(pointer if device == 'mobile' else 'key', '重开后继续移动', 'controls', 'moves', 1,
                   **(dict(selector='[data-action=right]') if device == 'mobile' else dict(key='ArrowRight')))]
    return dict(name='固定寻路旅程', device=device, steps=steps)


class ControlledModel:
    async def chat(self, messages, tools=None, **kwargs):
        if isinstance(messages[0]['content'], list):
            return ChatResult(content=json.dumps(dict(observations='受控视觉适配器：已接收真实截图。', issues=[],
                limitations='不评估真实模型判断、审美或长期趣味性。', assessments=[])), tool_calls=[],
                usage={'prompt_tokens': 10, 'completion_tokens': 5})
        system = messages[0]['content']
        done = [m['content'] for m in messages if m['role'] == 'tool']
        if '# 你的角色：制作人 /' in system:
            return response('submit_plan', summary=REPAIR_PROMPT, tasks=[dict(id='repair', role='web_engineer',
                title='修复重开计数', instructions=REPAIR_PROMPT, required_artifacts=['src/main.js'])],
                acceptance=dict(scope='increment', goal=REPAIR_PROMPT, criteria=[dict(id='journey', method='playtest',
                    description='重开后计数归零', procedure='移动到终点，重开应显示零步，再走一步应显示一步。')]))
        if '# 你的角色：HTML5 小游戏程序' in system:
            if not done:
                return response('read_file', path='src/main.js')
            if len(done) == 1:
                return response('edit_file', path='src/main.js', edits=[
                    dict(old='x = 0; y = 0; render();', new='x = 0; y = 0; moves = 0; render();')])
            if len(done) == 2:
                return response('engine_validate')
            return ChatResult(content='已修复重开计数', usage={'prompt_tokens': 10, 'completion_tokens': 5})
        if '# 你的角色：游戏体验 /' in system:
            if len(done) < 2:
                fault = args.output / 'disconnect-after-desktop'
                if len(done) == 1 and fault.is_file():
                    fault.unlink()
                    raise LLMError('Fixture gateway disconnected', transport_error='ReadTimeout')
                # UI smoke may use the default build-only presentation contract;
                # the API journey also exercises a tagged behavioral criterion.
                criterion = next((key for key in ('journey', 'gameplay') if f'"id": "{key}"' in system), None)
                return response('play_game', **scenario('desktop' if not done else 'mobile', criterion))
            records = [json.loads(value) for value in done[:2]]
            if not all(record['ok'] for record in records):
                return response('report_experience', passed=False, summary='真实浏览器发现寻路或重开失败',
                    evidence_ids=[record['id'] for record in records], issues=[dict(severity='major', owner='web_engineer',
                        detail='按开始、右、右、下、下到达终点；重开应将 moves 置零并能继续操作，请查看实际断言。')])
            if len(done) < 4:
                return response('review_playtest', evidence_id=records[len(done) - 2]['id'], focus='检查真实截图的布局与反馈')
            return response('report_experience', passed=True, summary='真实浏览器的固定寻路旅程通过',
                evidence_ids=[record['id'] for record in records], unverified=['视觉结论来自受控适配器；长期体验尚未验证'])
        if '# 你的角色：QA /' in system:
            if not done:
                return response('engine_validate')
            if len(done) == 1:
                return response('engine_run')
            return response('report_qa', passed=True, summary='当前版本的实际引擎与浏览器证据已核对')
        raise AssertionError('Unexpected fixture model role')


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=ControlledModel())
    application.state.onboarding = OnboardingState(svc.settings)
    team = Team(svc)
    execute = team._execute
    async def execute_fixture_run(run):
        if run.get('purpose') == 'verification' or run.get('prompt') == REPAIR_PROMPT:
            await execute(run)
        else:
            await asyncio.Event().wait()
    team._execute = execute_fixture_run
    application.state.services, application.state.team = svc, team
    application.state.gateway = team.gateway
    application.state.always_on = AlwaysOn(svc, team.gateway)
    application.state.canvas_generations = CanvasGenerationJobs(svc)
    application.state.canvas_workflows = CanvasWorkflows(svc, application.state.canvas_generations)
    manifest = args.output / 'manifest.json'
    if manifest.is_file():
        pid = json.loads(manifest.read_text('utf-8'))['project_id']
        svc.storage.get_project(pid)
    else:
        project = svc.storage.create_project('Web 原型交付验证示例', 'web', '2d', creation_stage='prototype')
        pid = project['id']
        fixture = Path(__file__).resolve().parents[1] / 'benchmarks/fixtures/grid'
        for path in fixture.rglob('*'):
            if path.is_file():
                svc.storage.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
        svc.storage.history.capture(pid, kind='example', label='真实浏览器交付夹具')
        manifest.write_text(json.dumps(dict(project_id=pid)), 'utf-8')
    svc.refresh_preview(pid)
    # Only an isolated fixture exposes its pairing code on disk for the browser
    # driver. No production authentication or endpoint is bypassed.
    (args.output / 'pair-code.txt').write_text(application.state.access.pair_code, 'utf-8')
    await team.restore()
    try:
        yield
    finally:
        await application.state.canvas_workflows.close()
        await application.state.canvas_generations.close()
        await application.state.always_on.close()
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
