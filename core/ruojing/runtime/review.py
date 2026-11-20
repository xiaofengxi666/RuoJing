"""Normalize task reviews and keep their evidence attached to source revisions."""
import hashlib
import json
from dataclasses import dataclass

from .plan_tasks import task_session_id


@dataclass(frozen=True)
class ReviewResult:
    id: str
    run_id: str
    task_id: str
    session_id: str
    source: str
    reviewer_role: str
    decision: str
    summary: str
    findings: list[dict]
    evidence_refs: list[dict]

    def to_dict(self):
        return dict(id=self.id, run_id=self.run_id, task_id=self.task_id, session_id=self.session_id,
                    source=self.source, reviewer_role=self.reviewer_role, decision=self.decision,
                    summary=self.summary, findings=self.findings, evidence_refs=self.evidence_refs)


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:20]


def _source_report(task):
    if task.get("peer_review"):
        return "peer_review", task.get("peer_review_report"), task.get("peer_review", {}).get("policy", {}).get("reviewer_role", task["role"])
    if task["role"] == "qa":
        return "qa", task.get("qa"), task["role"]
    if task["role"] == "playtester":
        return "experience", task.get("experience"), task["role"]
    return None, None, task["role"]


def _evidence_ref(run, task, source, *, kind, revision=None, path=None, line=None,
                  evidence_id=None, detail=None):
    identity = _digest([run.get("id"), task["id"], source, kind, revision, path, line, evidence_id, detail])
    ref = dict(id="evidence_" + identity, kind=kind, source=source, run_id=run.get("id"),
               task_id=task["id"], session_id=task_session_id(task))
    for key, value in (("revision", revision), ("path", path), ("line", line),
                       ("evidence_id", evidence_id), ("detail", detail)):
        if value is not None:
            ref[key] = value
    return ref


def _normalize(run, task, source, report, reviewer_role):
    report = report or {}
    refs = []
    file_refs = {}
    for path, revision in sorted((report.get("files") or {}).items()):
        ref = _evidence_ref(run, task, source, kind="source_file", path=path, revision=revision)
        refs.append(ref)
        file_refs[path] = ref
    revision = report.get("revision")
    for item in (report.get("evidence") or []):
        if not isinstance(item, dict):
            continue
        path = item.get("path") or item.get("file")
        ref = _evidence_ref(run, task, source, kind="playtest_evidence" if source == "experience" else "report_evidence",
            path=path, revision=item.get("revision") or revision,
            evidence_id=item.get("evidence_id") or item.get("id"), detail=item.get("scenario"))
        refs.append(ref)
    findings = []
    rows = [(item, item.get("status"), index) for index, item in enumerate(report.get("issues") or []) if isinstance(item, dict)]
    rows += [(item, item.get("status"), len(rows) + index)
             for index, item in enumerate(report.get("acceptance_results") or [])
             if isinstance(item, dict) and item.get("status") in {"failed", "unverified"}]
    for item, status, index in rows:
        path, line = item.get("path") or item.get("frame"), item.get("line")
        related = [file_refs[path]["id"]] if path in file_refs else []
        detail = str(item.get("detail") or item.get("description") or item.get("id") or "未提供详细说明")
        issue_ref = _evidence_ref(run, task, source, kind="finding", revision=item.get("revision") or revision,
                                  path=path, line=line, evidence_id=item.get("evidence_id"), detail=detail)
        refs.append(issue_ref)
        if issue_ref["id"] not in related:
            related.append(issue_ref["id"])
        findings.append(dict(id="finding_" + _digest([run.get("id"), task["id"], source, index, detail]),
            severity=item.get("severity") or "unrated", status=status or "reported", owner=item.get("owner"),
            path=path, line=line, detail=detail, evidence_ref_ids=related))
    if report.get("not_applicable"):
        decision = "not_applicable"
    elif report.get("passed") is True:
        decision = "passed"
    elif report.get("passed") is False:
        decision = "failed"
    else:
        decision = "unverified"
    result_id = "review_" + _digest([run.get("id"), task["id"], source, report])
    return ReviewResult(result_id, run.get("id", ""), task["id"], task_session_id(task), source,
                        reviewer_role, decision, str(report.get("summary") or report.get("reason") or "未形成评审结论"),
                        findings, refs).to_dict()


def task_review_results(run, task):
    source, report, reviewer_role = _source_report(task)
    if source is None:
        return []
    if report:
        return [_normalize(run, task, source, report, reviewer_role)]
    if task.get("status") not in {"failed", "incomplete"}:
        return []
    return [_normalize(run, task, source, {"summary": task.get("error") or "评审尚未完成"}, reviewer_role)]


def run_review_results(run):
    return [result for task in run.get("tasks", []) for result in task.get("review_results", [])]
