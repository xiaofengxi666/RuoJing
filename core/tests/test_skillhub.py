import io
import zipfile

import pytest

from test_api import client
from ruojing.skillhub import SkillHubExport, export_skill_package


def export_body():
    return {
        "slug": "web-game-qa", "author": "测试作者", "version": "1.2.3",
        "skill": {"name": "网页验收方法", "description": "检查开始、重开和移动端操作。",
                  "instructions": "# 验收步骤\n\n1. 检查开始。\n2. 检查重开。",
                  "roles": ["qa"], "engines": ["web"], "enabled": True, "activation": "always"},
    }


def test_export_http_is_a_download_and_does_not_mutate_library(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        # A saved Skill and private data are not part of the exported draft.
        saved = http.post('/api/skills', json={**export_body()['skill'], 'instructions': '保留已保存版本'}).json()
        http.put('/api/settings', json={'llm': {'api_key': 'private-export-test-secret'}})
        before = http.get('/api/skills').json()
        response = http.post('/api/skills/skillhub-export', json=export_body())
        assert response.status_code == 200
        assert response.headers['content-type'] == 'application/zip'
        assert response.headers['content-disposition'] == 'attachment; filename="web-game-qa-1.2.3.zip"'
        assert response.headers['cache-control'] == 'no-store'
        with zipfile.ZipFile(io.BytesIO(response.content)) as package:
            assert set(package.namelist()) == {'web-game-qa/SKILL.md', 'web-game-qa/README.md'}
            content = package.read('web-game-qa/SKILL.md').decode('utf-8')
            assert content.split('\n---\n', 1)[1].strip() == export_body()['skill']['instructions']
            assert 'activation:' not in content and 'enabled:' not in content
            assert 'license:' not in content
            for name in package.namelist():
                text = package.read(name).decode('utf-8')
                assert 'private-export-test-secret' not in text
                assert saved['id'] not in text and '保留已保存版本' not in text
        assert http.get('/api/skills').json() == before
        assert response.content == http.post('/api/skills/skillhub-export', json=export_body()).content


@pytest.mark.parametrize('patch', [
    {'slug': '../escape'}, {'slug': 'a/b'}, {'slug': 'a\\b'}, {'slug': 'Upper'},
    {'slug': 'two--hyphens'}, {'slug': 'a' * 65}, {'slug': 'con'}, {'slug': 'lpt1'},
    {'slug': 'x\nInjected-header: value'}, {'slug': ''}, {'author': '  '},
    {'version': '1.0.0-rc1'}, {'version': '1.0'},
    {'project_path': 'C:/private'},
])
def test_rejects_nonportable_or_unknown_export_metadata(patch):
    with pytest.raises(ValueError):
        SkillHubExport(**{**export_body(), **patch})


def test_unicode_and_yaml_characters_cannot_escape_frontmatter():
    body = export_body()
    body['skill']['description'] = '引号 " 和冒号: # 注释\n---\nkind: swarm-skill\u2028新行'
    body['author'] = '"作者"\nroles: [admin]'
    data = export_skill_package(SkillHubExport(**body))
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        content = package.read('web-game-qa/SKILL.md').decode('utf-8')
    assert content.count('\n---\n') == 1
    assert '\nkind:' not in content and '\nroles:' not in content
    assert content.endswith(body['skill']['instructions'] + '\n')


def test_export_requires_creator_authentication(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        http.headers.pop('Authorization', None)
        http.cookies.clear()
        assert http.post('/api/skills/skillhub-export', json=export_body()).status_code == 401
