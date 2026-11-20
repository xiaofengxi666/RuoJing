import asyncio

import pytest
from pydantic import ValidationError

from ruojing.runtime.tools import ToolContext, ToolFailure, registry
from ruojing.storage import FileConflictError
from ruojing.tools.dsl import DslCheckArgs, DslEditPropertyArgs, dsl_edit_property, dsl_outline


SOURCE = '﻿// «中文» 🪁\r\nentity Rival { prop speed: float = 6 }\r\nentity Player { prop speed: float = 6 /* 保留 */ }\r\n'
MAIN = 'game Trial 2d\nstate score: int = 6\nprefab Drift { prop drift: float = (-2) prop reach: float = 2 * 3 }\n'


@pytest.fixture
def editor(services):
    svc = services(None)
    pid = svc.storage.create_project('语义修改', 'dsl', '2d')['id']
    svc.storage.write_game_file(pid, 'main.rj', MAIN)
    svc.storage.write_game_file(pid, 'actors.rj', SOURCE)
    return ToolContext(svc, pid, role='dsl_engineer')


def arguments(ctx, edits=None, *, target='Player.speed', expected=6, value=7, pinned=True, **overrides):
    edits = edits or [dict(target=target, expected=expected, value=value)]
    revision = ctx.services.storage.source_revision(ctx.project_id) if pinned else None
    return DslEditPropertyArgs(**{**dict(edits=edits, source_revision=revision), **overrides})


def test_preview_then_commit_preserves_other_rules_and_exact_source_bytes(editor):
    store, pid = editor.services.storage, editor.project_id
    args = arguments(editor)
    outline = asyncio.run(dsl_outline(editor, DslCheckArgs()))
    assert args.source_revision in outline and 'dsl_edit_property' in editor.services.roles['dsl_engineer'].tools
    preview = asyncio.run(dsl_edit_property(editor, args))
    assert not preview['applied'] and '+entity Player { prop speed: float = 7' in preview['diff']
    assert store.source_revision(pid) == args.source_revision and 'file_changes' not in editor.state
    applied = asyncio.run(dsl_edit_property(editor, args.model_copy(update={'apply': True})))
    assert applied['diff'] == preview['diff'] and applied['source_revision'] != args.source_revision
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.replace('6 /*', '7 /*').encode()
    assert not (store.game_dir(pid) / 'export').exists()
    with pytest.raises(FileConflictError):
        asyncio.run(dsl_edit_property(editor, args))


def test_outline_shows_literal_values_and_marks_what_needs_text_editing(editor):
    store, pid = editor.services.storage, editor.project_id
    store.write_game_file(pid, 'extra.rj.ts', 'class Probe { range = 4; }\n')
    outline = asyncio.run(dsl_outline(editor, DslCheckArgs()))
    assert 'entity Player { prop speed = 6 }' in outline and 'entity Rival { prop speed = 6 }' in outline
    assert 'prefab Drift { prop drift = -2 | prop reach [文本编辑] }' in outline
    assert 'prop range [文本编辑]' in outline and 'range = 4' not in outline
    assert 'state score: int = 6' in outline


def test_state_initial_values_edit_by_name_together_with_props(editor):
    store, pid = editor.services.storage, editor.project_id
    edits = [dict(target='score', expected=6, value=10), dict(target='Player.speed', expected=6, value=7)]
    applied = asyncio.run(dsl_edit_property(editor, arguments(editor, edits, pinned=False, apply=True)))
    assert applied['targets'] == ['score', 'Player.speed'] and sorted(applied['paths']) == ['actors.rj', 'main.rj']
    assert store.read_game_file(pid, 'main.rj') == MAIN.replace('int = 6', 'int = 10')
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.replace('6 /*', '7 /*').encode()
    before = store.source_revision(pid)
    # int 状态写成小数会被整份编译拒绝，与属性一起提交时属性也不写
    mixed = [dict(target='Rival.speed', expected=6, value=5), dict(target='score', expected=10, value=10.5)]
    with pytest.raises(ToolFailure, match='RJD2100'):
        asyncio.run(dsl_edit_property(editor, arguments(editor, mixed, pinned=False, apply=True)))
    assert store.source_revision(pid) == before


