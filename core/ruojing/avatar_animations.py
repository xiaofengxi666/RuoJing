"""Project motion library exports, preserving saved models and Blender sources."""
import hashlib
import struct
import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .character_workflow import CharacterWorkflows, digest, Identifier
from .modeling.blender import BlenderError
from .modeling.vrm import Strict
from .modeling.vrma import avatar_bone_names, export_vrma
from .storage import _atomic_write, safe_join

router = APIRouter(prefix='/api/projects/{pid}/avatar-animations', tags=['avatar-animations'])


class ExportMotions(Strict):
    source_asset_id: Identifier
    clip_names: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(min_length=1, max_length=32)
    working_file: str = Field(default='', max_length=500)
    working_asset_id: Identifier | None = None
    look_at_node: str = Field(default='', max_length=200)


async def export_motions(svc, pid, body: ExportMotions):
    manager = CharacterWorkflows(svc)
    asset, model = manager.asset(pid, body.source_asset_id, 'model')
    if model.suffix.lower() != '.vrm':
        raise HTTPException(400, '请使用 VRM 模型的人形映射导出动作')
    if len(set(body.clip_names)) != len(body.clip_names):
        raise HTTPException(400, '动作名称不能重复')
    if body.working_file and body.working_asset_id:
        raise HTTPException(400, '请选择一个 Blender 来源')
    source = None
    temporary = None
    try:
        if body.working_asset_id:
            source = manager.asset(pid, body.working_asset_id, 'file')[1]
        elif body.working_file:
            source = safe_join(svc.storage.game_dir(pid), body.working_file)
        if source and (source.suffix.lower() != '.blend' or not source.is_file()):
            raise HTTPException(400, 'Blender 来源必须是已保存的 .blend 工程')
        data = model.read_bytes()
        avatar_data = data
        model_hash = hashlib.sha256(data).hexdigest()
        source_hash = digest(source) if source else model_hash
        human = avatar_bone_names(data)
        if source:
            if not svc.blender.executable():
                raise HTTPException(400, '从工程导出动作需要配置本机 Blender')
            folder = svc.storage.project_dir(pid) / 'runtime' / 'vrma-exports'
            folder.mkdir(parents=True, exist_ok=True)
            temporary = folder / (uuid.uuid4().hex+'.glb')
            async with svc.lanes.use('blender'):
                await svc.blender.call('avatar_source', path=str(source), out_glb=str(temporary), motion_names=body.clip_names)
            data = temporary.read_bytes()
        prepared = [(name, *export_vrma(data, human, name, avatar=avatar_data, look_at_node=body.look_at_node)) for name in body.clip_names]
        if digest(model) != model_hash or (source and digest(source) != source_hash):
            raise HTTPException(409, '导出期间源文件已改变，请保存后重试')
    except BlenderError as error:
        raise HTTPException(400, 'Blender 动作导出失败：'+str(error)[-1200:]) from None
    except OSError as error:
        raise HTTPException(400, '无法读写动作文件，请确认工程已保存且文件可访问：'+str(error)[:300]) from None
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
        raise HTTPException(400, '动作导出失败：'+str(error)[:300]) from None
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    assets = []
    for name, data, report in prepared:
        fingerprint = hashlib.sha256(data).hexdigest()
        provenance = dict(source_asset_id=asset['id'], source_sha256=model_hash, working_sha256=source_hash,
            source_mode='blender' if source else 'vrm', working_file=body.working_file, working_asset_id=body.working_asset_id)
        # Repeated requests for the same unchanged source reuse intact independent motion assets.
        with svc.storage._lock:
            existing = next((a for a in svc.storage.list_assets(pid) if a.get('meta', {}).get('vrma_sha256') == fingerprint
                and a.get('meta', {}).get('provenance') == provenance
                and svc.storage.asset_path(pid, a).is_file() and digest(svc.storage.asset_path(pid, a)) == fingerprint), None)
            if existing:
                assets.append(existing); continue
            target = svc.storage.new_asset_path(pid, 'file', '.vrma', 'avatar_motion')
            _atomic_write(target, data)
            saved = svc.storage.add_asset(pid, 'file', target, name=name+'.vrma', source='avatar_animation',
                meta=dict(vrma=report, vrma_sha256=fingerprint, provenance=provenance))
            svc.publish_asset(pid, saved)
            assets.append(saved)
    return dict(assets=assets)


@router.post('/export')
async def export_endpoint(request: Request, pid: str, body: ExportMotions):
    return await export_motions(request.app.state.services, pid, body)
