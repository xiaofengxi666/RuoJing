"""Static collection exports with real example files; no model or hosting service calls."""
import hashlib
import io
import json
import zipfile

import pytest

from conftest import creator_client


@pytest.fixture
def collection(tmp_path, monkeypatch):
    monkeypatch.setenv('RUOJING_HOME', str(tmp_path / 'creator'))
    with creator_client(monkeypatch) as client:
        games = []
        for example, scope in [('meteor-dodge', 'trial'), ('memory-match', 'full')]:
            project = client.post(f'/api/examples/{example}/remix').json()
            info = client.get(f'/api/projects/{project["id"]}/publication').json()
            games.append(dict(project_id=project['id'], expected_revision=info['current_revision'],
                scope=scope, description=f'公开试玩介绍：{project["name"]}'))
        yield client, dict(title='周末游戏集', description='浏览两个小游戏', games=games, public_content_confirmed=True)


def test_gallery_packages_selected_scopes_with_complete_manifest(collection):
    client, body = collection
    store = client.app.state.services.storage
    for game in body['games']:
        store.update_project(game['project_id'], description='内部创作需求，仅用于制作')
    response = client.post('/api/publications/gallery/download', json=body)
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    release = json.loads(archive.read('release.json'))
    assert release['kind'] == 'gallery' and release['status'] == 'exported'
    assert len(release['games']) == 2
    site_files = {name.removeprefix('site/') for name in archive.namelist() if name.startswith('site/')}
    assert {entry['path'] for entry in release['files']} == site_files
    for item in release['files']:
        data = archive.read('site/' + item['path'])
        assert len(data) == item['size'] and hashlib.sha256(data).hexdigest() == item['sha256']
    for selected, published in zip(body['games'], release['games']):
        assert selected['expected_revision'] == published['revision']
        assert selected['description'] == published['description']
        config = archive.read(f'site/{published["entry"]}play/src/config.js')
        expected = b'TRIAL = true' if selected['scope'] == 'trial' else b'TRIAL = false'
        assert expected in config
        assert b'href="../../"' in archive.read('site/' + published['entry'] + 'index.html')
    assert not any('/trial/' in name for name in archive.namelist())
    assert '内部创作需求' not in archive.read('site/index.html').decode()
    assert b'<iframe' not in archive.read('site/index.html')  # Listing does not start every game.
    assert {'Dockerfile', '.dockerignore', 'README.md'} <= set(archive.namelist())
    assert '子目录' in archive.read('README.md').decode()


def test_one_stale_member_blocks_export_until_refreshed(collection):
    client, body = collection
    store = client.app.state.services.storage
    game = body['games'][1]
    store.write_game_file(game['project_id'], 'release-note.txt', 'A later ordinary edit')
    response = client.post('/api/publications/gallery/download', json=body)
    assert response.status_code == 409 and '版本已改变' in response.json()['detail']
    game['expected_revision'] = store.game_revision(game['project_id'])
    assert client.post('/api/publications/gallery/download', json=body).status_code == 200


def test_mid_export_change_discards_collection_and_releases_all_leases(collection, monkeypatch):
    from ruojing import gallery_api
    client, body = collection
    store = client.app.state.services.storage
    original = gallery_api.write_site
    written_archives = []

    def write_then_edit(archive, *args, **kwargs):
        result = original(archive, *args, **kwargs)
        written_archives.append(archive.filename)
        store.write_game_file(body['games'][0]['project_id'], 'release-note.txt', 'External edit during export')
        return result

    with monkeypatch.context() as patch:
        patch.setattr(gallery_api, 'write_site', write_then_edit)
        response = client.post('/api/publications/gallery/download', json=body)
    assert response.status_code == 409 and '导出期间发生变化' in response.json()['detail']
    from pathlib import Path
    assert written_archives and all(not Path(name).exists() for name in written_archives)
    body['games'][0]['expected_revision'] = store.game_revision(body['games'][0]['project_id'])
    assert client.post('/api/publications/gallery/download', json=body).status_code == 200


def test_active_member_must_finish_before_export(collection, monkeypatch):
    client, body = collection
    store = client.app.state.services.storage
    with monkeypatch.context() as patch:
        patch.setattr(store, 'has_active_runs', lambda pid, **_: pid == body['games'][1]['project_id'])
        response = client.post('/api/publications/gallery/download', json=body)
    assert response.status_code == 409 and '正在制作' in response.json()['detail']
    assert client.post('/api/publications/gallery/download', json=body).status_code == 200


def test_collection_limit_applies_across_games(collection, monkeypatch):
    from ruojing import gallery_api
    client, body = collection
    first = client.post('/api/publications/gallery/download', json=body)
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(first.content)).read('release.json'))
    one_game_size = sum(item['size'] for item in manifest['files'] if item['path'].startswith(manifest['games'][0]['entry']))
    with monkeypatch.context() as patch:
        patch.setattr(gallery_api, 'MAX_GALLERY_BYTES', one_game_size + 100)
        response = client.post('/api/publications/gallery/download', json=body)
    assert response.status_code == 409 and '资源' in response.json()['detail']
    assert client.post('/api/publications/gallery/download', json=body).status_code == 200


def test_collection_requires_one_scope_per_project_and_explicit_confirmation(collection):
    client, body = collection
    duplicate = {**body, 'games': [body['games'][0], {**body['games'][0], 'scope': 'full'}]}
    assert client.post('/api/publications/gallery/download', json=duplicate).status_code == 422
    assert client.post('/api/publications/gallery/download', json={**body, 'public_content_confirmed': False}).status_code == 422
