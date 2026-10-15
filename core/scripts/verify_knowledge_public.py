"""Optional, bounded public-network smoke test; no account credentials or model calls."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.knowledge_sources import SourceInput
from ruojing.library import Library
from ruojing.public_http import fetch_public


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    lib = Library(args.output / 'home')
    report = {'model_calls': 0, 'juejin_author': {}, 'public_link': {}}
    try:
        source = lib.sources.create(SourceInput(name='掘金作者公开验证', provider='juejin',
            author_url='https://juejin.cn/user/413072099914717/posts', max_articles=1))
        source = lib.sources.sync(source['id'], 1)
        before = [(doc['id'], doc['version']) for doc in lib.knowledge()]
        source = lib.sources.sync(source['id'], source['version'])
        after = [(doc['id'], doc['version']) for doc in lib.knowledge()]
        report['juejin_author'] = {'passed': bool(before) and before == after and source['last_result']['unchanged'] == 1,
            'source': source['author_url'], 'documents': len(after), 'unchanged': source['last_result']['unchanged'],
            'article_urls': [doc['source'] for doc in lib.knowledge()]}
    except ValueError as error:
        report['juejin_author'] = {'passed': False, 'error': str(error)}
    try:
        response = fetch_public('https://example.com', headers_only=True)
        report['public_link'] = {'passed': response['status'] == 200, 'status': response['status']}
    except ValueError as error:
        report['public_link'] = {'passed': False, 'error': str(error)}
    (args.output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True))
    return 0 if all(report[key]['passed'] for key in ('juejin_author', 'public_link')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
