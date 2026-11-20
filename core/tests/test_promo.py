"""作品封面与宣传图：候选画面绑定版本，导出包内封面可核对；真实浏览器用例在缺少 Edge/Chrome 时跳过。"""
import hashlib
import io
import json
import re
import uuid
import zipfile

import pytest
from PIL import Image

from conftest import creator_client


def fake_screens(store, pid, revision, *, ok=True, labels=("初始画面", "收集金币"), folder="playtests", size=(1440, 900)):
    prefix, manifest = ("pc_", "capture.json") if folder == "promo" else ("pt_", "report.json")
    identity = prefix + uuid.uuid4().hex
    output = store.project_dir(pid) / "runtime" / folder / identity
    output.mkdir(parents=True)
    screenshots = []
    for index, label in enumerate(labels):
        name = f"frame-{index:02}.png"
        Image.new("RGB", size, (40 + index * 60, 120, 200)).save(output / name)
        screenshots.append(dict(file=name, label=label, width=size[0], height=size[1]))
    (output / manifest).write_text(json.dumps(dict(id=identity, revision=revision, ok=ok, device="desktop",
                                                   screenshots=screenshots), ensure_ascii=False), "utf-8")
    return identity


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv('RUOJING_HOME', str(tmp_path / 'creator'))
    with creator_client(monkeypatch) as client:
        created = client.post('/api/examples/meteor-dodge/remix').json()
        yield client, client.app.state.services.storage, created['id']


def test_candidates_follow_revision_and_skip_failed_steps(project):
    client, store, pid = project
    revision = store.game_revision(pid)
    failed = fake_screens(store, pid, revision, ok=False, labels=("初始画面", "操作失败：点击开始"))
    passed = fake_screens(store, pid, revision)
    fake_screens(store, pid, "0" * 64)
    capture = fake_screens(store, pid, revision, folder="promo", labels=("初始画面", "开场 1.5 秒后"))
    info = client.get(f'/api/projects/{pid}/promo').json()
    assert info['revision'] == revision
    order = [(item['source_id'], item['file']) for item in info['candidates']]
    assert order == [(capture, 'frame-01.png'), (capture, 'frame-00.png'), (passed, 'frame-00.png'), (passed, 'frame-01.png'),
                     (failed, 'frame-00.png')]
    assert info['candidates'][-1]['note'] == '来自未通过的试玩'
    assert info['candidates'][0]['url'] == f'/files/{pid}/runtime/promo/{capture}/frame-01.png'
    assert client.get(info['candidates'][0]['url']).headers['content-type'] == 'image/png'
    assert {template['id'] for template in info['templates']} == {'share-card', 'poster', 'square'}
    broken = store.project_dir(pid) / 'runtime' / 'playtests' / passed / 'report.json'
    broken.write_text(json.dumps(dict(revision=revision, ok=True, screenshots=3)), 'utf-8')
    assert [item['source_id'] for item in client.get(f'/api/projects/{pid}/promo').json()['candidates']] == [capture, capture, failed]
    store.write_game_file(pid, 'release-note.txt', 'A later ordinary edit')
    assert client.get(f'/api/projects/{pid}/promo').json()['candidates'] == []


def test_publication_embeds_verified_cover_and_defers_game_start(project):
    client, store, pid = project
    revision = store.game_revision(pid)
    shot = fake_screens(store, pid, revision, size=(390, 844))
    body = dict(scope='full', expected_revision=revision, public_content_confirmed=True,
                cover=dict(source_id=shot, file='frame-01.png'))
    response = client.post(f'/api/projects/{pid}/publication/download', json=body)
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    cover = archive.read('site/cover.jpg')
    with Image.open(io.BytesIO(cover)) as image:
        assert image.format == 'JPEG' and image.size == (1200, 630)
    release = json.loads(archive.read('release.json'))
    assert release['cover'] == 'cover.jpg'
    assert dict(path='cover.jpg', size=len(cover), sha256=hashlib.sha256(cover).hexdigest()) in release['files']
    page = archive.read('site/index.html').decode()
    assert 'data-src="./play/index.html"' in page and 'id="start"' in page and '<iframe src=' not in page
    # 不选封面时保持原来的即时加载。
    plain = client.post(f'/api/projects/{pid}/publication/download', json={**body, 'cover': None})
    plain_archive = zipfile.ZipFile(io.BytesIO(plain.content))
    assert 'site/cover.jpg' not in plain_archive.namelist()
    assert '<iframe src="./play/index.html"' in plain_archive.read('site/index.html').decode()


