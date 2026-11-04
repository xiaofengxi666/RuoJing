"""Summarize upstream facts without confusing finished work with verified work."""
from pathlib import Path

from ..storage import safe_join

REPORT_ITEMS = 12
SUMMARY_CHARS = 1200
STATUS = {"completed": "已完成", "failed": "失败", "incomplete": "未完成", "skipped": "已跳过",
          "pending": "待执行", "running": "执行中", "interrupted": "已中断", "cancelled": "已取消"}
SEVERITY = {"blocker": 0, "major": 1, "minor": 2}


def _text(value, limit=240):
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _version(revisions: set, current: str) -> str:
    if not revisions or not any(revisions):
        return "未提供版本证据，需核对"
    if not all(revisions):
        return "部分证据缺少版本，需核对"
    return "当前版本" if revisions == {current} else "历史版本或混合版本，需复验"


def _report(label: str, report: dict, revision: str, acceptance_hash: str | None) -> list[str]:
    rows = report.get("acceptance_results", [])
    checks = report.get("checks", {})
    evidence = [*rows, *checks.values()]
    if report.get("revision") or not evidence:
        evidence.append(report)
    version = _version({item.get('revision') for item in evidence}, revision)
    if acceptance_hash and report.get("contract_hash") != acceptance_hash:
        version += "；尚未匹配当前验收清单"
    verdict = "通过" if report.get("passed") is True else "未通过" if report.get("passed") is False else "未评估"
    lines = [f"{label}原报告结论：{verdict}（{version}，仅代表该报告覆盖范围）"]
    # Failures and unverified requirements precede long summaries and evidence arrays.
    issues = sorted(report.get("issues", []), key=lambda item: SEVERITY.get(item.get("severity"), 3))
    for issue in issues[:REPORT_ITEMS]:
        location = _text(issue.get('path'), 160)
        if location and issue.get('line') is not None:
            location += f":{issue['line']}"
        target = " · ".join(part for part in (_text(issue.get('owner'), 80), location) if part)
        lines.append(f"- 问题 [{issue.get('severity', 'unknown')}] {target}：{_text(issue.get('detail'))}")
    if len(issues) > REPORT_ITEMS:
        lines.append(f"- 另有 {len(issues) - REPORT_ITEMS} 项问题未展开，不能视为已解决。")
    unresolved = [row for row in rows if row.get("status") != "passed" or row.get("revision") != revision]
    unresolved.sort(key=lambda row: not row.get("required", True))
    for row in unresolved[:REPORT_ITEMS]:
        state = row.get("status", "unverified")
        if row.get("revision") != revision:
            state += "；版本待复验"
        lines.append(f"- 验收 {row.get('id', '?')} [{state}]：{_text(row.get('detail') or row.get('description'))}")
    if len(unresolved) > REPORT_ITEMS:
        lines.append(f"- 另有 {len(unresolved) - REPORT_ITEMS} 项未通过或待复验的验收项未展开。")
    limitations = [*report.get("unverified", []), *report.get("limitations", [])]
    for note in limitations[:REPORT_ITEMS]:
        lines.append("- 未验证／限制：" + _text(note))
    if len(limitations) > REPORT_ITEMS:
        lines.append(f"- 另有 {len(limitations) - REPORT_ITEMS} 项未验证／限制未展开。")
    files = list(report.get("files", {}))
    if files:
        lines.append("复核文件：" + ", ".join(files[:REPORT_ITEMS]))
        if len(files) > REPORT_ITEMS:
            lines.append(f"另有 {len(files) - REPORT_ITEMS} 个复核文件未展开。")
    if report.get("summary"):
        lines.append("报告摘要：" + _text(report["summary"], 400))
    evidence_ids = [item.get("id") for item in report.get("evidence", []) if item.get("id")]
    if evidence_ids:
        lines.append("证据记录：" + ", ".join(evidence_ids[:REPORT_ITEMS]))
        if len(evidence_ids) > REPORT_ITEMS:
            lines.append(f"另有 {len(evidence_ids) - REPORT_ITEMS} 条证据记录未展开。")
    return lines


def task_handoff(task: dict, role_name: str, root: Path, revision: str, acceptance_hash: str | None) -> str:
    lines = [f"## {role_name}·{task['title']}（{task['id']}）",
             f"执行状态：{STATUS.get(task.get('status'), task.get('status', '未知'))}；执行完成不等于验收通过。"]
    for path in task.get("required_artifacts", []):
        try:
            state = "存在（未据此判断内容正确）" if safe_join(root, path).is_file() else "缺失"
        except (OSError, ValueError):
            state = "无法核对"
        lines.append(f"必需产出 [{state}]：{path}")
    if task.get("artifacts"):
        lines.append("产出记录：" + ", ".join(task["artifacts"][:20]))
        if len(task["artifacts"]) > 20:
            lines.append(f"另有 {len(task['artifacts']) - 20} 项产出未展开。")
    checks = task.get("engine_checks") or (task.get("qa") or {}).get("checks", {})
    for name, check in checks.items():
        state = "通过" if check.get("ok") is True else "失败" if check.get("ok") is False else "未评估"
        lines.append(f"工程检查 {name}：{state}（{_version({check['revision']} if check.get('revision') else set(), revision)}）")
    reports = [(label, task[key]) for key, label in (("qa", "QA"), ("experience", "试玩"), ("peer_review_report", "互评")) if task.get(key)]
    if not reports:
        lines.append("验收报告：未评估（本任务未提交 QA、试玩或互评报告）。")
    for label, report in reports:
        lines.extend(_report(label, report, revision, acceptance_hash if label != "互评" else None))
    if task.get("error"):
        lines.append("执行问题：" + _text(task["error"], 600))
    if task.get("fallback") and task.get("status") == "skipped":
        lines.append("下游替代方案：" + _text(task["fallback"], 600))
    if task.get("result"):
        lines.append("专家摘要：" + _text(task["result"], SUMMARY_CHARS))
    return "\n".join(lines)
