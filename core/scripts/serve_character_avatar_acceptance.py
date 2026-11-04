"""Isolated local browser harness. Uses real Blender files and no model/generation providers."""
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

ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def lifespan(application):
    async with production_lifespan(application):
        application.state.services.settings.update({'engines': {'blender_path': str(args.blender)}})
        yield


@app.post('/api/acceptance/avatar/{pid}')
def seed(request: Request, pid: str):
    storage = request.app.state.services.storage
    blend = storage.game_dir(pid) / 'synthetic-avatar.blend'
    shutil.copyfile(args.fixture / 'synthetic-avatar.blend', blend)
    results = {}
    for index, spec in enumerate(ALL_STAGES):
        outputs = []
        for slot in spec['slots']:
            ext = '.webp' if index == 0 else '.vrm' if index == 6 else '.glb'
            path = storage.new_asset_path(pid, slot['kind'], ext, 'synthetic_avatar_fixture')
            source = ROOT / 'web/public/mascot.webp' if index == 0 else args.fixture / ('synthetic-avatar' + ext)
            shutil.copyfile(source, path)
            asset = storage.add_asset(pid, slot['kind'], path, name='【隔离测试】'+slot['label'], source='synthetic_avatar_fixture')
            outputs.append(dict(slot=slot['id'], asset_id=asset['id']))
        results[spec['id']] = dict(outputs=outputs, working_file=blend.name if index >= 2 else '',
            summary='【隔离测试】真实 Blender 基础体、骨架、形态键与动画；未调用 AI 生成服务。',
            limitations=['用于验证交付流程，不代表角色外观质量。'])
    return dict(results=results, reference_asset_id=results['references']['outputs'][0]['asset_id'])


app.router.routes.insert(0, app.router.routes.pop())

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--blender', type=Path, required=True)
    args = parser.parse_args()
    app.router.lifespan_context = lifespan
    uvicorn.run(app, host='127.0.0.1', port=args.port)