def test_cover_from_another_revision_or_failed_step_is_rejected(project):
    client, store, pid = project
    revision = store.game_revision(pid)
    old = fake_screens(store, pid, "0" * 64)
    failed = fake_screens(store, pid, revision, ok=False, labels=("操作失败：点击开始",))
    body = dict(scope='full', expected_revision=revision, public_content_confirmed=True)
    for cover in (dict(source_id=old, file='frame-00.png'), dict(source_id=failed, file='frame-00.png')):
        response = client.post(f'/api/projects/{pid}/publication/download', json={**body, 'cover': cover})
        assert response.status_code == 409 and '当前版本的游戏画面' in response.json()['detail']
    for file in ('../report.json', 'frame-00.jpg'):
        response = client.post(f'/api/projects/{pid}/publication/download',
                               json={**body, 'cover': dict(source_id=old, file=file)})
        assert response.status_code == 422


def test_gallery_cards_show_real_covers(project):
    client, store, pid = project
    other = client.post('/api/examples/memory-match/remix').json()['id']
    revision = store.game_revision(pid)
    shot = fake_screens(store, pid, revision)
    games = [dict(project_id=pid, expected_revision=revision, scope='full', cover=dict(source_id=shot, file='frame-00.png')),
             dict(project_id=other, expected_revision=store.game_revision(other), scope='full')]
    response = client.post('/api/publications/gallery/download', json=dict(title='周末游戏集', games=games,
                                                                         public_content_confirmed=True))
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    release = json.loads(archive.read('release.json'))
    site_files = {name.removeprefix('site/') for name in archive.namelist() if name.startswith('site/')}
    assert {entry['path'] for entry in release['files']} == site_files
    assert release['games'][0]['cover'] == f'games/{pid}/cover.jpg' and 'cover' not in release['games'][1]
    listing = archive.read('site/index.html').decode()
    assert f'<img src="./games/{pid}/cover.jpg"' in listing
    assert listing.count('<strong>') == 1  # 没有封面的作品仍显示标题首字。
    assert 'id="start"' in archive.read(f'site/games/{pid}/index.html').decode()


def test_templates_escape_text_and_validate_typed_parameters():
    from ruojing.promo import PARAMETER, templates
    loaded = templates()
    for template in loaded.values():
        assert '<script' not in template.source
        for style in re.findall(r'<style>(.*?)</style>', template.source, re.S):
            assert all((match.group(2) or 'text') != 'text' for match in PARAMETER.finditer(style))
    card = loaded['share-card']
    assert {param['key']: param['type'] for param in card.public()['params']} == {
        'accent': 'color', 'badge': 'text', 'show_brand': 'bool'}
    page = card.fill('<img src=x onerror=alert(1)>', '"引号" & 符号', {'badge': '<b>开玩</b>', 'show_brand': False})
    assert '<img src=x' not in page and '&lt;b&gt;开玩&lt;/b&gt;' in page and '&quot;引号&quot; &amp; 符号' in page
    assert 'data-brand="false"' in page and '{{' not in page
    for values, message in (({'accent': 'red;}body{display:none'}, '颜色'), ({'unknown': 'x'}, '不支持'),
                            ({'show_brand': 'yes'}, '开关'), ({'badge': 'x' * 61}, '60')):
        with pytest.raises(ValueError, match=message):
            card.fill('标题', '', values)
    with pytest.raises(ValueError, match='数字'):
        loaded['square'].fill('标题', '', {'shade': True})