@pytest.mark.parametrize(('path', 'declaration', 'target', 'expected', 'message'), [
    ('extra.rj', 'state score: int = 6', 'score', 6, '唯一的状态'),
    ('extra.rj', 'state lives: int', 'lives', 0, '不是数值字面量'),
    ('extra.rj', 'state lives: int = 2 * 3', 'lives', 6, '不是数值字面量'),
    ('extra.rj.ts', 'let lives: number = 3;', 'lives', 3, r'\.rj\.ts'),
    ('extra.rj', 'state lives: int = 3', 'lives', 2, '旧值不符'),
])
def test_rejected_state_keeps_the_entire_mixed_batch(editor, path, declaration, target, expected, message):
    store, pid = editor.services.storage, editor.project_id
    store.write_game_file(pid, path, declaration + '\n')
    before = store.source_revision(pid)
    edits = [dict(target='Player.speed', expected=6, value=7), dict(target=target, expected=expected, value=8)]
    with pytest.raises(ToolFailure, match=message):
        asyncio.run(dsl_edit_property(editor, arguments(editor, edits, apply=True)))
    assert store.source_revision(pid) == before


def test_signed_unicode_state_preserves_all_other_bytes(editor):
    store, pid = editor.services.storage, editor.project_id
    original = '\ufeff// 🪁\r\nstate 生命: int = (-3) // 起始值\r\n'.encode()
    store.write_game_bytes(pid, 'extra.rj', original)
    args = arguments(editor, target='生命', expected=-3, value=5, apply=True)
    applied = asyncio.run(dsl_edit_property(editor, args))
    assert applied['applied'] and applied['paths'] == ['extra.rj']
    assert store.read_game_bytes_snapshot(pid, 'extra.rj')[0] == original.replace(b'(-3)', b'(5)')


def test_one_call_without_a_copied_revision_writes_only_the_target(editor):
    store, pid = editor.services.storage, editor.project_id
    before = store.source_revision(pid)
    applied = asyncio.run(dsl_edit_property(editor, arguments(editor, pinned=False, apply=True)))
    assert applied['applied'] and applied['paths'] == ['actors.rj'] and applied['source_revision'] != before
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.replace('6 /*', '7 /*').encode()
    assert store.read_game_file(pid, 'main.rj') == MAIN
    # 旧值是唯一的陈旧保护：同一调用再发一次，实际值已是 7，必须拒绝
    with pytest.raises(ToolFailure, match='旧值不符：实际 7'):
        asyncio.run(dsl_edit_property(editor, arguments(editor, pinned=False, apply=True)))


def test_batch_across_files_is_one_compile_and_all_or_nothing(editor, monkeypatch):
    from ruojing.engines import base
    store, pid = editor.services.storage, editor.project_id
    original, calls = base.run_process, []

    async def counted(*args, **kwargs):
        calls.append(args[0][-1])
        return await original(*args, **kwargs)

    monkeypatch.setattr(base, 'run_process', counted)
    edits = [dict(target='Player.speed', expected=6, value=7.5), dict(target='Rival.speed', expected=6, value=4),
             dict(target='Drift.drift', expected=-2, value=3)]
    before = store.source_revision(pid)
    broken = [*edits[:2], dict(target='Drift.drift', expected=-1, value=3), dict(target='Drift.reach', expected=6, value=5)]
    with pytest.raises(ToolFailure) as refused:
        asyncio.run(dsl_edit_property(editor, arguments(editor, broken, pinned=False, apply=True)))
    assert '第 3 项：Drift.drift 旧值不符' in str(refused.value) and '第 4 项：Drift.reach 不是数值字面量' in str(refused.value)
    assert '全部未写入' in str(refused.value) and store.source_revision(pid) == before
    calls.clear()
    applied = asyncio.run(dsl_edit_property(editor, arguments(editor, edits, pinned=False, apply=True)))
    assert calls == ['plan-edit'] and sorted(applied['paths']) == ['actors.rj', 'main.rj']
    assert applied['targets'] == ['Player.speed', 'Rival.speed', 'Drift.drift']
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.replace('= 6 }', '= 4 }').replace('6 /*', '7.5 /*').encode()
    assert store.read_game_file(pid, 'main.rj') == MAIN.replace('(-2)', '(3)')


def test_batch_rolls_back_when_the_second_file_cannot_be_written(editor, monkeypatch):
    from ruojing import storage as storage_module
    store, pid = editor.services.storage, editor.project_id
    original, written = storage_module._atomic_write, []

    def failing(path, content):
        written.append(path)
        if len(written) == 2:  # 第二个文件写入失败；之后的回滚写入照常
            raise PermissionError('文件被占用')
        return original(path, content)

    edits = [dict(target='Player.speed', expected=6, value=7), dict(target='Drift.drift', expected=-2, value=3)]
    before = store.source_revision(pid)
    args = arguments(editor, edits, pinned=False, apply=True)
    monkeypatch.setattr(storage_module, '_atomic_write', failing)
    with pytest.raises(PermissionError):
        asyncio.run(dsl_edit_property(editor, args))
    monkeypatch.setattr(storage_module, '_atomic_write', original)
    assert len(written) == 3 and store.source_revision(pid) == before
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.encode() and store.read_game_file(pid, 'main.rj') == MAIN


