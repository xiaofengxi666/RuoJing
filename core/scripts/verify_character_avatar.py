"""Opt-in real Blender/VRM round trip on explicitly synthetic humanoid geometry."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process
from ruojing.services import Services
from ruojing.modeling.gltf import read_glb
from ruojing.modeling.vrm import AvatarConfig, AvatarMeta, export_avatar, inspect_avatar, validate_avatar


async def verify(output, blender):
    output.mkdir(parents=True, exist_ok=True)
    blend, glb, vrm = [output / ('synthetic-avatar' + ext) for ext in ('.blend', '.glb', '.vrm')]
    code, log = await run_process([str(blender), '--background', '--factory-startup', '--disable-autoexec',
        '--python-exit-code', '1', '--python', str(Path(__file__).with_name('avatar_blender_fixture.py')), '--', str(blend)], timeout=120)
    (output / 'fixture.log').write_text(log, 'utf-8')
    assert code == 0, log[-4000:]
    before = hashlib.sha256(blend.read_bytes()).hexdigest()
    svc = Services.create(output / 'state')
    svc.settings.update({'engines': {'blender_path': str(blender)}})
    await svc.blender.call('avatar_source', path=str(blend), out_glb=str(glb))
    inspection = inspect_avatar(glb.read_bytes())
    config = AvatarConfig(humanoid=inspection['suggested_humanoid'],
        expressions=[dict(preset=m['target'], node=m['node'], target=m['target']) for m in inspection['morphs'] if m['effective']],
        springs=[dict(name='Test ribbon', joints=['accessoryRoot', 'accessoryTip'], colliders=[0])],
        colliders=[dict(node='head', offset=[0, .15, 0], radius=.12)])
    meta = AvatarMeta(name='Synthetic clothed humanoid — test fixture', authors=['RuoJing isolated test'])
    data, _ = export_avatar(glb.read_bytes(), meta, config)
    vrm.write_bytes(data)
    report = validate_avatar(data)
    assert read_glb(data)[1] == read_glb(glb.read_bytes())[1], 'Original geometry buffer must be preserved'
    actual = await svc.blender.call('character_validate', working_file=str(blend), model=str(vrm), stage='avatar', height_m=1.7)
    assert actual['status'] == 'passed', actual
    assert hashlib.sha256(blend.read_bytes()).hexdigest() == before
    (output / 'config.json').write_text(config.model_dump_json(indent=2), 'utf-8')
    (output / 'report.json').write_text(json.dumps(dict(scope='Synthetic fixture; no AI generation or production quality claim',
        source_preserved=True, binary_preserved=True, paid_provider_calls=0, structural=report, blender=actual), ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(dict(status='passed', output=str(output), expressions=report['expressions'], springs=report['spring_chains'],
        checks=[c['id'] for c in actual['checks']]), ensure_ascii=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--blender', type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(verify(args.output.resolve(), args.blender.resolve()))
