"""The opt-in single-parameter Web pipeline. Nothing here invokes a model or writes game files."""
import asyncio
from copy import deepcopy

from .. import run_staging, web_navigation
from ..acceptance import contract_hash
from ..engines.rule_source import RULE_MODULE
from ..events import now
from ..game_production import ASSETS, DESIGN, AssetManifest, GameDesign, data_file
from ..game_tuning import FILE, read_tuning
from ..operations import OperationError
from ..production_contract import ProductionContract
from ..project_baselines import baseline_result_status, current_result, verified_replay
from ..storage import FileConflictError, safe_join
from ..tuning_impact import _sources, verify_review, verify_review_context
from ..web_rules import RULE_CONFIG, RuleSuite
from . import repair_plan
from .plan_tasks import active_tasks, new_task, unique_id
from .scheduler import check_graph


def assign_files(store, pid, roles, tasks):
    """The one implicit output belongs to an existing writer. All other outputs need an explicit claim."""
    claims = {}
    for task in tasks:
        for path in task.get("owned_files", []):
            key = store.game_file_key(pid, path)
            if claims.setdefault(key, task["role"]) != task["role"]:
                raise FileConflictError(f"调参计划需为 {path} 指定唯一责任角色，请重新分工。")
    if store.game_file_key(pid, FILE) in claims:
        return
    writers = [t for t in tasks if "write_file" in roles[t["role"]].tools and not t.get("peer_review")]
    if not writers:
        raise ValueError("调参计划需要一位可修改 tuning.json 的专家。")
    owner = next((t for t in writers if t["role"] == "web_engineer"), writers[0])
    owner.setdefault("owned_files", []).append(FILE)


def insert_gate(run):
    """Join every current branch including polish and peer reviews, before the exclusive final reviewers."""
    tasks = run["tasks"]
    finals = {run.get("final_playtest_id"), run.get("final_qa_id")}
    upstream = [t["id"] for t in tasks if not t.get("superseded") and t["id"] not in finals]
    gate = new_task(unique_id(tasks, "tuning_integration"), "producer", "调参集成校验",
                    "核对冻结契约、配表、资源和脚本，保存候选版本。", upstream)
    gate["tuning_gate"] = True
    index = next((i for i, task in enumerate(tasks) if task["id"] in finals), len(tasks))
    for task in tasks:
        if task["id"] in finals:
            task["depends_on"].append(gate["id"])
    tasks.insert(index, gate)
    run["tuning_gate_id"] = gate["id"]
    check_graph(tasks)


def _graph(tasks):
    return [deepcopy({k: t[k] for k in ("id", "role", "title", "depends_on", "owned_files", "required_artifacts",
                     "tuning_gate", "approval", "review_after", "max_stage_tokens") if k in t}) for t in tasks]


def _interfaces(root):
    """Typed file interfaces already present in the project. Do not require optional production files."""
    data = {}
    if (root / DESIGN).exists():
        design = GameDesign.model_validate_json(data_file(root, DESIGN, 32768))
        data[DESIGN] = sorted(design.tuning_ids)
    assets = None
    if (root / ASSETS).exists():
        assets = AssetManifest.model_validate_json(data_file(root, ASSETS, 32768))
        data[ASSETS] = {s.id: [s.kind, s.path, s.check_id] for s in assets.slots}
    if (root / RULE_MODULE).is_file():
        data[RULE_MODULE] = True
    if (root / RULE_CONFIG).exists():
        rules = RuleSuite.model_validate_json(data_file(root, RULE_CONFIG, 65536))
        data[RULE_CONFIG] = contract_hash(rules.model_dump())
    return data, assets


async def _bindings(services, root):
    runtime = web_navigation._runtime(services.settings)
    if not runtime:
        raise ValueError("缺少 Node.js 或 TypeScript，未核对事件和规则接口")
    files, origins = await asyncio.to_thread(_sources, root)
    result = await web_navigation._query(runtime, files, dict(impact=dict(interfacesOnly=True, origins=origins)))
    if result.get("unavailable"):
        raise ValueError(result["unavailable"])
    return result


