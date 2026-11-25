"""Disposable workspace acceptance core. Uses production lifespan and a controlled model."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from datetime import datetime, timezone

from ruojing.always_on import AlwaysOn, ScheduleInput
from ruojing.app import app
from ruojing.submissions import RunInput
from ruojing.library import SkillInput
from ruojing.llm import ChatResult, ToolCall
from ruojing.services import Services
from ruojing import benchmark


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        system = messages[0]['content']
        results = [m for m in messages if m['role'] == 'tool']
        calls = []
        if '沉淀「专属技能」' in system:
            draft = dict(skill=dict(name='配色回归验收', description='修改界面后复核项目配色', activation='on_demand',
                                    instructions='1. 读取 palette.json\n2. 确认 theme 仍为 blue', roles=['designer']),
                         reason='本轮验证了读取配色文件的检查方法')
            return ChatResult(content=json.dumps(draft, ensure_ascii=False), usage=dict(prompt_tokens=30, completion_tokens=12))
        if '# 你的角色：制作人' in system:
            name = 'submit_plan'
            arguments = dict(summary='检查本项目配色文件', tasks=[dict(id='inspect', role='designer',
                title='检查配色', instructions='读取 palette.json，确认配色为蓝色。')],
                acceptance=dict(goal='确认配色为蓝色', scope='asset', criteria=[dict(id='palette',
                    description='theme 为 blue', method='source_review', procedure='读取 palette.json')]))
            calls = [ToolCall(id='plan', name=name, arguments=json.dumps(arguments, ensure_ascii=False))]
        elif '# 你的角色：QA' in system and results:
            calls = [ToolCall(id='qa', name='report_qa', arguments=json.dumps(dict(passed=True,
                summary='当前配色为蓝色', criterion_reviews=[dict(criterion_id='palette', status='passed',
                detail='theme 为 blue', files=['palette.json'])]), ensure_ascii=False))]
        elif not results:
            calls = [ToolCall(id='read', name='read_file', arguments=json.dumps(dict(path='palette.json')))]
        return ChatResult(content='' if calls else '已读取本项目的配色文件。', tool_calls=calls,
                          usage=dict(prompt_tokens=20, completion_tokens=10, prompt_cache_hit_tokens=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    services = Services.create(args.output, model=Model())
    services.settings.update({"llm": {"base_url": "http://127.0.0.1:1/v1", "model": "workspace-fixture"}})
    trials = 0
    async def interrupted_trial(case, *args, **kwargs):
        nonlocal trials
        trials += 1
        if trials == 2:
            raise asyncio.CancelledError()
        return dict(case=case["id"], mode="controlled", before_revision="fixture", success=False,
                    model_requests=0, model_responses=0, usage_complete=True,
                    usage=dict(prompt_tokens=0, completion_tokens=0), after={"checks": {"fixture": False}})
    benchmark.run_case = interrupted_trial
    projects = [services.storage.create_project(name, 'web', '2d') for name in ('星海探索', '森林工坊')]
    for project in projects:
        services.ensure_scaffold(project['id'])
        services.storage.write_game_file(project['id'], 'palette.json', '{"theme":"blue"}')
    # 两条近似重复的自动记忆供 Dream 整理；先写入，使手动记忆排在界面首位。
    for index, text in enumerate(('关卡结束时显示得分面板', '关卡结束时显示得分面板。')):
        services.storage.memory.collect(dict(id=f'run_fixture{index}', project_id=projects[0]['id'], status='completed',
                                             steering=[], tasks=[], notes=[dict(kind='decision', text=text, task_id='t1')]))
    services.storage.memory.add(projects[0]['id'], '本项目使用蓝色配色，并保留键盘操作。')
    # 立即到期的一次性常驻任务，由生产调度器执行并落地成果汇报。
    AlwaysOn(services, None).create(projects[0]['id'], ScheduleInput(name='启动验收', start_at=datetime.now(timezone.utc),
        task=RunInput(prompt='读取配色文件并汇报', mode='expert', role='designer')))
    services.workspaces.save_skill(projects[1]['id'], SkillInput(name='森林专属规范', description='仅森林工坊可用', instructions='使用木质色调。'))
    (args.output / 'manifest.json').write_text(json.dumps(dict(project_id=projects[0]['id'], other_project_id=projects[1]['id'])), 'utf-8')
    Services.create = classmethod(lambda cls: services)
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)


if __name__ == '__main__':
    main()
