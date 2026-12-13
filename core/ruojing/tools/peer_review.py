"""Structured, source-backed expert review reports; no edits or invented validation."""
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tool_receipts import verify_receipt_citations
from ..runtime.tools import ToolContext, ToolFailure, registry
from ..storage import TEXT_SUFFIXES


class ReviewIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    severity: Literal["minor", "major", "blocker"]
    path: str = Field(min_length=1, max_length=500)
    line: int | None = Field(None, ge=1)
    detail: str = Field(min_length=10, max_length=1600)


class ReviewReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str = Field(min_length=1, max_length=1200)
    reviewed_paths: list[str] = Field(min_length=1, max_length=100)
    issues: list[ReviewIssue] = Field(default_factory=list, max_length=20)
    limitations: list[Annotated[str, Field(max_length=1200)]] = Field(default_factory=list, max_length=12)


@registry.register("report_peer_review", "提交本任务的独立源码互评。必须实际读取范围内文件，引用当前路径和具体问题；通过仅表示该复核范围未发现阻断问题，不能代替运行或试玩。", ReviewReport)
async def report_peer_review(ctx: ToolContext, args: ReviewReport):
    target = ctx.state.get("peer_review_target")
    if not target:
        raise ToolFailure("仅交叉复核任务可以提交此报告")
    required, reviewed = set(target["required_paths"]), set(args.reviewed_paths)
    if required - reviewed:
        raise ToolFailure("尚未覆盖本次复核文件：" + ", ".join(sorted(required - reviewed)))
    storage = ctx.services.storage
    files, line_counts = {}, {}
    for path in sorted(reviewed):
        if PurePosixPath(path).suffix.lower() not in TEXT_SUFFIXES:
            raise ToolFailure("源码互评不把二进制元数据当作内容审查：" + path)
        key = storage.game_file_key(ctx.project_id, path)
        content, revision = storage.read_game_bytes_snapshot(ctx.project_id, path)
        if ctx.state.get("file_revisions", {}).get(key) != revision:
            raise ToolFailure("请先读取当前文件再提交复核：" + path)
        files[path] = revision
        line_counts[path] = len(content.splitlines())
    for issue in args.issues:
        if issue.path not in files:
            raise ToolFailure("问题必须引用已读取的文件：" + issue.path)
        if issue.line is not None and issue.line > line_counts[issue.path]:
            raise ToolFailure("问题行号超出当前文件：" + issue.path)
    issues = [{**issue.model_dump(), "owner": target["author_role"]} for issue in args.issues]
    citation_text = "\n".join([
        args.summary,
        *(issue.detail for issue in args.issues),
        *args.limitations,
    ])
    receipts = list(ctx.state.get("tool_receipts_snapshot") or ())
    receipt_verdict = verify_receipt_citations(citation_text, receipts)
    report = dict(passed=not any(issue["severity"] in {"major", "blocker"} for issue in issues),
        summary=args.summary, issues=issues, files=files, limitations=args.limitations,
        author_task_id=target["author_task_id"], reviewer_role=ctx.role, focus=target["focus"],
        receipt_verdict=receipt_verdict)
    ctx.state["peer_review_report"] = report
    ctx.emit("peer_review.report", report)
    return report
