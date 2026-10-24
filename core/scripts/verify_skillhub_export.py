"""Check our ZIP with a user-provided skillhub checkout; no installs or publishing.

From core/: python scripts/verify_skillhub_export.py <skillhub-checkout>
The checkout's CLI dependencies must already be available in this interpreter.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.skillhub import SkillHubExport, export_skill_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    args = parser.parse_args()
    checkout = args.checkout.resolve(strict=True)
    plugin = checkout / 'cli/cli_core/plugin.py'
    if not plugin.is_file():
        parser.error('checkout must contain cli/cli_core/plugin.py')
    spec = SkillHubExport(slug='ruojing-web-qa', author='RuoJing interoperability fixture', version='1.0.0',
        skill={'name': '网页验收方法', 'description': '检查 "重开": # 玩法\n---\nkind: swarm-skill\u2028结束',
               'instructions': '# 验收\n\n验证开始、控制与重开。', 'roles': ['qa'], 'engines': ['web']})
    with tempfile.TemporaryDirectory(prefix='ruojing-skillhub-') as folder:
        workspace = Path(folder)
        # The ZIP is produced above from fixed local test data, not an uploaded archive.
        with zipfile.ZipFile(io.BytesIO(export_skill_package(spec))) as archive:
            archive.extractall(workspace)
        package = workspace / spec.slug
        env = {**os.environ, 'PYTHONPATH': str(checkout / 'cli'), 'PYTHONIOENCODING': 'utf-8'}
        checks = []
        for command in ('validate', 'pack'):
            result = subprocess.run([sys.executable, '-B', '-m', 'openjiuwen_agentichub.main', command, str(package)],
                cwd=workspace, env=env, capture_output=True, text=True, encoding='utf-8', timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise RuntimeError(f'Upstream {command} failed:\n{result.stdout}\n{result.stderr}')
            checks.append(f'upstream CLI {command}: passed')
        # Parse with the upstream YAML dependency, independently of our JSON serialization.
        import yaml
        markdown = (package / 'SKILL.md').read_text('utf-8')
        meta = yaml.safe_load(markdown.split('---\n', 1)[1].split('\n---\n', 1)[0])
        assert meta['description'] == spec.skill.description
        assert meta['display_name'] == spec.skill.name and meta['author'] == spec.author
        assert json.loads(meta['metadata']['ruojing-roles']) == ['qa']
        assert json.loads(meta['metadata']['ruojing-engines']) == ['web']
        assert 'kind' not in meta and 'license' not in meta
        checks.append('upstream YAML metadata, Unicode and multiline round trip: passed')
        print(json.dumps({'checks': checks, 'upstream_plugin_sha256': hashlib.sha256(plugin.read_bytes()).hexdigest()}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
