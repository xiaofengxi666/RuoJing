"""Durable local motion baking jobs; saved files and human approvals remain independent."""
import asyncio
import copy
import hashlib
import json
import shutil
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .character_workflow import CharacterWorkflows, Identifier, StageResult, active_version, digest
from .character_delivery import bind_report, operations
from .engines.base import run_process
from .modeling.vrm import Strict
from .modeling.vrma import avatar_bone_names, inspect_vrma
from .storage import _write_json, new_id, now, safe_join

router = APIRouter(prefix='/api/projects/{pid}/avatar-animations/bakes', tags=['avatar-animations'])
LIVE = {'queued', 'sampling', 'saving', 'checking'}
SAMPLER = Path(__file__).with_name('modeling') / 'vendor' / 'avatar-baker.mjs'


class MotionAdjustment(Strict):
    inPlace: bool = False
    heading: float = Field(default=0, ge=-180, le=180)
    hipsOffset: float = Field(default=0, ge=-.5, le=.5)
    plantFeet: bool = False


class BakeWorkflow(Strict):
    node_id: Identifier
    version_id: Identifier
    expected_revision: int = Field(ge=1)
    attempt_id: Identifier | None = None


class BakeMotion(Strict):
    request_id: Identifier
    source_asset_id: Identifier
    motion_asset_id: Identifier
    clip_index: int = Field(default=0, ge=0, le=127, strict=True)
    action_name: str = Field(min_length=1, max_length=100, pattern=r'^[^\x00-\x1f\x7f/\\]+$')
    fps: Literal[24, 30, 60] = 30
    adjustment: MotionAdjustment = Field(default_factory=MotionAdjustment)
    bake_physics: bool = True
    export_fbx: bool = False
    source_mode: Literal['working', 'vrm'] = 'vrm'
    working_file: str = Field(default='', max_length=500)
    working_asset_id: Identifier | None = None
    workflow: BakeWorkflow | None = None


def tasks(svc):
    return svc.__dict__.setdefault('_avatar_motion_bakes', {})


def job_path(svc, pid, request_id):
    svc.storage.get_project(pid)
    return safe_join(svc.storage.project_dir(pid) / 'runtime' / 'avatar-motion-bakes', request_id + '.json')


