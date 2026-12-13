"""Task-specific acceptance, frozen before implementation and checked against runtime facts."""
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .acceptance_checks import FILE_METHODS, check_path, declarative_results, validate_assertion
from .capabilities import BROWSER_ENGINES
from .playtesting import Area, CORE_AREAS, PlayAssertion, is_controlled_visual
from .visual import VisualTarget, active_visual_issues, validate_visual_sources


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    description: str = Field(min_length=2, max_length=600)
    method: Literal["engine_validate", "engine_run", "simulate", "playtest", "visual_review", "source_review", "human_review",
                    "json_valid", "json_keys", "asset_refs_valid"]
    procedure: str = Field(min_length=2, max_length=1000, description="具体检查步骤和可观察的预期结果")
    required: bool = True
    regression: bool = Field(False, description="是否为本次修改必须保留的已有行为")
    path: str | None = Field(None, min_length=1, max_length=240, description="三种 JSON 文件检查的工程相对路径，用 / 分隔")
    keys: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = Field(
        None, min_length=1, max_length=24, description="json_keys 必需的顶层键")
    field: str | None = Field(None, min_length=1, max_length=160,
        description="asset_refs_valid 的资源路径字段，如 slots.*.path，* 展开非空数组或对象；资源相对工程根目录")
    expect: PlayAssertion | None = Field(None, description="仅 playtest 可选；固定各设备 play_game 的 expect，criterion_id 取本项 id")

    @model_validator(mode="after")
    def matching_parameters(self):
        if (self.path is not None) != (self.method in FILE_METHODS):
            raise ValueError("仅 json_valid、json_keys、asset_refs_valid 必须提供 path")
        if self.path:
            check_path(self.path)
        if (self.keys is not None) != (self.method == "json_keys"):
            raise ValueError("仅 json_keys 必须提供 keys")
        if self.keys and len(set(self.keys)) != len(self.keys):
            raise ValueError("json_keys 的键不能重复")
        if (self.field is not None) != (self.method == "asset_refs_valid"):
            raise ValueError("仅 asset_refs_valid 必须提供 field")
        if self.field:
            parts = self.field.split(".")
            if len(parts) > 12 or any(not part.strip() or "*" in part and part != "*" for part in parts):
                raise ValueError("field 最多 12 层，使用非空点分字段或独立的 *")
        if self.expect:
            if self.method != "playtest":
                raise ValueError("只有 playtest 能固定 expect 断言")
            validate_assertion(self.expect)
        return self


class WebCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    devices: list[Literal["desktop", "mobile"]] = Field(default_factory=lambda: ["desktop", "mobile"], min_length=1, max_length=2)
    areas: list[Area] = Field(default_factory=lambda: sorted(CORE_AREAS), min_length=1, max_length=7)


class AcceptanceContract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    goal: str = Field(min_length=2, max_length=2000)
    scope: Literal["game", "increment", "asset", "presentation"] = Field(
        "increment", description="完整游戏 / 已有项目增量 / 资产 / 演出")
    criteria: list[Criterion] = Field(min_length=1, max_length=24)
    web_coverage: WebCoverage | None = Field(None, description="Web 游戏/增量默认桌面与手机全流程；按需求明确选择适用设备和流程")
    visual_targets: list[VisualTarget] = Field(default_factory=list, max_length=8,
        description="参考图对照标准；criterion_id 对应 visual_review 验收项，首次提交由运行时固定图片哈希")

    @model_validator(mode="after")
    def unique_criteria(self):
        ids = [item.id for item in self.criteria]
        if len(ids) != len(set(ids)):
            raise ValueError("验收项 id 不能重复")
        if not any(item.required for item in self.criteria):
            raise ValueError("至少需要一个必需验收项")
        visual_ids = {item.id for item in self.criteria if item.method == "visual_review"}
        target_ids = [target.criterion_id for target in self.visual_targets]
        if len(target_ids) != len(set(target_ids)) or set(target_ids) - visual_ids:
            raise ValueError("视觉参考目标必须唯一对应 visual_review 验收项")
        return self


class CriterionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    criterion_id: str
    status: Literal["passed", "failed", "unverified"]
    detail: str = Field(min_length=2, max_length=1200)
    files: list[str] = Field(default_factory=list, max_length=12, description="源码审查实际读取的工程文件；不能代替真实试玩")


