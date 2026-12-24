"""Isolated production UI fixture; queued tasks never call a model."""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.always_on import AlwaysOn
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows
from ruojing.llm import ChatResult
from ruojing.onboarding import OnboardingState
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
parser.add_argument('--evolution', action='store_true')
parser.add_argument('--coplay', action='store_true')
parser.add_argument('--coplay-copies', type=Path)
parser.add_argument('--studio', action='store_true')
parser.add_argument('--world-engines', action='store_true')
parser.add_argument('--mind-assets', action='store_true')
parser.add_argument('--tuning-review', action='store_true')
parser.add_argument('--discussion', action='store_true')
args = parser.parse_args()


class NeverModel:
    async def chat(self, *args, **kwargs):
        raise AssertionError('UI fixture must never call a model')


class DiscussionModel:
    async def chat(self, messages, tools=None, **kwargs):
        assert not tools and '只读对话' in messages[0]['content']
        assert '未发送的想法' not in str(messages) and '参考图.txt' not in str(messages)
        question = messages[-1]['content']
        if question == '停止测试':
            await asyncio.sleep(3)
            return ChatResult(content='不应显示已停止的回复')
        if question == '异常测试':
            return ChatResult()
        if '宠物养成和模拟经营' in question:
            assert '系统与数值策划' in messages[0]['content']
            assert '【GameMind ·' in question and '只保留白天营业' in question
            return ChatResult(content='**让宠物自己选工作。** 爱交朋友的猫负责迎宾，胆小的猫在后厨烤饼干。'
                              '玩家要在今天的收入和长期的信任之间做选择。\n\n'
                              '1. 开门前观察心情，安排岗位。\n2. 营业中选择接单或休息。\n3. 打烊后用收入添置玩具，解锁下一种工作。')
        if question == '确定只做接单和休息，装饰系统先不做。':
            assert '综合多个视角' in messages[0]['content']
            return ChatResult(content='先做一个营业日。接单增加收入并消耗精力，休息可以恢复精力。结算时同时展示收入和信任变化。')
        if question == '仅限白天营业，不做装饰，暂定每局十分钟。':
            return ChatResult(content='也可考虑做夜市。')
        if question.startswith('经营推演第'):
            return ChatResult(content='收工时对比收入和精力。')
        if question == '更新要求，首局只接待两位客人。':
            assert '雨巷旅馆策划案' in messages[-2]['content']
            return ChatResult(content='将接待人数改成两位，首局仍为三分钟。')
        if '请将以上讨论整理' in question:
            if messages[-3]['content'].startswith('经营推演第 12 天'):
                assert '仅限白天营业，不做装饰' in messages[1]['content'] and '夜市' not in str(messages)
                assert '改为三分钟' in messages[-3]['content']
                return ChatResult(content='白日小铺\n只在白天营业，不做装饰。每局三分钟。')
            if '只做接单和休息' in messages[-3]['content']:
                assert '已确认需求' in question and '待确认' in question
                return ChatResult(content='猫咪值班室\n\n已确认需求\n只在白天营业。猫咪可以接单或休息，暂不制作装饰系统。\n\n'
                                  '开发任务\n1. 做出一个营业日的接单与休息循环。\n2. 打烊时展示收入和信任变化。\n\n'
                                  '验收条件\n选接单能增加收入，选休息能恢复精力，结算后可以再玩一天。\n\n'
                                  '待确认项\n营业时长与每次接单的收入。')
            if '首局只接待两位客人' in messages[-3]['content']:
                assert '三分钟' in messages[-2]['content']
                return ChatResult(content='雨巷旅馆\n\n首局三分钟，接待两位客人后显示经营结果。')
            assert '雨巷旅馆策划案' in messages[-2]['content']
            return ChatResult(content='雨巷旅馆\n\n首局三分钟，接待三位客人后显示经营结果。')
        if '请根据以上讨论生成' in question:
            assert '三分钟' in messages[-2]['content']
            return ChatResult(content='# 雨巷旅馆策划案\n\n**核心玩法**：听雨声，分配房间。\n\n1. 接待三位客人。\n2. 三分钟后结算住客满意度。')
        if '三分钟' in question:
            assert '雨巷旅馆' in messages[-2]['content']
            return ChatResult(content='把首局压缩到三分钟，只接待三位客人。最后让每位客人留下一条评价。')
        return ChatResult(content='可以叫它 **雨巷旅馆**。每场雨只开放两间房：窗边能听雨，阁楼更安静。让玩家根据客人的描述分配房间。')


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=DiscussionModel() if args.discussion else NeverModel())
    if args.discussion or args.tuning_review:
        svc.settings.update({'llm': {'base_url': 'http://127.0.0.1:1/v1', 'model': 'discussion-fixture'}})
    application.state.onboarding = OnboardingState(svc.settings)
    team = Team(svc)
    async def hold(_):
        await asyncio.Event().wait()
    if args.tuning_review:
        from ruojing.game_tuning import read_tuning

        async def fixed_plan(run, project, **kwargs):
            run["production"].update(polish=False, max_fix_rounds=1)
            return dict(summary="调整跳跃初速度，核对首跳胜负判定并重放原始体验锁。",
                        tasks=[dict(id="tune", role="web_engineer", title="调整初速度",
                                    instructions="按计划调参", owned_files=["tuning.json"])],
                        acceptance=dict(scope="increment", goal="保留首跳体验", criteria=[
                            dict(id="syntax", description="检查工程语法", method="engine_validate",
                                 procedure="执行 Web 静态检查")]))

        async def fixed_worker(run, task):
            # Leave the original value in the first round to exercise a real integration failure.
            # Only the repair writes. No QA or experience verdicts are fabricated by this fixture.
            if task.get("budget_phase") == "repair":
                pid = run["project_id"]
                document, _, _ = read_tuning(svc.storage, pid)
                change = run["tuning_review"]
                updated = document.with_values({change["parameter"]: change["value"]})
                svc.storage.write_game_file(pid, "tuning.json", updated.model_dump_json())
            task.update(status="completed", result="测试夹具，等待真实回归报告。")
            team._task_changed(run, task)

        team._plan = fixed_plan
        team._work = fixed_worker
    else:
        team._execute = hold
    application.state.services, application.state.team = svc, team
    application.state.gateway = team.gateway
    application.state.always_on = AlwaysOn(svc, team.gateway)
    application.state.canvas_generations = CanvasGenerationJobs(svc)
    application.state.canvas_workflows = CanvasWorkflows(svc, application.state.canvas_generations)
    project = svc.storage.create_project('真人试玩验证示例', 'web', '2d', creation_stage='prototype')
    pid = project['id']
    fixture = Path(__file__).resolve().parents[1] / 'benchmarks/fixtures/grid'
    for path in fixture.rglob('*'):
        if path.is_file():
            svc.storage.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
    svc.storage.history.capture(pid, kind='example', label='浏览器界面验证夹具')
    svc.refresh_preview(pid)
    manifest = dict(project_id=pid)
    if args.world_engines:
        from ruojing.web_artifact import record_web_build
        dsl = svc.storage.create_project('拾币定位', 'dsl', '2d', creation_stage='prototype')
        did = dsl['id']
        svc.ensure_scaffold(did)
        svc.storage.write_game_file(did, 'main.rj', """game Coins 2d
state score: int = 0
entity Player {
  collider box { width 0.9 height 0.9 }
  on update { move(input.axis2("move") * 4) }
  on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin { collider sphere { radius 0.35 trigger } }
spawn Player at (0, 0)
spawn Coin at (1.5, 0)
when score >= 1 { end(win, "done") }
""")
        build = await svc.engine_for(dsl).export(svc.storage.game_dir(did), target="web")
        assert build.ok, build.log
        record_web_build(svc.storage, did, svc.storage.source_revision(did), build.details['web_files'])
        svc.refresh_preview(did)
        manifest['dsl_id'] = did
        if svc.engines["godot"].executable():
            gid = svc.storage.create_project('原生得分', 'godot', '2d', creation_stage='prototype')['id']
            svc.ensure_scaffold(gid)
            svc.storage.write_game_file(gid, 'scripts/main.gd', """extends Node2D
var score := 0
func _unhandled_key_input(event: InputEvent) -> void:
    if event is InputEventKey and event.pressed and event.keycode == KEY_ENTER:
        score += 1
""")
            route = [dict(expect=dict(property="score", equals=0)),
                     dict(key="Enter", hold_frames=2, wait_frames=1, expect=dict(property="score", equals=1))]
            idle = dict(name="不按回车", steps=[route[0], dict(wait_frames=3, expect=route[0]["expect"])])
            svc.storage.write_game_file(gid, 'ruojing-playtest.json', json.dumps(dict(steps=route, alternatives=[idle])))
            manifest['godot_id'] = gid
    if args.mind_assets:
        from ruojing import asset_delivery
        from scripts.mind_assets_fixture import install_flight
        flight = svc.storage.create_project('风筝升空', 'web', '3d', creation_stage='prototype')['id']
        install_flight(svc, flight)
        if svc.blender.executable():
            spec = dict(target="kite.glb", max_triangles=1, max_materials=1, animations=["Rise"])
            svc.storage.write_game_file(flight, asset_delivery.MANIFEST, json.dumps(dict(schema=1, models=[spec])))
            await asset_delivery.inspect_models(svc, flight)
            manifest['measured'] = True
        svc.refresh_preview(flight)
        manifest['flight_id'] = flight
    if args.studio:
        studio = svc.storage.create_project('弧光', 'web', '2d', '按住再松开，跳到下一座岛。', creation_stage='prototype')['id']
        for path in (Path(__file__).resolve().parents[1] / 'tests/fixtures/studio').iterdir():
            svc.storage.write_game_bytes(studio, path.name, path.read_bytes())
        from ruojing.playtesting import PlayScenario, PlayStep, Expectation
        initial = svc.storage.history.capture(studio, kind='example', label='弧光原型')
        svc.storage.baselines.install_template(studio, initial, [
            PlayScenario(name='初次跳跃', seed=0, steps=[
                PlayStep(action='key', key='Space', duration_ms=300, label='按住空格蓄力',
                         expect=Expectation(area='ending', path='phase', value='lost'))])])
        svc.refresh_preview(studio)
        manifest['studio_id'] = studio
        # The film exercises real flight, a previous miss and a fitted landing.
        from ruojing.mechanics_api import _motion_files
        orbit = svc.storage.create_project('星环邮差', 'web', '2d',
            '在黄昏的两座空岛之间，为灯塔送去一颗星。希望初次起跳也能穿过星环，落上对岸的平台。', creation_stage='prototype')['id']
        _, assets, _ = _motion_files({})
        for name, contents in assets.items():
            svc.storage.write_game_bytes(orbit, name, contents)
        svc.storage.history.capture(orbit, kind='template', label='第一次试飞')
        _, tuned, _ = _motion_files({'jump_speed': 600})
        svc.storage.write_game_bytes(orbit, 'tuning.json', tuned['tuning.json'])
        latest = svc.storage.history.capture(orbit, kind='game_tuning', label='保留拟合后的跳跃弧线')
        svc.storage.baselines.install_template(orbit, latest, [
            PlayScenario(name='从空岛起跳', seed=123, width=960, height=640, steps=[
                PlayStep(action='key', key='Space', duration_ms=180, label='起跳'),
                PlayStep(action='wait', duration_ms=1500, label='等待落地',
                         expect=Expectation(area='ending', path='phase', value='won'))])])
        svc.refresh_preview(orbit)
        manifest['orbit_id'] = orbit
    if args.evolution:
        tuning_id = svc.storage.create_project('星灯接力', 'web', '2d', creation_stage='prototype')['id']
        for path in (Path(__file__).resolve().parents[1] / 'tests/fixtures/evolution').iterdir():
            svc.storage.write_game_bytes(tuning_id, path.name, path.read_bytes())
        svc.refresh_preview(tuning_id)
        manifest['tuning_id'] = tuning_id
    if args.coplay:
        fixtures = Path(__file__).resolve().parents[1] / 'tests/fixtures'
        kid = svc.storage.create_project('星灯试验场', 'web', '2d', creation_stage='prototype')['id']
        svc.ensure_scaffold(kid)
        svc.storage.write_game_bytes(kid, 'index.html', (fixtures / 'coplay/index.html').read_bytes())
        svc.storage.write_game_bytes(kid, 'tuning.json', (fixtures / 'evolution/tuning.json').read_bytes())
        svc.storage.history.capture(kid, kind='example', label='共创接入检查')
        svc.refresh_preview(kid)
        manifest['coplay_id'] = kid
    if args.coplay_copies:
        from ruojing.playtest_assets import source_revision
        folder = args.coplay_copies
        revisions = json.loads((folder / 'revisions.json').read_bytes())
        copies = {}
        for name in ('snow1', 'cloud2', 'pond1', 'tram1'):
            game = folder / name
            assert source_revision(game) == revisions[name]['copy']
            copy_id = svc.storage.create_project(name, 'web', '2d', creation_stage='prototype')['id']
            for path in game.rglob('*'):
                if path.is_file():
                    svc.storage.write_game_bytes(copy_id, path.relative_to(game).as_posix(), path.read_bytes())
            assert source_revision(svc.storage.game_dir(copy_id)) == revisions[name]['copy']
            svc.refresh_preview(copy_id)
            copies[name] = copy_id
        manifest['copies'] = copies
    (args.output / 'manifest.json').write_text(json.dumps(manifest), 'utf-8')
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