def save_job(svc, pid, job):
    job['updated_at'] = now()
    path = job_path(svc, pid, job['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, job)


def fingerprint(body):
    value = body.model_dump()
    if value['workflow']:
        value['workflow'].pop('expected_revision', None)
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_job(svc, pid, request_id):
    path = job_path(svc, pid, request_id)
    if not path.is_file():
        raise HTTPException(404, '动作保存任务不存在')
    job = json.loads(path.read_text('utf-8'))
    if job['status'] in LIVE:
        task = tasks(svc).get((pid, request_id))
        if not task or task.done():
            job.update(status='blocked', progress='动作保存已中断', error='本机任务已中断，原工程和旧版本保留。请重新发起保存。')
            save_job(svc, pid, job)
    return job


def workflow_source(manager, pid, body, model):
    context = body.workflow
    state = manager.read(pid, context.node_id)
    if not state:
        raise HTTPException(404, '角色工作流不存在')
    manager.sync(state)
    if state['revision'] != context.expected_revision:
        raise HTTPException(409, '工作流已更新，请刷新后保存动作')
    version = next((v for v in state['versions'] if v['id'] == context.version_id), None)
    if not version or version.get('delivery') != 'vrm':
        raise HTTPException(400, '请在 VRM 角色版本中保存动作')
    phase = next(s for s in version['stages'] if s['id'] == 'avatar')
    if any(not s.get('approval') for s in version['stages'][:-1]):
        raise HTTPException(409, '请先完成前六阶段的验收')
    if len(state['versions']) >= 20:
        raise HTTPException(409, '已保留 20 个版本，请在新的 3D 节点继续')
    for stage in active_version(state)['stages']:
        manager.ensure_no_pending(stage)
    manager.verify_inputs(pid, version)
    approval = phase.get('approval')
    if approval and any(o['asset_id'] == body.source_asset_id for o in approval['outputs']):
        output = next(o for o in approval['outputs'] if o['asset_id'] == body.source_asset_id)
        working = manager.asset(pid, approval['working_asset_id'], 'file')[1]
        expected = approval['working_sha256']
    else:
        attempt = next((a for a in phase['attempts'] if a['id'] == context.attempt_id and a['status'] == 'review'), None)
        result = (attempt or {}).get('result', {})
        output = next((o for o in result.get('outputs', []) if o['asset_id'] == body.source_asset_id), None)
        if not output or not result.get('working_file'):
            raise HTTPException(409, '预览模型不是所选版本的 VRM 产物，请重新选择')
        working = safe_join(manager.storage.game_dir(pid), result['working_file']['path'])
        expected = result['working_file']['sha256']
    if digest(model) != output['sha256'] or not working.is_file() or digest(working) != expected:
        raise HTTPException(409, '模型或对应工程已改变，请重新登记后保存动作')
    branch = copy.deepcopy(version)
    branch.update(id=new_id('cv'), name=f"版本 {len(state['versions']) + 1}", parent_id=version['id'],
                  created_at=now(), feedback='保存 VRMA 动作：' + body.action_name, forked_from='avatar')
    for key in ('final_asset_id', 'completed_at', 'delivery_package', 'render_sheets'):
        branch.pop(key, None)
    branch['stages'][-1] = dict(id='avatar', approval=None, attempts=[])
    if approval:
        branch['stages'][-1]['seed'] = copy.deepcopy(approval)
    return working, state, branch


async def start_bake(svc, pid, body: BakeMotion):
    manager = CharacterWorkflows(svc)
    with svc.storage._lock:
        path = job_path(svc, pid, body.request_id)
        if path.is_file():
            previous = read_job(svc, pid, body.request_id)
            if previous['fingerprint'] != fingerprint(body):
                raise HTTPException(409, '请求编号已用于其他动作设置')
            return previous
        asset, model = manager.asset(pid, body.source_asset_id, 'model')
        motion_asset, motion = manager.asset(pid, body.motion_asset_id, 'file')
        if model.suffix.lower() != '.vrm' or motion.suffix.lower() != '.vrma':
            raise HTTPException(400, '请选择 VRM 角色与 VRMA 动作')
        try:
            avatar_bone_names(model.read_bytes())
            report = inspect_vrma(motion.read_bytes())
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise HTTPException(400, str(error)) from None
        if body.clip_index >= len(report['clips']) or report['clips'][body.clip_index]['duration'] > 120:
            raise HTTPException(400, '请选择存在的动作；当前单次烘焙最长 120 秒')
        if not svc.blender.executable() or not svc.engines['web'].node():
            raise HTTPException(400, '动作保存需要本机 Blender 4.4+ 与 Node.js，请检查引擎设置')
        if not SAMPLER.is_file():
            raise HTTPException(400, '本机缺少动作采样组件，请重新构建网页资源或更新安装包')
        if body.working_file and body.working_asset_id:
            raise HTTPException(400, '请选择一个 Blender 来源')
        if body.workflow and (body.working_file or body.working_asset_id):
            raise HTTPException(400, '角色工作流的工程来源由所选版本确定')
        working = state = branch = None
        if body.workflow:
            working, state, branch = workflow_source(manager, pid, body, model)
        elif body.working_asset_id:
            working = manager.asset(pid, body.working_asset_id, 'file')[1]
        elif body.working_file:
            working = safe_join(svc.storage.game_dir(pid), body.working_file)
        if body.source_mode == 'working' and (not working or not working.is_file() or working.suffix.lower() != '.blend'):
            raise HTTPException(400, '请选用对应的 Blender 工程，或从 VRM 建立独立工程')
        relative = f'character-studio/motion-bakes/{body.request_id}'
        folder = safe_join(svc.storage.game_dir(pid), relative)
        if folder.exists():
            raise HTTPException(409, '该保存目录已存在，请使用新的请求编号')
        folder.mkdir(parents=True)
        sources = dict(model=dict(path=str(model), sha256=digest(model)), motion=dict(path=str(motion), sha256=digest(motion)))
        if working:
            sources['working'] = dict(path=str(working), sha256=digest(working))
        # Files are snapshots. Check their bytes again before publishing; never open the originals for editing.
        shutil.copyfile(model, folder / 'source.vrm')
        shutil.copyfile(motion, folder / 'source.vrma')
        if body.source_mode == 'working':
            shutil.copyfile(working, folder / 'source.blend')
        job = dict(id=body.request_id, fingerprint=fingerprint(body), created_at=now(), status='queued', progress='等待本机动作采样',
                   source_asset_id=asset['id'], motion_asset_id=motion_asset['id'], action_name=body.action_name,
                   request=body.model_dump(), sources=sources, directory=relative, assets=[], error='')
        attempt = None
        if branch:
            attempt = dict(id=new_id('ca'), request_id=body.request_id, run_id=None, source='motion_bake', status='running',
                           run_status=None, created_at=now(), feedback=branch['feedback'], error='', motion_job_id=body.request_id)
            branch['stages'][-1]['attempts'].append(attempt)
            job['workflow'] = dict(node_id=body.workflow.node_id, version_id=branch['id'], attempt_id=attempt['id'])
        save_job(svc, pid, job)
        if branch:
            state['versions'].append(branch)
            state['active_version_id'] = branch['id']
            manager.receipt(state, body)
            manager.save(state)
        task = asyncio.create_task(run_bake(svc, pid, body, job), name='avatar-motion-' + body.request_id)
        tasks(svc)[(pid, body.request_id)] = task
        if attempt:
            operations(manager)[attempt['id']] = task
        return copy.deepcopy(job)


def phase_for(manager, pid, job):
    context = job.get('workflow')
    if not context:
        return None, None, None
    state = manager.read(pid, context['node_id'])
    version = next(v for v in state['versions'] if v['id'] == context['version_id'])
    phase = version['stages'][-1]
    attempt = next(a for a in phase['attempts'] if a['id'] == context['attempt_id'])
    if state['active_version_id'] != version['id'] or phase.get('approval'):
        raise ValueError('制作版本已改变；本次动作不能自动登记到其他版本')
    return state, version, attempt


def merge_validation(*reports):
    # Retain per-format comparisons and sampling provenance during delivery rechecks.
    metadata = {key: copy.deepcopy(value) for report in reports for key, value in report.items()
                if key not in {'status', 'checks', 'warnings', 'scope'}}
    checks = copy.deepcopy([check for report in reports for check in report.get('checks', [])])
    passed = checks and all(report.get('status') == 'passed' for report in reports) and all(c['status'] == 'passed' for c in checks)
    return dict(**metadata, status='passed' if passed else 'failed', checks=checks,
                warnings=[item for report in reports for item in report.get('warnings', [])],
                scope='；'.join(report['scope'] for report in reports if report.get('scope')))


async def run_bake(svc, pid, body, job):
    manager = CharacterWorkflows(svc)
    folder = safe_join(svc.storage.game_dir(pid), job['directory'])
    def progress(status, message):
        with svc.storage._lock:
            job.update(status=status, progress=message)
            save_job(svc, pid, job)
    try:
        progress('sampling', '计算角色动作、表情与配饰采样')
        sample_input = dict(model=str(folder / 'source.vrm'), motion=str(folder / 'source.vrma'), output=str(folder),
                            **body.model_dump(include={'clip_index', 'action_name', 'fps', 'adjustment', 'bake_physics'}))
        _write_json(folder / 'input.json', sample_input)
        code, log = await run_process([svc.engines['web'].node(), str(SAMPLER), str(folder / 'input.json')], timeout=300)
        tagged = next((line[len('__RJMOTION__'):] for line in log.splitlines() if line.startswith('__RJMOTION__')), None)
        if code or not tagged:
            raise ValueError('动作采样未完成：' + log[-1500:])
        job['sampling'] = json.loads(tagged)
        preview_hash = digest(folder / 'preview.vrm')
        progress('saving', '保存独立 Blender 工程并重新打开交付文件')
        async with svc.lanes.use('blender'):
            result = await svc.blender.call('motion_bake', path=str(folder / ('source.blend' if body.source_mode == 'working' else 'source.vrm')),
                samples=str(folder / 'samples.json'), out_blend=str(folder / 'working.blend'), out_glb=str(folder / 'animation.glb'),
                **({'out_fbx': str(folder / 'animation.fbx')} if body.export_fbx else {}))
            motion_validation = result['validation']
            missing = job['sampling']['quality']['missing_bindings']
            motion_validation['checks'].append(dict(id='motion_bindings', title='动作绑定完整性',
                status='failed' if missing else 'passed', detail='缺少：' + '、'.join(missing) if missing else '动作骨骼、表情和视线均已匹配'))
            quality = job['sampling']['quality']
            if body.adjustment.plantFeet and not quality.get('contact_intervals'):
                motion_validation.setdefault('warnings', []).append('未识别到足够长的接地区间，本动作没有应用脚底锁定。')
            if quality.get('clamped_samples'):
                motion_validation.setdefault('warnings', []).append(f"脚底目标有 {quality['clamped_samples']} 个采样超出腿部可达范围，最大偏差 {quality['max_ik_error_m']:.4f} m；请减小偏移并目视检查。")
            motion_validation = {**motion_validation, **merge_validation(motion_validation)}
            validation = motion_validation
            if job.get('workflow'):
                progress('checking', '检查工作流模型、贴图、尺度和原有动作')
                with svc.storage._lock:
                    _, version, _ = phase_for(manager, pid, job)
                delivery = await svc.blender.call('character_validate', working_file=str(folder / 'working.blend'),
                    model=str(folder / 'preview.vrm'), height_m=version['height_m'], stage='avatar')
                validation = merge_validation(motion_validation, delivery)
        with svc.storage._lock:
            for kind, expected in result.get('fingerprints', {}).items():
                path = folder / ('working.blend' if kind == 'blend' else 'animation.' + kind)
                if digest(path) != expected:
                    raise ValueError('交付文件在检查后已改变，请重新保存')
            if digest(folder / 'preview.vrm') != preview_hash:
                raise ValueError('预览模型在保存期间已改变，请重新保存')
            for source in job['sources'].values():
                if not Path(source['path']).is_file() or digest(Path(source['path'])) != source['sha256']:
                    raise ValueError('保存期间来源文件已改变，请使用新的来源重新保存')
            for key, filename in [('model', 'source.vrm'), ('motion', 'source.vrma'), *([('working', 'source.blend')] if body.source_mode == 'working' else [])]:
                if digest(folder / filename) != job['sources'][key]['sha256']:
                    raise ValueError('输入副本与来源不一致，请重新保存')
            state, version, attempt = phase_for(manager, pid, job)
            asset_files = [('model', 'preview.vrm'), ('file', 'working.blend'), ('model', 'animation.glb')]
            if body.export_fbx:
                asset_files.append(('file', 'animation.fbx'))
            for kind, filename in asset_files:
                saved = svc.storage.add_asset(pid, kind, folder / filename, name=body.action_name + Path(filename).suffix,
                    source='avatar_motion_bake', meta=dict(motion_bake_id=job['id'], source_asset_id=body.source_asset_id,
                        motion_asset_id=body.motion_asset_id, validation_status=validation['status']))
                job['assets'].append(saved)
                svc.publish_asset(pid, saved)
            motion_validation['motion'] = dict(action_name=body.action_name, sampling=job['sampling'],
                adjustment=body.adjustment.model_dump(), source_sha256=job['sources']['model']['sha256'],
                motion_sha256=job['sources']['motion']['sha256'], files={**result.get('fingerprints', {}), 'vrm': preview_hash})
            validation['motion'] = copy.deepcopy(motion_validation['motion'])
            job['validation'] = validation
            _write_json(folder / 'validation.json', validation)
            job['report_url'] = svc.storage.url(pid, folder / 'validation.json')
            if attempt:
                attempt['result'] = manager.validate_result(pid, version, 'avatar', StageResult(
                    outputs=[dict(slot='model', asset_id=job['assets'][0]['id'])], working_file=job['directory'] + '/working.blend',
                    summary='已保存动作 ' + body.action_name + '，原工程和原版本保留。',
                    limitations=['保存的是完整动作及所选校正；播放速度和临时手动表情不写入动作。',
                                 'VRM 保留实时摆动物理；固定配饰运动在 Blender / GLB / FBX 中。'],
                    evidence_urls=[job['report_url']]))
                attempt.update(status='review', motion_validation=motion_validation, motion_assets=job['assets'])
                hashes = dict(model=attempt['result']['outputs'][0]['sha256'], working=attempt['result']['working_file']['sha256'])
                bind_report(manager, pid, attempt, validation, folder / 'preview.vrm', hashes)
                manager.save(state)
            job.update(status='review', progress='保存完成，等待效果确认' if validation['status'] == 'passed' else '保存完成，部分交付检查未通过')
            save_job(svc, pid, job)
    except (Exception, asyncio.CancelledError) as error:
        with svc.storage._lock:
            job.update(status='blocked', progress='动作保存未完成', error=str(error)[:1600] or '本机任务已中断，请重新保存')
            save_job(svc, pid, job)
            if job.get('workflow'):
                try:
                    state, _, attempt = phase_for(manager, pid, job)
                    attempt.update(status='blocked', error=job['error'])
                    manager.save(state)
                except (ValueError, StopIteration):
                    pass
        if isinstance(error, asyncio.CancelledError):
            raise
    finally:
        tasks(svc).pop((pid, body.request_id), None)
        if job.get('workflow'):
            operations(manager).pop(job['workflow']['attempt_id'], None)


async def close(svc):
    pending = list(tasks(svc).values())
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


@router.post('')
async def create_endpoint(request: Request, pid: str, body: BakeMotion):
    return await start_bake(request.app.state.services, pid, body)


@router.get('')
def list_endpoint(request: Request, pid: str, source_asset_id: str = ''):
    svc = request.app.state.services
    with svc.storage._lock:
        folder = job_path(svc, pid, 'list').parent
        jobs = [read_job(svc, pid, path.stem) for path in folder.glob('*.json')]
        if source_asset_id:
            try:
                inherited_job = svc.storage.get_asset(pid, source_asset_id).get('meta', {}).get('motion_bake_id')
            except KeyError:
                inherited_job = None
            jobs = [job for job in jobs if job['source_asset_id'] == source_asset_id or job['id'] == inherited_job or
                    any(a['id'] == source_asset_id for a in job['assets'])]
        return dict(jobs=sorted(jobs, key=lambda job: job['created_at'], reverse=True)[:20])


@router.get('/{request_id}')
def get_endpoint(request: Request, pid: str, request_id: str):
    with request.app.state.services.storage._lock:
        return read_job(request.app.state.services, pid, request_id)