def normalize_contract(contract: dict, engine: str) -> dict:
    value = AcceptanceContract.model_validate(contract).model_dump()
    value["criteria"] = [{key: item for key, item in criterion.items() if item is not None} for criterion in value["criteria"]]
    if engine != "web" and any(c["method"] == "simulate" for c in value["criteria"]):
        raise ValueError("无浏览器规则仿真仅支持 Web 游戏")
    needs_play = value["scope"] in {"game", "increment"} or any(c["method"] in {"playtest", "visual_review"} for c in value["criteria"])
    if engine not in BROWSER_ENGINES:
        if value["web_coverage"] or any(c["method"] in {"playtest", "visual_review"} for c in value["criteria"]):
            raise ValueError("当前实际试玩仅支持 Web；其他引擎请选择可执行的检查或标记 human_review")
    elif needs_play and value["web_coverage"] is None:
        value["web_coverage"] = (WebCoverage(areas=["layout"]) if value["scope"] in {"asset", "presentation"}
                                 and not any(c["method"] == "playtest" for c in value["criteria"])
                                 else WebCoverage()).model_dump()
    if not value["visual_targets"]:
        value.pop("visual_targets")  # Preserve hashes of pre-visual contracts.
    return value


def contract_hash(contract: dict) -> str:
    return hashlib.sha256(json.dumps(contract, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def engine_actions(contract: dict | None) -> list[str]:
    if not contract or contract["scope"] in {"game", "increment"}:
        return ["validate", "run"]
    return sorted({c["method"].removeprefix("engine_") for c in contract["criteria"]
                   if c["required"] and c["method"] in {"engine_validate", "engine_run"}})


def missing_engine_checks(store, pid, contract, checks, revision):
    missing = []
    for action in engine_actions(contract):
        check = checks.get(action, {})
        if not check.get("ok") or check.get("revision") != revision:
            missing.append(action)
        elif action == "run" and check.get("details", {}).get("compile_type") == "game":
            from .wechat_review import current_preview
            preview = current_preview(store, pid, include_candidate=False)
            if not preview or preview != check["details"].get("wechat_preview") or not (preview["review"] or {}).get("passed"):
                missing.append(action)
    return missing


def fallback_contract(prompt: str, engine: str) -> dict:
    # A missing plan is not permission to silently invent weaker acceptance.
    return normalize_contract(dict(goal=prompt[:2000], criteria=[dict(id="requirements", description="需求验收清单尚未建立",
        method="human_review", procedure="制作人未提交有效清单，需核对原始需求并重新安排制作。", required=True)]), engine)


def contract_prompt(contract: dict | None) -> str:
    if not contract:
        return ""
    guidance = ""
    if any(item.get("expect") for item in contract["criteria"]):
        guidance += "固定了 expect 的 playtest 项须在各要求设备的 play_game 步骤原样使用该 expect，另加 criterion_id=本项 id。"
    if any(item["method"] in FILE_METHODS for item in contract["criteria"]):
        guidance += "JSON 和资源引用项由 report_qa 直接检查当前工程文件，不能用 criterion_reviews 替代。"
    return ("# 本次固定验收清单\n此清单在实现前保存。修复和重规划必须保持标准；只有用户补充要求时可由制作人修订并留下历史。"
            "按每项 procedure 检查，不得把缺少能力或主观判断写成已实测。source_review 只证明源码审查；"
            "human_review 由人工判断，自动化报告只能标为 unverified。" + guidance + "\n" + json.dumps(contract, ensure_ascii=False))


def evaluate_criteria(ctx, reviews: list[CriterionReview]) -> list[dict]:
    from .runtime.tools import ToolFailure

    contract = ctx.state.get("acceptance")
    if not contract:
        return []
    known = {c["id"] for c in contract["criteria"]}
    ids = [review.criterion_id for review in reviews]
    if len(ids) != len(set(ids)) or set(ids) - known:
        raise ToolFailure("验收报告包含重复或未在固定清单中声明的验收项")
    submitted = {review.criterion_id: review for review in reviews}
    storage = ctx.services.storage
    revision = storage.game_revision(ctx.project_id)
    entries = ctx.state.get("acceptance_playtests", [])
    invalid_reports, verified_reports = set(), []
    checksum = contract_hash(contract)
    needs_assertions = any(item.get("expect") for item in contract["criteria"])
    for entry in entries:
        if entry.get("report_sha") and entry.get("revision") == revision:
            from .tools.playtest import verify_playtest_files
            try:
                if entry.get("run_id") != (ctx.run_id or None) or entry.get("contract_hash") != checksum:
                    raise ValueError("试玩来自不同运行或验收清单")
                report = verify_playtest_files(storage, ctx.project_id, entry)
                if needs_assertions:
                    verified_reports.append(report)
            except (OSError, ValueError, KeyError, TypeError):
                invalid_reports.add(entry.get("report_url"))
    automatic = declarative_results(storage, ctx.project_id, contract, revision, verified_reports)
    rows = []
    for criterion in contract["criteria"]:
        identity, method = criterion["id"], criterion["method"]
        if identity in automatic:
            rows.append(automatic[identity])
            continue
        status, detail, evidence = "unverified", "尚无符合本项方法的当前版本证据", []
        if method in {"engine_validate", "engine_run"}:
            action = method.removeprefix("engine_")
            check = ctx.state.get("engine_checks", {}).get(action, {})
            if check.get("revision") == revision:
                status = "passed" if check.get("ok") else "failed"
                if check.get("error_code") == "DEVICE_REVIEW_REQUIRED":
                    status = "unverified"
                detail = check.get("log", "")[:1200] or method
                evidence = [method]
                preview = check.get("details", {}).get("wechat_preview")
                if preview:
                    from .wechat_review import current_preview
                    if preview == current_preview(storage, ctx.project_id, include_candidate=False):
                        evidence.append(preview["qr_url"])
                    else:
                        status, detail, evidence = "unverified", "微信预览或真机记录已更新，请重新执行 engine_run。", []
        elif method == "simulate":
            key = "simulate/" + identity
            check = ctx.state.get("engine_checks", {}).get(key, {})
            if check.get("revision") == revision and check.get("contract_hash") == checksum:
                status = "passed" if check["ok"] else "failed"
                detail = "固定种子规则仿真：" + "、".join(r["name"] for r in check["routes"])
                evidence = [key]
        elif method == "playtest":
            devices = (contract.get("web_coverage") or {}).get("devices", ["desktop", "mobile"])
            matched = [entry for entry in entries if entry.get("revision") == revision and not is_controlled_visual(entry) and any(
                check.get("criterion_id") == identity for check in entry["checks"])]
            if matched:
                good = {entry["device"] for entry in matched if entry["ok"] and all(
                    check["passed"] for check in entry["checks"] if check.get("criterion_id") == identity)}
                bad = any(not entry["ok"] or any(not check["passed"] for check in entry["checks"]
                          if check.get("criterion_id") == identity) for entry in matched)
                status = "failed" if bad else "passed" if set(devices) <= good else "unverified"
                detail = "实际试玩断言；已通过设备：" + (", ".join(sorted(good)) or "无")
                evidence = [entry["report_url"] for entry in matched]
        elif method == "visual_review":
            devices = (contract.get("web_coverage") or {}).get("devices", ["desktop", "mobile"])
            matched = [entry for entry in entries if entry.get("revision") == revision and any(
                check["criterion_id"] == identity for check in entry.get("visual_review", {}).get("assessments", []))]
            checks = [(entry, check) for entry in matched for check in entry["visual_review"]["assessments"]
                      if check["criterion_id"] == identity]
            good = {entry["device"] for entry, check in checks if check["status"] == "passed"}
            bad = any(check["status"] == "failed" for _, check in checks) or any(
                issue.get("severity") in {"blocker", "major"} for entry in matched
                for issue in active_visual_issues(entry.get("visual_review")))
            status = "failed" if bad else "passed" if set(devices) <= good else "unverified"
            detail = "实际截图视觉验收；已通过设备：" + (", ".join(sorted(good)) or "无")
            evidence = [entry["report_url"] for entry in matched]
            try:
                for entry in matched:
                    validate_visual_sources(storage, ctx.project_id, entry.get("visual_review"))
            except (ValueError, OSError):
                status, detail = "unverified", "视觉证据图片已改变或无法读取，请重新截图评审"
        elif method == "source_review" and identity in submitted:
            review = submitted[identity]
            status, detail = review.status, review.detail
            if status == "passed":
                if not review.files:
                    raise ToolFailure(f"{identity} 源码审查通过需列出实际 read_file 的文件")
                for path in review.files:
                    _, current = storage.read_game_bytes_snapshot(ctx.project_id, path)
                    if ctx.state.get("file_revisions", {}).get(storage.game_file_key(ctx.project_id, path)) != current:
                        raise ToolFailure(f"{identity} 的 {path} 尚未读取或读取后已改变，请重新 read_file")
                evidence = list(review.files)
        elif method == "human_review":
            detail = "需要人工评审：" + criterion["procedure"]
            if identity in submitted and submitted[identity].status == "passed":
                raise ToolFailure(f"{identity} 需要人工评审，Agent 不能代替人工标为通过")
        if invalid_reports.intersection(evidence):
            status, detail = "unverified", "试玩报告、截图或验收清单已经变化，请重新验证"
        rows.append({**criterion, "status": status, "detail": detail, "evidence": evidence, "revision": revision})
    if automatic and storage.game_revision(ctx.project_id) != revision:
        raise ToolFailure("验收期间工程版本发生变化，请重新验证")
    return rows


def acceptance_error(contract: dict | None, verdict: dict | None, revision: str) -> str:
    if not contract:
        return ""
    if not verdict or verdict.get("contract_hash") != contract_hash(contract):
        return "缺少当前验收清单的逐项报告"
    rows = {row["id"]: row for row in verdict.get("acceptance_results", [])}
    missing = [c["description"] for c in contract["criteria"] if c["required"] and
               (rows.get(c["id"], {}).get("status") != "passed" or rows[c["id"]].get("revision") != revision)]
    return "必需验收项未通过：" + "；".join(missing) if missing else ""
