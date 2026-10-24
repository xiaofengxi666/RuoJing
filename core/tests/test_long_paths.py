"""Exercise actual long paths; never shorten project names or execution identifiers."""
import asyncio
import base64
import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from ruojing.paths import filesystem_path
from ruojing.runtime.rollout import RecoveryRequired, RunLease, SessionJournal
from ruojing.storage import FileConflictError, Storage, _atomic_write


def long_directory(root):
    # Keep each component below both NTFS's character and POSIX's UTF-8 byte limit.
    while len(str(root)) < 340:
        root = root / ('项目资料' * 16)
    return root


def png_bytes(color):
    output = io.BytesIO()
    Image.new('RGB', (40, 20), color).save(output, format='PNG')
    return output.getvalue()


def test_long_path_journal_lock_atomic_write_and_torn_tail_recovery(tmp_path):
    root = long_directory(tmp_path)
    assert len(str(root)) > 300
    target = root / '完整输出.txt'
    _atomic_write(target, '第一版'.encode('utf-8'))
    _atomic_write(target, '更新内容\r\n'.encode('utf-8'))
    assert filesystem_path(target).read_bytes() == '更新内容\r\n'.encode('utf-8')
    assert not list(filesystem_path(root).glob('*.tmp'))
    lease = RunLease(root)
    try:
        with pytest.raises(RecoveryRequired):
            RunLease(root)
    finally:
        lease.close()
    RunLease(root).close()
    identity = dict(project_id='prj_long', run_id='run_' + 'a' * 32, session_id='task:long', role='designer')
    journal = SessionJournal(root, identity)
    journal.append('checkpoint', {'stage': 'before'})
    with journal.path.open('ab') as stream:
        stream.write(b'{"torn":')
    # Restart from the ordinary path, preserving the incomplete tail as forensic bytes.
    restarted = SessionJournal.existing(root / journal.path.name)
    assert restarted.latest('checkpoint') == {'stage': 'before'}
    restarted.append('checkpoint', {'stage': 'after'})
    assert SessionJournal.existing(root / journal.path.name).latest('checkpoint') == {'stage': 'after'}
    assert next(filesystem_path(root).glob('*.bin')).read_bytes() == b'{"torn":'


@pytest.mark.parametrize('external', [False, True])
def test_long_project_files_keep_conflict_history_and_archive_guards(tmp_path, external):
    store = Storage(tmp_path / 'data')
    project = store.create_project('长路径工程', 'web', '2d', parent_directory=str(tmp_path / 'source') if external else '')
    pid = project['id']
    relative = (long_directory(Path('src')) / '规则.json').as_posix()
    assert len(str(store.game_dir(pid) / relative)) > 300
    store.write_game_file(pid, relative, '{"color":"blue"}', expected_revision=None)
    first, revision = store.read_game_file_snapshot(pid, relative)
    with pytest.raises(FileConflictError):
        store.write_game_file(pid, relative, 'overwrite', expected_revision=None)
    assert store.list_game_files(pid) == [relative]
    original = store.history.capture(pid, kind='manual', label='长路径快照')
    store.write_game_file(pid, relative, '{"color":"red"}', expected_revision=revision)
    store.history.restore(pid, original['id'], store.game_revision(pid))
    assert store.read_game_file(pid, relative) == first
    target = long_directory(tmp_path / 'export') / '完整工程.zip'
    filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
    store.export_game(pid, target)
    with zipfile.ZipFile(filesystem_path(target)) as archive:
        assert archive.namelist() == [relative]
        assert archive.read(relative).decode('utf-8') == first
    store.delete_game_file(pid, relative, expected_revision=revision)
    assert store.list_game_files(pid) == []


