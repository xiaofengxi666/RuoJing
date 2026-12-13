"""Bounded previews of archived check_production_quality results."""
import json
import re
from dataclasses import dataclass


MAX_REPORT_CHARS = 1_000_000
# Exact suffixes produced by ToolRegistry.call and ContextWindow.compact, including old journals.
_ARCHIVED = re.compile(
    r'(?:\[较早工具输出已归档；用 read_tool_output\(reference="(out_[a-f0-9]{32})"\) 回读。\]'
    r'|（共 \d+ 字符；完整输出已保存。用 read_tool_output\(reference="(out_[a-f0-9]{32})", offset=0, limit=4000\) 分页读取。）)\Z'
)


def archived_reference(text: str) -> str | None:
    suffix = _ARCHIVED.fullmatch(text.partition("\n\n[运行状态] ")[0].rsplit("\n", 1)[-1])
    return (suffix[1] or suffix[2]) if suffix else None


@dataclass
class QualityReportPreview:
    revision: str
    counts: dict[str, int]
    issues: list[tuple[str, str]]
    reference: str | None = None

    @classmethod
    def parse(cls, text: str):
        if not isinstance(text, str) or len(text) > MAX_REPORT_CHARS:
            return None
        # The native agent can append its status line after the tool's JSON.
        try:
            report = json.loads(text.partition("\n\n[运行状态] ")[0])
        except (ValueError, RecursionError):
            return None
        gates = report.get("gates") if isinstance(report, dict) else None
        if not isinstance(gates, list) or not gates:
            return None
        counts = {"passed": 0, "failed": 0, "unverified": 0}
        issues = []
        revision = None
        for gate in gates:
            if not isinstance(gate, dict):
                return None
            status, identity, version = gate.get("status"), gate.get("id"), gate.get("revision")
            if (not isinstance(status, str) or status not in counts or not isinstance(identity, str) or not identity
                    or not isinstance(version, str) or not version or (revision is not None and version != revision)):
                return None
            revision = version
            counts[status] += 1
            if status != "passed":
                detail = gate.get("detail")
                if not isinstance(detail, str):
                    return None
                issues.append((f"{status} {identity}", " ".join(detail.split())))
        return cls(revision, counts, issues)

    @classmethod
    def from_output(cls, text, ctx):
        report = cls.parse(text)
        if report is None and isinstance(text, str) and (reference := archived_reference(text)):
            return cls.from_reference(reference, ctx)
        return report

    @classmethod
    def from_reference(cls, reference, ctx):
        if not isinstance(reference, str) or reference not in ctx.state.get("output_references", {}):
            return None
        try:
            original = ctx.archived_text(reference, MAX_REPORT_CHARS + 1)
        except (OSError, ValueError):
            return None
        report = cls.parse(original)
        if report is not None:
            report.reference = reference
        return report

    def render(self, limit: int) -> str:
        counts = self.counts
        totals = f"成品检查（通过 {counts['passed']}，失败 {counts['failed']}，未验证 {counts['unverified']}）"
        if len(totals) > limit:
            return ""
        header = f"{totals}\n版本 {self.revision}"
        if len(header) > limit:
            header = totals
        labels = [label for label, _ in self.issues]
        remaining = limit - len(header) - sum(1 + len(label) for label in labels)
        if remaining < 0:
            lines = [header]
            omitted = "… 详见原文"
            space = limit - len(header) - 1 - len(omitted)
            if space < 0:
                return header
            for label in labels:
                space -= 1 + len(label)
                if space < 0:
                    break
                lines.append(label)
            return "\n".join([*lines, omitted])

        # Reserve every issue ID before spending space on reasons. Short reasons
        # consume their actual length, leaving longer reasons the rest.
        lines = labels.copy()
        for rank, index in enumerate(sorted(range(len(lines)), key=lambda i: len(self.issues[i][1]))):
            detail = self.issues[index][1]
            allowance = remaining // (len(lines) - rank) - 3  # " — "
            if detail and allowance > 0:
                reason = detail if len(detail) <= allowance else detail[:allowance - 1] + "…"
                lines[index] += " — " + reason
                remaining -= 3 + len(reason)
        return "\n".join([header, *lines])