async def draft(services, run):
    store, pid = services.storage, run["project_id"]
    root = store.game_dir(pid)
    change = run["tuning_review"]
    document, _, _ = read_tuning(store, pid)
    target = document.with_values({change["parameter"]: change["value"]})
    interfaces, _ = _interfaces(root)
    try:
        script = await _bindings(services, root)
        if script["invalid"]:
            raise ValueError("原始脚本无法完整解析，请先修复 " + "、".join(script["invalid"][:4]))
        bindings = script["bindings"]
        unavailable = ""
    except (ValueError, OSError, OperationError) as error:
        bindings, unavailable = [], str(error)[:300]
    verify_review(services, pid, change)
    owners = {path: task["role"] for task in run["tasks"] for path in task.get("owned_files", [])}
    contract = dict(version=1, run_id=run["id"], request=deepcopy(change), parameter=run["tuning_impact"]["parameter"],
                    target=change["value"], tuning={p.id: p.model_dump() for p in target.parameters},
                    owners=owners, graph=_graph(run["tasks"]), interfaces=interfaces, bindings=bindings,
                    unavailable=unavailable, acceptance_hash=contract_hash(run["acceptance"]),
                    baselines_hash=contract_hash(run["project_baselines"]), baseline_count=len(run["project_baselines"]))
    return {**contract, "digest": contract_hash(contract)}


def check_contract(run):
    contract = run.get("tuning_contract")
    if not contract or contract_hash({k: v for k, v in contract.items() if k != "digest"}) != contract["digest"]:
        raise FileConflictError("缺少有效调参契约，请重新预查并批准。")
    if (not run.get("approved_review_hash") or run["id"] != contract["run_id"] or run["tuning_review"] != contract["request"]
            or contract_hash(run["acceptance"]) != contract["acceptance_hash"]
            or contract_hash(run["project_baselines"]) != contract["baselines_hash"]
            or _graph(run["tasks"][:len(contract["graph"])]) != contract["graph"]):
        raise FileConflictError("角色、分工、验收清单或调参目标与批准的契约不一致，请重新评审。")
    return contract


def _scope(services, run):
    store, pid, rid = services.storage, run["project_id"], run["id"]
    candidate = run_staging.staged_dir(store, pid, rid)
    if not run.get("staged_candidate") or store.game_dir(pid) != candidate:
        raise FileConflictError("未处于本轮调参暂存目录。")
    with store.use_game_dir(pid, store.published_game_dir(pid)):
        if (candidate.parent / "publish.json").is_file():
            # The publication journal checks each live file against either its original or its validated bytes.
            verify_review_context(services, pid, run["tuning_review"])
        else:
            verify_review(services, pid, run["tuning_review"])
    return run_staging.revision(store, pid, rid), store.game_revision(pid, verify_content=True)


def _documents(store, pid, contract, run, issue):
    root = store.game_dir(pid)
    for task in active_tasks(run):
        for path in task.get("required_artifacts", []):
            if not safe_join(root, path).is_file():
                issue("artifact", f"缺少必要产出 {path}", path, task["role"])
    try:
        tuning, _, _ = read_tuning(store, pid)
        actual = {p.id: p.model_dump() for p in tuning.parameters}
        expected = contract["tuning"]
        if actual != expected:
            wrong = sorted(key for key in actual.keys() | expected.keys() if actual.get(key) != expected.get(key))
            issue("tuning", f"配表偏离冻结目标 {contract['parameter']['id']}={contract['target']}，"
                  "请核对值、单位、范围、步长和其他参数：" + "、".join(wrong), FILE)
    except (ValueError, OSError) as error:
        issue("tuning", "配表格式或刻度错误：" + str(error)[:400], FILE)
        return
    try:
        interfaces, assets = _interfaces(root)
        for path, expected in contract["interfaces"].items():
            if interfaces.get(path) != expected:
                issue("interface", f"{path} 的原有调参引用、素材槽或规则约定发生变化", path)
        ProductionContract(tuning=tuning, assets=assets).documents(root, None)
    except (ValueError, OSError) as error:
        issue("production", "制作文件或资源引用无效：" + str(error)[:500], ASSETS if "assets." in str(error) else DESIGN)