def test_long_visual_snapshot_keeps_source_hash_and_model_input_readable(tmp_path):
    from ruojing.llm import image_part
    from ruojing.visual import ImageRegion, image_source, read_image, snapshot_image

    store = Storage(tmp_path / 'data')
    pid = store.create_project('长路径图片', 'web', '2d')['id']
    source = long_directory(store.game_dir(pid) / 'images') / 'reference.png'
    original = png_bytes('blue')
    _atomic_write(source, original)
    relative = source.relative_to(store.game_dir(pid)).as_posix()
    assert image_source(store, pid, path=relative) == source
    directory = long_directory(store.project_dir(pid) / 'runtime/visual')
    prepared, metadata = snapshot_image(store, pid, source, directory, 'current',
        region=ImageRegion(x=0, y=0, width=.5, height=1))
    prepared_bytes, prepared_metadata = read_image(prepared)
    assert (prepared_metadata['width'], prepared_metadata['height']) == (20, 20)
    assert metadata['sha256'] == read_image(source)[1]['sha256']
    assert filesystem_path(directory / 'current.png').read_bytes() == original
    assert metadata['path'] == (directory / 'current.png').relative_to(store.project_dir(pid)).as_posix()
    assert metadata['url'] == f"/files/{pid}/{metadata['path']}"
    assert not str(prepared).startswith('\\\\?\\')
    encoded = image_part(prepared)['image_url']['url']
    assert encoded.startswith('data:image/png;base64,')
    assert base64.b64decode(encoded.split(',', 1)[1]) == prepared_bytes


def test_long_playtest_review_persists_and_still_rejects_replaced_evidence(services):
    from conftest import reply
    from ruojing.acceptance import normalize_contract
    from ruojing.runtime.tools import ToolContext, ToolFailure
    from ruojing.tools.playtest import ExperienceArgs, VisualReviewArgs, get_evidence, report_experience, review_playtest
    from ruojing.visual import ImageRegion, read_image

    response = dict(observations='按钮清晰可见', issues=[], limitations='静态截图不能判断手感',
        assessments=[dict(criterion_id='layout', status='passed', detail='已查看完整画面和按钮局部')])
    svc = services(lambda *_: reply(json.dumps(response, ensure_ascii=False)))
    pid = svc.storage.create_project('长路径视觉验收', 'web', '2d')['id']
    ctx = ToolContext(svc, pid, role='playtester')
    ctx.state['acceptance'] = normalize_contract(dict(goal='检查页面布局', scope='presentation',
        criteria=[dict(id='layout', description='按钮可见', method='visual_review', procedure='查看按钮和整体布局')],
        web_coverage=dict(devices=['desktop'], areas=['layout'])), 'web')
    identity = 'pt_' + 'a' * 32
    directory = long_directory(svc.storage.project_dir(pid) / 'runtime/playtests') / identity
    frame = directory / 'frame.png'
    _atomic_write(frame, png_bytes('blue'))
    record = dict(id=identity, directory=directory.relative_to(svc.storage.project_dir(pid)).as_posix(),
        device='desktop', name='布局检查', ok=True, revision=svc.storage.game_revision(pid),
        screenshots=[dict(file=frame.name, label='页面', **read_image(frame)[1])],
        checks=[dict(area='layout', passed=True)], input_actions=['click'], errors=[])
    report = directory / 'report.json'
    _atomic_write(report, json.dumps(record, ensure_ascii=False).encode('utf-8'))
    ctx.state['playtests'] = {identity: record}

    async def scenario():
        await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus='检查按钮和布局',
            regions={'frame.png': ImageRegion(x=0, y=0, width=.5, height=1)}))
        await report_experience(ctx, ExperienceArgs(passed=True, summary='布局检查通过', evidence_ids=[identity]))

    asyncio.run(scenario())
    assert ctx.state['experience']['passed']
    saved = json.loads(filesystem_path(report).read_text('utf-8'))
    assert saved['visual_review'] == record['visual_review']
    assert len(svc.model.requests) == 1
    content = svc.model.requests[0]['messages'][0]['content']
    assert len([part for part in content if part['type'] == 'image_url']) == 2
    assert all(not source['path'].startswith('\\\\?\\') for source in saved['visual_review']['sources'])
    _atomic_write(frame, png_bytes('red'))
    with pytest.raises(ToolFailure, match='视觉证据已失效'):
        get_evidence(ctx, identity)
