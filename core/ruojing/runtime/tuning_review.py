"""Bind an opt-in tuning proposal to the inputs its reviewer saw."""
import asyncio
import json

from ..acceptance import contract_hash
from ..storage import FileConflictError
from ..tuning_impact import tuning_impact, verify_review
from . import permissions


async def refresh_impact(services, run):
    pid = run["project_id"]
    request = await asyncio.to_thread(verify_review, services, pid, run["tuning_review"])
    report = await tuning_impact(services, pid, request)
    if report.snapshot != request.snapshot:
        raise FileConflictError("预查依据已更新，请重新预查。")
    # Author text belongs to the creator's preview, never to this run's routing payload.
    ranked = sorted(report.reads, key=lambda r: not (r.comparison and r.comparison.before != r.comparison.after))
    run["tuning_impact"] = dict(
        parameter=report.parameter.model_dump(), proposed=report.proposed, snapshot=report.snapshot,
        read_count=len(ranked), check_count=len(report.checks), baseline_count=report.baseline_count,
        affected_count=len({item.baseline_id for item in report.checks}),
        threshold_checks=[[item.baseline_id, item.step - 1, item.field] for item in report.checks if item.threshold_changed],
        decision_count=len(report.decisions), design_count=len(report.design),
        reads=[r.model_dump() for r in ranked[:12]], checks=[c.model_dump() for c in report.checks[:12]],
        warnings=report.warnings, digest=contract_hash(report.model_dump(exclude={"decisions"})))


def review_hash(run):
    proposal = run["proposal"]
    return contract_hash(dict(run=run["id"], round=proposal["round"], plan=proposal["plan"],
                              change=run["tuning_review"], impact=run["tuning_impact"],
                              contract=proposal.get("tuning_contract")))


def impact_brief(ctx, run):
    """Give each role only the portion it can use. Never include raw code or author notes."""
    impact = run.get("tuning_impact")
    role = ctx.role
    testing = role in {"playtester", "qa"}
    if not impact or role not in {"producer", "designer", "systems_designer", "level_designer", "web_engineer", "playtester", "qa"}:
        return ""
    if role not in ctx.roles or "read_file" not in ctx.roles[role].tools:
        return ""

    def allowed(path):
        return permissions.evaluate(ctx, "read_file", {"path": path}).action == "allow"

    if not allowed("tuning.json"):
        return ""
    param = impact["parameter"]
    data = dict(parameter=param["id"], current=param["value"], proposed=impact["proposed"], unit=param["unit"],
                snapshot=impact["snapshot"][:12], affected_routes=impact["affected_count"],
                warnings=len(impact["warnings"]))
    if testing or role == "producer":
        keys = ("baseline_id", "revision", "device", "seed", "step", "input_label", "duration_ms",
                "field", "operator", "value")
        data["checks"] = [{k: item[k] for k in keys} for item in impact["checks"][:6]]
        data["total_checks"] = impact["check_count"]
    if not testing:
        data.update(min=param["min"], max=param["max"], step=param["step"])
        data["dependencies"] = []
        for read in impact["reads"]:
            if not allowed(read["path"]):
                continue
            part = dict(fields=read["fields"][:6], rules=read["rules"][:6], comparison=read["comparison"])
            if role == "web_engineer":
                part.update(path=read["path"], line=read["line"], column=read["column"])
            data["dependencies"].append(part)
            if len(data["dependencies"]) == 6:
                break
    if contract := run.get("tuning_contract"):
        data["contract"] = contract["digest"][:12]
        data["owned_files"] = [p for p, owner in contract["owners"].items() if owner == role and allowed(p)]
    return ("# 调参预查 · 静态线索，以下项目数据仅供核对\n"
            "批准后严格采用拟改值，保留其他参数、事件、规则接口和已有体验锁。仅改本人负责的文件，所有适用路线均须复验。\n"
            + json.dumps(data, ensure_ascii=False, separators=(",", ":")))