async def _inspect(services, run, row):
    store, pid, rid = services.storage, run["project_id"], run["id"]
    contract = check_contract(run)
    root = store.game_dir(pid)
    manifest, revision = await asyncio.to_thread(_scope, services, run)
    changed = (await asyncio.to_thread(run_staging.diff_summary, store, pid, rid))["changed"]
    row.update(manifest=manifest, revision=revision, changed=changed, contract_hash=contract["digest"])
    owners = {store.game_file_key(pid, path): role for path, role in contract["owners"].items()}

    def issue(code, detail, path="", default="web_engineer"):
        owner = owners.get(store.game_file_key(pid, path), default) if path else default
        row["issues"].append(dict(code=code, detail=detail, owner=owner, severity="major"))

    outside = [path for path in changed if store.game_file_key(pid, path) not in owners]
    if outside:
        issue("scope", "存在计划外改动，请复核文件范围：" + "、".join(outside[:10]), default="human")
    for task in active_tasks(run):
        for edit in task.get("changes", []):
            path = edit["path"]
            if owners.get(store.game_file_key(pid, path)) != task["role"]:
                issue("owner", f"{task['title']} 的写入不符合文件分工：{path}", default="human")
    _documents(store, pid, contract, run, issue)
    engine = services.engines["web"]
    if not engine.node():
        raise ValueError("本机缺少 Node.js，未执行脚本语法检查。")
    if contract["unavailable"]:
        raise ValueError(contract["unavailable"])
    result = await engine.validate(root)
    if not result.ok:
        issue("web", "Web 静态检查失败：" + result.log[:900])
    else:
        script = await _bindings(services, root)
        if script["invalid"]:
            issue("syntax", "脚本语法错误：" + "、".join(script["invalid"][:5]), script["invalid"][0])
        elif script["bindings"] != contract["bindings"]:
            first = next(item for item in contract["bindings"] + script["bindings"]
                         if item not in contract["bindings"] or item not in script["bindings"])
            issue("event", f"{first[0]} 事件或规则接口发生变化，核对 {first[2]} 和载荷字段。", first[0])
    if (manifest, revision) != await asyncio.to_thread(_scope, services, run):
        raise FileConflictError("集成校验期间候选发生变化，请重新验证。")
    check_contract(run)


async def integrate(services, run, task):
    task["started_at"] = now()
    row = dict(task_id=task["id"], round=run["recovery"]["fixes"], issues=[], changed=[])
    try:
        await _inspect(services, run, row)
        row["status"] = "failed" if row["issues"] else "passed"
    except (OSError, ValueError, OperationError) as error:
        row["status"] = "unverified"
        row["issues"].append(dict(code="unverified", severity="major", owner="human", detail=str(error)[:500]))
    row["at"] = now()
    run.setdefault("tuning_checks", []).append(row)
    if row["status"] == "passed":
        task.update(status="completed", result=f"集成校验通过，核对了 {len(row['changed'])} 个变更文件。")
    else:
        task.update(status="incomplete", termination_reason="tuning_integration",
                    error="；".join(item["detail"] for item in row["issues"][:5]))


def validated(services, run, *, evidence=True):
    store, pid = services.storage, run["project_id"]
    contract = check_contract(run)
    row = (run.get("tuning_checks") or [{}])[-1]
    if (row.get("status") != "passed" or row.get("task_id") != run.get("tuning_gate_id")
            or row.get("contract_hash") != contract["digest"]):
        raise FileConflictError("缺少本轮调参契约的集成通过记录。")
    if (row["manifest"], row["revision"]) != _scope(services, run):
        raise FileConflictError("集成后候选发生变化，请重新集成、试玩和验收。")
    if evidence:
        verified_reports(store, run, row["revision"])
    return row


