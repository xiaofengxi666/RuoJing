"""Local-only real-file VRMA acceptance server with isolated test assets."""
import argparse
import shutil
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvicorn
from fastapi import Request
from ruojing.app import app, lifespan as production_lifespan
from ruojing.character_stages import ALL_STAGES
from ruojing.modeling.vrma import inspect_vrma

ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def lifespan(application):
    async with production_lifespan(application):
        application.state.services.settings.update({'engines': {'blender_path': str(args.blender), 'node_path': str(args.node)}})
        yield


@app.post('/api/acceptance/vrma/{pid}')
def seed(request: Request, pid: str):
    storage = request.app.state.services.storage
    working = storage.game_dir(pid)/'synthetic-motion-source.blend'
    shutil.copyfile(args.fixture/'source.blend', working)
    def asset(source, kind, label):
        target = storage.new_asset_path(pid, kind, source.suffix, 'synthetic_motion_fixture')
        shutil.copyfile(source, target)
        return storage.add_asset(pid, kind, target, name='【隔离测试】'+label, source='synthetic_motion_fixture',
            meta={'vrma': inspect_vrma(target.read_bytes())} if target.suffix == '.vrma' else {})
    models = {key: asset(args.fixture/(name+'.vrm'), 'model', label) for key,name,label in
              [('source','source','标准身高'), ('tall','tall','1.35 倍身高与不同骨骼名')]}
    models['expressions'] = asset(args.fixture/'expression-step.vrma','file','STEP 表情动作')
    results = {}
    for i, spec in enumerate(ALL_STAGES):
        outputs = []
        for slot in spec['slots']:
            if i == 6:
                saved = models['source']
            else:
                path = ROOT/'web/public/mascot.webp' if i == 0 else args.fixture/'source.glb'
                saved = asset(path, slot['kind'], slot['label'])
            outputs.append(dict(slot=slot['id'], asset_id=saved['id']))
        results[spec['id']] = dict(outputs=outputs, working_file=working.name if i >= 2 else '',
            summary='明确标注的 VRMA 功能测试样本，不代表 AI 生成质量。', limitations=['合成测试几何与动作。'])
    return dict(models=models, results=results, reference_asset_id=results['references']['outputs'][0]['asset_id'])


app.router.routes.insert(0, app.router.routes.pop())


@app.post('/api/acceptance/motion-bakes/{pid}')
def motion_bake_fixtures(request: Request, pid: str):
    storage = request.app.state.services.storage
    def asset(source, kind):
        target = storage.new_asset_path(pid, kind, source.suffix, 'synthetic_baked_fixture')
        shutil.copyfile(source, target)
        return storage.add_asset(pid, kind, target, name='【隔离动作测试】' + source.name, source='synthetic_motion_bake_fixture')
    results = []
    for name, original, motion in [('expression', args.fixture/'source.vrm', args.fixture/'expression-step.vrma'),
                                  ('corrected-tall', args.fixture/'tall.vrm', args.bake_fixtures/'grounded-slide.vrma'),
                                  ('gaze', args.bake_fixtures/'gaze-source.vrm', args.bake_fixtures/'gaze.vrma')]:
        folder = args.bake_fixtures/name
        results.append(dict(name=name, **{key: asset(path, kind)['url'] for key, path, kind in [
            ('source', original, 'model'), ('motion', motion, 'file'), ('baked', folder/'baked.vrm', 'model'),
            ('vrma', folder/'blender.vrma', 'file'), ('samples', folder/'samples.json', 'file')]}))
    return dict(cases=results)


app.router.routes.insert(0, app.router.routes.pop())

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--fixture', required=True, type=Path)
    parser.add_argument('--blender', required=True, type=Path)
    parser.add_argument('--node', default=Path('D:/dev/Nodejs/node.exe'), type=Path)
    parser.add_argument('--bake-fixtures', type=Path)
    args = parser.parse_args()
    app.router.lifespan_context = lifespan
    uvicorn.run(app, host='127.0.0.1', port=args.port)