def test_poster_rejects_invalid_parameters_before_browser(project, monkeypatch):
    from ruojing.engines.web import WebEngine
    client, store, pid = project
    monkeypatch.setattr(WebEngine, 'browser', lambda _: 'fixture-browser')
    revision = store.game_revision(pid)
    shot = fake_screens(store, pid, revision)
    body = dict(expected_revision=revision, cover=dict(source_id=shot, file='frame-00.png'),
                template='share-card', title='流星躲避', params={'accent': 'javascript:alert(1)'})
    response = client.post(f'/api/projects/{pid}/promo/poster', json=body)
    assert response.status_code == 422 and '颜色' in response.json()['detail']
    stale = client.post(f'/api/projects/{pid}/promo/poster', json={**body, 'params': {}, 'expected_revision': '0' * 64})
    assert stale.status_code == 409
    assert client.post(f'/api/projects/{pid}/promo/poster', json={**body, 'template': 'missing'}).status_code == 404
    capture = client.post(f'/api/projects/{pid}/promo/captures', json=dict(expected_revision='0' * 64))
    assert capture.status_code == 409 and '版本已改变' in capture.json()['detail']


def test_real_browser_captures_first_screen_and_renders_every_template(project):
    client, store, pid = project
    if not client.app.state.services.engines['web'].browser():
        pytest.skip('未找到 Edge/Chrome')
    revision = store.game_revision(pid)
    response = client.post(f'/api/projects/{pid}/promo/captures', json=dict(device='desktop', expected_revision=revision))
    assert response.status_code == 200, response.text
    data = response.json()
    capture = data['capture']
    assert capture['revision'] == revision and [shot['label'] for shot in capture['screenshots']] == ['初始画面', '开场 1.5 秒后']
    assert data['candidates'][0]['source_id'] == capture['id']
    assert (store.project_dir(pid) / 'runtime' / 'promo' / capture['id'] / 'capture.json').is_file()
    # 拍摄结果不会混进 Agent 的试玩证据目录。
    assert not (store.project_dir(pid) / 'runtime' / 'playtests').exists()
    choice = dict(source_id=capture['id'], file=capture['screenshots'][-1]['file'])
    for template in data['templates']:
        poster = client.post(f'/api/projects/{pid}/promo/poster', json=dict(
            expected_revision=revision, cover=choice, template=template['id'], title='流星躲避 <测试>',
            tagline='左右移动，躲开越来越快的流星。'))
        assert poster.status_code == 200, poster.text
        with Image.open(io.BytesIO(poster.content)) as image:
            assert image.format == 'PNG' and image.size == (template['width'], template['height'])
            # 模板背景是截图的模糊版，整张图不应是单一颜色。
            assert len(image.convert('RGB').resize((32, 32)).getcolors(1024) or []) > 8


def test_export_uses_selected_frame_from_real_playtest(project):
    from ruojing.playtesting import Expectation, PlayScenario, PlayStep
    from ruojing.promo import compose_cover
    from ruojing.runtime.tools import ToolContext
    from ruojing.tools.playtest import record_playtest

    client, store, pid = project
    services = client.app.state.services
    if not services.engines['web'].browser():
        pytest.skip('未找到 Edge/Chrome')
    revision = store.game_revision(pid)
    scenario = PlayScenario(name='试玩封面', steps=[
        PlayStep(action='click', selector='#start', label='进入游戏',
                 expect=Expectation(area='start', path='phase', value='playing')),
    ])
    ctx = ToolContext(services, pid, role='playtester', verification_revision=revision)
    report, _ = client.portal.call(record_playtest, ctx, scenario)
    assert report['ok'], report['errors']

    opening, playing = client.get(f'/api/projects/{pid}/promo').json()['candidates']
    assert [opening['label'], playing['label']] == ['初始画面', '进入游戏']
    assert playing['source'] == 'playtest' and playing['source_id'] == report['id']
    screenshot = client.get(playing['url'])
    assert screenshot.status_code == 200
    response = client.post(f'/api/projects/{pid}/publication/download', json=dict(
        scope='full', expected_revision=revision, public_content_confirmed=True,
        cover=dict(source_id=playing['source_id'], file=playing['file'])))
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read('site/cover.jpg') == compose_cover(io.BytesIO(screenshot.content))
