import json
import os
from pathlib import Path

import pytest

from scripts import import_skillpack


FEEL = 'skills/disciplines/game-feel'
JAM = 'skills/workflows/game-jam'
REFERENCE = f'{FEEL}/references/timing.md'
ASSET = f'{JAM}/assets/checklist.json'


def write(root, relative, content):
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def files(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob('*') if path.is_file()}


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    source, pack = tmp_path / 'upstream', tmp_path / 'bundled'
    shared = {'LICENSE': b'license\n', 'NOTICE': b'notice\n', REFERENCE: b'one\r\ntwo\r\n', ASSET: b'[]\n'}
    for folder, link in ((FEEL, '`references/timing.md`'), (JAM, '[checklist](./assets/checklist.json)')):
        shared[f'{folder}/SKILL.md'] = f'---\r\nname: {Path(folder).name}\r\n---\r\nsee {link}\r\n'.encode()
    for relative, content in shared.items():
        write(source, relative, content)
        write(pack, relative, content)
    manifest = {'skills': [{'path': FEEL}, {'path': JAM}], 'excluded': [{'path': 'skills/other-engines'}]}
    write(pack, 'pack.json', json.dumps(manifest).encode())
    write(pack, 'local-notes.txt', b'keep me')
    write(source, 'skills/other-engines/other/SKILL.md', b'excluded')
    write(source, f'{FEEL}/scripts/tool.py', b'not shipped')
    write(source, f'{FEEL}/assets/sample.png', b'not shipped')
    monkeypatch.setattr(import_skillpack, 'PACK', pack)
    return source, pack


def test_check_reports_byte_differences_without_writing_then_import_converges(catalog, capsys):
    source, pack = catalog
    assert import_skillpack.main(source, check=True) == 0
    capsys.readouterr()
    (pack / ASSET).unlink()
    write(pack, REFERENCE, b'one\ntwo\n')
    write(pack, 'LICENSE', b'old license')
    write(pack, f'{FEEL}/references/obsolete.md', b'old reference')
    before, upstream = files(pack), files(source)

    assert import_skillpack.main(source, check=True) == 1
    report = capsys.readouterr().out
    for relative in (ASSET, REFERENCE, 'LICENSE', f'{FEEL}/references/obsolete.md'):
        assert relative in report
    assert files(pack) == before
    assert import_skillpack.main(source) == 0
    managed = ('LICENSE', 'NOTICE', REFERENCE, ASSET, f'{FEEL}/SKILL.md', f'{JAM}/SKILL.md')
    assert files(pack) == {**{key: upstream[key] for key in managed}, 'pack.json': before['pack.json'],
                           'local-notes.txt': before['local-notes.txt']}
    assert files(source) == upstream
    assert import_skillpack.main(source, check=True) == 0
    os.utime(pack / REFERENCE, (1000000000, 1000000000))
    modified = (pack / REFERENCE).stat().st_mtime_ns
    assert import_skillpack.main(source) == 0
    assert (pack / REFERENCE).stat().st_mtime_ns == modified


@pytest.mark.parametrize('problem', ['missing-notice', 'missing-skill', 'wrong-name', 'empty-body', 'unlisted',
                                     'missing-reference', 'missing-asset', 'invalid-text'])
def test_invalid_upstream_does_not_change_any_installed_files(catalog, problem, capsys):
    source, pack = catalog
    write(source, 'LICENSE', b'new license')
    if problem == 'missing-notice':
        (source / 'NOTICE').unlink()
        expected = 'NOTICE'
    elif problem in ('missing-reference', 'missing-asset'):
        expected = REFERENCE if problem == 'missing-reference' else ASSET
        (source / expected).unlink()
    elif problem == 'invalid-text':
        expected = ASSET
        write(source, expected, b'\xff')
    elif problem == 'unlisted':
        expected = 'skills/other-engines-extra/new-skill'
        write(source, f'{expected}/SKILL.md', b'new method')
    else:
        expected = f'{JAM}/SKILL.md'
        if problem == 'missing-skill':
            (source / expected).unlink()
        elif problem == 'empty-body':
            write(source, expected, b'---\nname: game-jam\n---\n')
        else:
            write(source, expected, b'---\nname: unrelated\n---\n')
    before = files(pack)
    for check in (False, True):
        assert import_skillpack.main(source, check=check) == 2
        assert expected in capsys.readouterr().err.replace('\\', '/')
        assert files(pack) == before


def test_publish_error_restores_licenses_and_skill_tree(catalog, monkeypatch):
    source, pack = catalog
    for relative in ('LICENSE', 'NOTICE', REFERENCE):
        write(source, relative, b'updated\n')
    before = files(pack)
    replace = Path.replace
    failed = False

    def fail_once(path, target):
        nonlocal failed
        if target == pack / 'skills' and not failed:
            failed = True
            raise PermissionError('simulated sharing violation')
        return replace(path, target)

    monkeypatch.setattr(Path, 'replace', fail_once)
    assert import_skillpack.main(source) == 2
    assert failed and files(pack) == before
    assert import_skillpack.main(source) == 0
    assert import_skillpack.main(source, check=True) == 0


def test_imports_root_router_and_preserves_declared_local_adaptations(catalog):
    source, pack = catalog
    manifest = json.loads((pack / 'pack.json').read_bytes())
    manifest['skills'][0]['adapted_files'] = ['SKILL.md', 'references/timing.md']
    manifest['skills'].append({'path': 'skills/workflows/router', 'source': 'router/SKILL.md'})
    write(pack, 'pack.json', json.dumps(manifest).encode())
    write(pack, f'{FEEL}/SKILL.md', b'local adaptation')
    write(pack, REFERENCE, b'local timing')
    router = b'---\nname: router\n---\nsee `references/table.md`\n'
    write(source, 'router/SKILL.md', router)
    write(source, 'router/references/table.md', b'skills')
    assert import_skillpack.main(source) == 0
    assert (pack / 'skills/workflows/router/SKILL.md').read_bytes() == router
    assert (pack / 'skills/workflows/router/references/table.md').read_bytes() == b'skills'
    assert (pack / f'{FEEL}/SKILL.md').read_bytes() == b'local adaptation'
    assert (pack / REFERENCE).read_bytes() == b'local timing'
    assert import_skillpack.main(source, check=True) == 0