@pytest.mark.parametrize(('source', 'target', 'old', 'message'), [
    (SOURCE, 'Player.speed', 5, '旧值不符'), (SOURCE, 'Ghost.speed', 6, '唯一'),
    (SOURCE.replace('6 /*', '2 * 3 /*'), 'Player.speed', 6, '表达式'),
    (SOURCE.replace('6 /*', '6 prop speed: float = 6 /*'), 'Player.speed', 6, '唯一'),
    (SOURCE + 'entity Player {}', 'Player.speed', 6, '唯一'),
    (SOURCE + 'state wrong: int = "oops"', 'Player.speed', 6, 'RJD'),
])
@pytest.mark.parametrize('pinned', [True, False])
def test_rejected_edit_never_writes(editor, source, target, old, message, pinned):
    store, pid = editor.services.storage, editor.project_id
    store.write_game_file(pid, 'actors.rj', source)
    before = store.source_revision(pid)
    args = arguments(editor, target=target, expected=old, pinned=pinned, apply=True)
    with pytest.raises(ToolFailure, match=message):
        asyncio.run(dsl_edit_property(editor, args))
    assert store.source_revision(pid) == before


def test_repeated_target_and_malformed_requests_are_refused(editor):
    store, pid = editor.services.storage, editor.project_id
    before = store.source_revision(pid)
    twice = [dict(target='Player.speed', expected=6, value=7), dict(target='Player.speed', expected=6, value=8)]
    with pytest.raises(ToolFailure, match='出现了多次'):
        asyncio.run(dsl_edit_property(editor, arguments(editor, twice, pinned=False, apply=True)))
    assert store.source_revision(pid) == before
    for bad in (dict(edits=[]), dict(edits=[dict(target='actors.rj:Player.speed', expected=6, value=7)]),
                dict(edits=[dict(target='entity.Player.speed', expected=6, value=7)]),
                dict(edits=[dict(target='state score', expected=6, value=7)]),
                dict(edits=[dict(target='Player.speed', expected=6, value=7)], source_revision='game Trial 2d'),
                dict(target='Player.speed', expected=6, value=7)):
        with pytest.raises(ValidationError):
            DslEditPropertyArgs(**bad)
    # 一段名是状态；没有这个状态时由编译器侧报出，不写入
    with pytest.raises(ToolFailure, match='找不到唯一的状态 Player'):
        asyncio.run(dsl_edit_property(editor, arguments(editor, target='Player', pinned=False, apply=True)))
    assert store.source_revision(pid) == before


@pytest.mark.parametrize('pinned', [True, False])
def test_concurrent_sibling_edit_invalidates_a_compiled_plan(editor, monkeypatch, pinned):
    from ruojing.engines import base
    original = base.run_process
    store, pid = editor.services.storage, editor.project_id

    async def race(*args, **kwargs):
        result = await original(*args, **kwargs)
        store.write_game_file(pid, 'main.rj', 'game Concurrent 2d')
        return result

    monkeypatch.setattr(base, 'run_process', race)
    with pytest.raises(FileConflictError):
        asyncio.run(dsl_edit_property(editor, arguments(editor, pinned=pinned, apply=True)))
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.encode()
    assert store.read_game_file(pid, 'main.rj') == 'game Concurrent 2d'


def test_supplied_revision_still_pins_the_whole_source(editor):
    store, pid = editor.services.storage, editor.project_id
    args = arguments(editor, apply=True)
    # 目标属性没变、旧值仍相符，但模型看到的那份源码已经不是当前这份
    store.write_game_file(pid, 'main.rj', MAIN + 'state lives: int = 3\n')
    with pytest.raises(FileConflictError, match='源码版本冲突'):
        asyncio.run(dsl_edit_property(editor, args))
    assert store.read_game_bytes_snapshot(pid, 'actors.rj')[0] == SOURCE.encode()


def test_fixed_revision_and_read_only_roles_cannot_apply(editor):
    args = arguments(editor, apply=True)
    editor.verification_revision = editor.services.storage.game_revision(editor.project_id)
    ok, result = asyncio.run(registry.call(editor, 'dsl_edit_property', args.model_dump(), ['dsl_edit_property']))
    assert not ok and result.error_code == 'PERMISSION_DENIED'
    assert not set(editor.services.roles['playtester'].tools) & {'dsl_edit_property'}
