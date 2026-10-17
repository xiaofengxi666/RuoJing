"""Exercise actual long paths; never shorten project names or execution identifiers."""
import zipfile
from pathlib import Path

import pytest

from ruojing.paths import filesystem_path
from ruojing.runtime.rollout import RecoveryRequired, RunLease, SessionJournal
from ruojing.storage import FileConflictError, Storage, _atomic_write


def long_directory(root):
    # Keep each component below both NTFS's character and POSIX's UTF-8 byte limit.
    while len(str(root)) < 340:
        root = root / ('项目资料' * 16)
    return root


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