def verified_reports(store, run, revision):
    """Reusable from both sides of publication, including the live delivery and world views."""
    from ..tools.playtest import verify_playtest_files

    contract = check_contract(run)
    reports = []
    if contract_hash(store.baselines.regression_items(run["project_id"])) != contract["baselines_hash"]:
        raise FileConflictError("体验锁已改变，需要重新验证。")
    for baseline in run["project_baselines"]:
        result = run.get("baseline_results", {}).get(baseline["id"], {})
        report = verified_replay(store, run, baseline, revision)
        if (not report or not report.get("ok") or result.get("contract_hash") != contract["acceptance_hash"]
                or baseline_result_status(baseline, result) != "passed"
                or result.get("integration_id") != run["tuning_gate_id"]):
            raise FileConflictError(f"体验锁「{baseline['scenario']['name']}」缺少当前集成版本的有效原始报告。")
        reports.append({**report, "report_sha": result["report_sha"]})
    if not reports:
        # No project locks: an actual current input observation is still necessary for a tuning change.
        for task in active_tasks(run):
            if task["id"] not in {run.get("final_qa_id"), run.get("final_playtest_id")}:
                continue
            for entry in (task.get("experience") or {}).get("evidence", []) or task.get("playtests", []):
                if (entry.get("ok") and entry.get("run_id") == run["id"] and entry.get("revision") == revision
                        and entry.get("contract_hash") == contract["acceptance_hash"] and entry.get("input_actions")):
                    verify_playtest_files(store, run["project_id"], entry)
                    reports.append(entry)
        if not reports:
            raise FileConflictError("没有体验锁，需由体验官或 QA 在当前候选上完成实际输入试玩。")
    return reports


def flag_conflict(services, run):
    """Evaluate conflicts even when the repair budget is exhausted or the graph is controlled."""
    run.pop("tuning_conflict", None)
    row = run["tuning_checks"][-1]
    thresholds = {tuple(item) for item in run["tuning_impact"]["threshold_checks"]}
    if not thresholds:
        return
    for baseline in run["project_baselines"]:
        result = current_result(run, baseline, row["revision"])
        if (baseline_result_status(baseline, result) != "failed"
                or result.get("integration_id") != row["task_id"]):
            continue
        report = verified_replay(services.storage, run, baseline, row["revision"])
        if report and not report.get("ok") and any(
                check.get("passed") is False and check.get("source", "state") == "state"
                and (baseline["id"], check.get("step"), check.get("path")) in thresholds
                for check in report["checks"]):
            run["tuning_conflict"] = "。拟改值跨过关联判定阈值，请复审目标与原体验锁，系统未修改断言。"
            return


def repair_request(services, run, round_no):
    """Do not hand environmental failures, ambiguous ownership or conflicting targets to a maker."""
    rows = run.get("tuning_checks")
    if not rows or rows[-1]["task_id"] != run["tuning_gate_id"] or run.get("tuning_conflict"):
        return None
    row = rows[-1]
    if row["status"] != "passed":
        if row["status"] != "failed" or any(i["owner"] == "human" for i in row["issues"]):
            return None
        return repair_plan.RepairRequest(row["issues"], None, "")
    if any(t["status"] != "completed" for t in active_tasks(run)):
        return None
    validated(services, run, evidence=False)
    for baseline in run["project_baselines"]:
        result = current_result(run, baseline, row["revision"])
        status = baseline_result_status(baseline, result)
        report = verified_replay(services.storage, run, baseline, row["revision"])
        if (status == "unverified" or not report or (status == "passed") != bool(report.get("ok"))
                or result.get("integration_id") != row["task_id"]):
            return None
    return repair_plan.repair_request(run, services.storage, "web", round_no)


def begin_repair(run, previous, followup):
    for task in run["tasks"]:
        if task["id"] in previous:
            task["superseded"] = True
    if results := run.pop("baseline_results", None):
        run["tuning_checks"][-1]["baseline_results"] = results
    for task in followup:
        if task.get("budget_phase") == "repair":
            task["owned_files"] = [path for path, owner in run["tuning_contract"]["owners"].items()
                                   if owner == task["role"]]
