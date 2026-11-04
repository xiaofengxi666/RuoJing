"""Offline context-size comparison; no model calls, timing claims or user-data writes."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.runtime.handoff import task_handoff
from ruojing.skill_context import catalog_prompt
from ruojing.skillpacks import pack_skills


def compare_catalog(name, items, query):
    before = ('## 可按需加载的 Skill\n以下 Skill 已启用且适用于你，正文未展开。开始工作前对照任务挑选相关的，'
              '用 use_skill 加载后再动手；与任务无关的不要加载。\n'
              + '\n'.join(f"- {item['id']}：{item['name']} — {item['description']}" for item in items))
    after = catalog_prompt(items, query)
    return dict(scenario=name, skill_count=len(items), before_chars=len(before), after_chars=len(after),
                reduction_percent=round((1 - len(after) / len(before)) * 100, 1),
                all_ids_retained=all(f"- {item['id']}：" in after for item in items))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    applicable = [item for item in pack_skills()
                  if (not item['engines'] or 'web' in item['engines'])
                  and (not item['roles'] or 'web_engineer' in item['roles'])]
    synthetic = [dict(id=f'fixture-{i}', name=f'隔离制作规范 {i}', description=('通用制作说明，描述原型的实现方式。' * 20)[:300])
                 for i in range(60)]
    issues = [dict(severity='minor', owner='artist', detail=f'隔离样例的轻微问题 {i}') for i in range(20)]
    issues.append(dict(severity='blocker', owner='web_engineer', detail='隔离样例：结算按钮没有响应'))
    report = dict(passed=False, summary='很长的背景说明。' * 1000, issues=issues,
                  checks=dict(run=dict(ok=True, revision='isolated-old', log='冗长日志' * 1000)))
    before = json.dumps(report, ensure_ascii=False)[:3000]
    after = task_handoff(dict(id='fixture', title='隔离交接', status='completed', qa=report),
                         '工程师', Path.cwd(), 'isolated-current', None)
    result = dict(
        method='Offline character counts, not tokens, model quality or wall-clock performance.',
        catalogs=[compare_catalog('bundled_web_engineer_all_enabled_in_memory', applicable, '制作一关横版平台跳跃原型'),
                  compare_catalog('isolated_60_entry_long_description_fixture', synthetic, '制作原型')],
        handoff=dict(scenario='isolated_late_blocker_report_fixture', before_chars=len(before), after_chars=len(after),
                     before_includes_blocker='结算按钮没有响应' in before,
                     after_includes_blocker='结算按钮没有响应' in after,
                     omitted_issues_disclosed='项问题未展开' in after))
    text = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
