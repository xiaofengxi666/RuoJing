"""Read-only checks against a project's current files and final delivery evidence."""
from typing import Literal

from pydantic import BaseModel

from .acceptance import WebCoverage, contract_hash, missing_engine_checks
from .art_comparison import style_concerns
from .capabilities import BROWSER_ENGINES
from .delivery import delivery_snapshot
from .engines.capabilities import verification_label
from .iteration import feedback_items
from .level_transfer import transfer_plan
from .operations import error_category
from .playtest_polish import design_observations
from .playtest_regression import device_coverage
from .playtesting import PlayScenario, is_controlled_visual
from .project_baselines import baseline_result_status, current_result
from .run_status import TERMINAL
from .visual import active_visual_issues


class HealthCheck(BaseModel):
    id: str
    title: str
    status: Literal["passed", "failed", "unverified", "stale", "not_applicable"]
    source: str
    detail: str
    next_step: str


class GameHealthReport(BaseModel):
    current_revision: str
    checked_revision: str | None
    run_id: str | None
    state: Literal["unverified", "checking", "passed", "failed", "incomplete", "stale"]
    reason: str
    goal: str | None
    checks: list[HealthCheck]


AREAS = {"start": "开始", "controls": "操控", "progress": "目标进展", "ending": "结算",
         "restart": "重开", "layout": "布局", "feedback": "反馈"}
DEVICES = {"desktop": "桌面", "mobile": "手机"}


def _check(identity, title, status, source, detail, followup=""):
    return HealthCheck(id=identity, title=title, status=status, source=source, detail=detail[:1200],
                       next_step=followup if status not in {"passed", "not_applicable"} else "")


def _files(store, pid, engine, delivery):
    files = store.revision_files(pid, authoring_only=True)
    if not files:
        return _check("files", "工程文件", "unverified", "当前工程", "尚未找到工程源文件。", "先创建或导入游戏工程，再复验入口。")
    if engine == "web" and "index.html" not in files:
        return _check("files", "网页入口", "failed", "当前工程", "根目录缺少 index.html。", "恢复网页入口并检查资源路径，随后校验并运行。")
    if delivery.get("build_issue"):
        return _check("files", "DSL 网页产物", "unverified", "网页生成记录", delivery["build_issue"], "先生成当前工程的网页版本，再复验。")
    detail = f"找到 {len(files)} 个源文件。" + ("已找到 index.html。" if engine == "web" else "")
    return _check("files", "工程文件", "passed", "当前工程", detail + "文件存在不代表可运行。")


def _engine_checks(store, pid, revision, checks, stale):
    missing = missing_engine_checks(store, pid, None, checks, revision)
    for action, title in (("validate", "工程校验"), ("run", "引擎运行检查")):
        check = checks.get(action, {})
        source = "engine_" + action
        if stale or check and check.get("revision") != revision:
            status, detail = "stale", "原检查对应旧版本，不能沿用。"
        elif not check:
            status, detail = "unverified", "没有当前版本的检查记录。"
        elif action not in missing:
            scope = check.get("details", {}).get("verification")
            status, detail = "passed", verification_label(scope) if scope else "本次引擎检查通过，仅限所执行的检查。"
        elif (check.get("ok") or check.get("error_code") in {"DEVICE_REVIEW_REQUIRED", "BROWSER_MISSING"}
              or error_category(check.get("error_code")) in {"configuration", "unsupported", "permission", "cancelled"}):
            status, detail = "unverified", "运行环境或真机记录尚待核实。" if check.get("ok") else check.get("log") or "缺少检查条件。"
        else:
            status, detail = "failed", check.get("log") or "引擎检查未通过，请查看运行中的检查记录。"
        yield _check(action, title, status, source, detail, f"核对运行条件，在当前版本重新执行 {source} 并记录结果。")


def _verified_reports(store, pid, run, revision, checksum, entries):
    from .tools.playtest import verify_playtest_files

    reports, invalid = [], set()
    for entry in entries:
        if (entry.get("revision") != revision or entry.get("run_id") != run["id"]
                or entry.get("contract_hash") != checksum):
            invalid.add(entry.get("device"))
            continue
        try:
            report = verify_playtest_files(store, pid, entry)
            if not report.get("report_url") or report["report_url"] != entry.get("report_url"):
                raise ValueError("报告来源不一致")
            reports.append(report)
        except (KeyError, OSError, TypeError, ValueError):
            invalid.add(entry.get("device"))
    return reports, invalid


def _browser_checks(engine, contract, reports, invalid, stale):
    if engine not in BROWSER_ENGINES:
        yield _check("browser", "浏览器试玩与截图评审", "not_applicable", "引擎范围", "当前引擎请在目标设备或编辑器中复验。")
        return
    coverage = WebCoverage.model_validate((contract or {}).get("web_coverage") or {})
    for device in dict.fromkeys(coverage.devices):
        entries = [entry for entry in reports if entry["device"] == device]
        playable = [entry for entry in entries if not is_controlled_visual(entry)]
        areas, has_input, reviewed = device_coverage(entries, device)
        missing = [AREAS[area] for area in coverage.areas if area not in areas]
        if not has_input:
            missing.insert(0, "触屏输入" if device == "mobile" else "键鼠输入")
        source = "、".join(entry["id"] for entry in entries) or "最终试玩报告"
        faults = [entry["name"] for entry in playable if not entry["ok"]]
        reviewed = reviewed and any(entry.get("screenshots") and entry.get("visual_review") for entry in entries)
        issues = [issue["detail"] for entry in entries for issue in active_visual_issues(entry.get("visual_review"))
                  if issue["severity"] in {"major", "blocker"}]
        if stale or device in invalid:
            play_status = visual_status = "stale" if stale else "unverified"
            play_detail = visual_detail = "旧版记录需复验。" if stale else "报告、原图、运行或清单无法核实，不能沿用。"
        else:
            play_status = "failed" if faults else "unverified" if missing else "passed"
            play_detail = ("未通过：" + "、".join(faults) if faults else "待补：" + "、".join(missing) if missing
                           else "已记录输入和断言：" + "、".join(AREAS[area] for area in coverage.areas))
            visual_status = "failed" if issues else "passed" if reviewed else "unverified"
            visual_detail = "；".join(issues) or ("已核对原图及截图评审记录，不代表审美认可。" if reviewed else "缺少对应设备的截图评审。")
        label = DEVICES[device]
        yield _check("play_" + device, label + "试玩", play_status, source, play_detail, f"在{label}端复走实际输入，记录预期状态及反例。")
        yield _check("visual_" + device, label + "截图评审", visual_status, source, visual_detail, f"复拍{label}端首屏和密集画面，核对目标、反馈和遮挡。")


def _acceptance_checks(contract, qa, revision, reports, invalid):
    criteria = {item["id"]: item for item in (contract or {}).get("criteria", [])}
    results = {row["id"]: row for row in qa.get("acceptance_results", [])}
    urls = {report["report_url"] for report in reports}
    for identity, item in {**criteria, **results}.items():
        method = item["method"]
        if method in {"engine_run", "engine_validate"}:
            continue
        status, detail = item.get("status", "unverified"), item.get("detail") or "尚未提交本项证据。"
        if identity in results and item.get("revision") != revision:
            status, detail = "stale", "本项证据不属于当前版本。"
        elif method == "human_review":
            status, detail = "unverified", "此项需人工确认。"
        elif method in {"playtest", "visual_review"} and (invalid or not item.get("evidence") or not set(item["evidence"]) <= urls):
            status, detail = "unverified", "未能核对本项的原始试玩证据。"
        elif identity.startswith("production_") and invalid:
            status, detail = "unverified", "成品检查所依赖的试玩证据需重新核实。"
        yield _check("criterion_" + identity, item["description"], status, "验收项 · " + identity, detail,
                     item.get("procedure") or "按成品检查条件复走同一场景，附上本版证据。")


def _findings(run, revision, qa, experience):
    seen = set()
    for source, report in (("体验官", experience), ("QA", qa)):
        for issue in report.get("issues", []):
            detail = issue["detail"]
            if detail in seen or any(detail.startswith(f"验收项 {row['id']}：") for row in qa.get("acceptance_results", [])):
                continue
            seen.add(detail)
            status = "unverified" if issue.get("owner") == "human" else "failed"
            yield _check(f"issue_{len(seen)}", "报告发现", status, source, detail,
                         "按报告中的前态和输入复现，记录预期、实际结果与相邻合法操作。")
    for baseline in run.get("project_baselines", []):
        result = current_result(run, baseline, revision)
        status = baseline_result_status(baseline, result)
        if status != "passed":
            yield _check("baseline_" + baseline["id"], "项目回归 · " + baseline["scenario"]["name"], status,
                         result.get("evidence_id") or baseline["id"], result.get("detail") or "尚无本轮当前版本的重放证据。",
                         "使用项目已固定的回归路线重放，核对失败步骤与原断言。")


def _design_checks(policy, reports):
    rhythm_labels = {"unchanged_inputs": "未观察到状态变化", "state_loop": "反复回到同一状态",
                     "repeated_inputs": "输入模式重复，状态仍在变化"}
    layers = {"character": "角色", "ui": "界面", "vfx": "特效"}
    seen = set()
    for report in reports:
        if (not report.get("ok") or report.get("evidence_scope") or is_controlled_visual(report)
                or report.get("device") not in DEVICES or report.get("id") in seen):
            continue
        identity = report["id"]
        seen.add(identity)
        device = DEVICES[report["device"]]
        if (policy.get("decision_probe") or {}).get("level_transfer"):
            try:
                plan = transfer_plan(PlayScenario.model_validate(report.get("scenario")), report)
            except (KeyError, ValueError, TypeError):
                plan = None
            if plan and all(pattern == "identical" for pattern in plan["patterns"]):
                yield _check("strategy_" + identity, device + " · 跨关卡策略", "unverified", identity,
                             f"正式通关路线的 {len(plan['gates']) + 1} 关用了相同操作和时长。是否符合设计还需确认。",
                             "若希望逐关换策略，调整中段的地形或目标，用旧操作和新解分别复验，不要封死合理多解。")
        if not policy.get("playtest_polish"):
            continue
        rhythm, delayed = design_observations(report)
        segments = []
        if rhythm:
            for item in [rhythm, *rhythm.get("other_segments", [])]:
                label = rhythm_labels.get(item["kind"])
                if item.get("scope") == "board":
                    label = "棋盘循环，操作计数在变，不能判定回合没有代价"
                if label:
                    segments.append(f"步骤 {item['step']} 至 {item['end_step']} 共 {item['actions']} 次输入，{label}。")
        if segments:
            yield _check("rhythm_" + identity, device + " · 操作节奏", "unverified", identity,
                         "".join(segments) + "这不是趣味评分。",
                         "请首次玩家复走该片段，区分主动练习、无效操作与重复劳动，核对是否需要更早反馈或新的取舍。")
        if delayed:
            yield _check("response_" + identity, device + " · 操作响应", "unverified", identity,
                         f"步骤 {delayed['step']} 的断言状态在 {delayed['response_ms']} ms 后变化，不等于显示延迟。",
                         "核对按下瞬间是否有确认、判定时是否有局部反馈；复用同一路线和断言复测。")
        if drift := style_concerns(report):
            concerns = [f"{layers[key]}（{'、'.join(frames)}）" for key, frames in drift.items()]
            yield _check("style_" + identity, device + " · 美术一致性", "unverified", identity,
                         "局内评审标记了与场景风格可能不协调的部分：" + "、".join(concerns) + "。",
                         "在原画面核对轮廓、材质和光色。保留用于辨认目标或危险的对比，修改后同帧复评。")


def _human_check(store, pid, revision, pending):
    feedback = [item for item in feedback_items(store, pid) if item.get("project_id") == pid
                and item.get("revision") == revision and item.get("confirmed")]
    if feedback:
        assisted = sum(item.get("understanding") == "with_help" for item in feedback)
        detail = f"同一内容版本有 {len(feedback)} 条已确认的试玩记录，其中 {assisted} 条需要提示后才理解。记录条数不代表玩家人数。"
        followup = "查看真人试玩记录，对照无提示与有提示的行为，保留与假设不符的反馈。"
    else:
        detail = "还没有当前版本的真人试玩记录。"
        followup = "邀请首次玩家无提示体验首分钟，分开记录实际行为、原话与推测。"
    return _check("human", "真人体验", "unverified", "人工复核", detail + ("；".join(pending) or "趣味、舒适度与长期体验不能由工具代判。"), followup)


def game_health(store, pid):
    engine = store.get_project(pid)["engine"]
    delivery, run = delivery_snapshot(store, pid)
    revision, stale = delivery["current_revision"], delivery["state"] == "stale"
    current = bool(run and not stale and run["status"] in TERMINAL and delivery.get("checked_revision") == revision)
    tasks = {task["id"]: task for task in run.get("tasks", []) if not task.get("superseded")} if current else {}
    contract = delivery["acceptance"] if current else None
    checksum = contract_hash(contract) if contract else None
    qa_task = tasks.get(run.get("final_qa_id"), {}) if current else {}
    qa = qa_task.get("qa") or {}
    if qa.get("contract_hash") != checksum or qa.get("revision", revision) != revision:
        qa = {}
    experience = (tasks.get(run.get("final_playtest_id"), {}).get("experience") or {}) if current else {}
    if experience.get("revision") != revision or experience.get("contract_hash") != checksum:
        experience = {}
    entries = experience.get("evidence") or qa_task.get("playtests", [])
    reports, invalid = _verified_reports(store, pid, run, revision, checksum, entries)
    checks = [_files(store, pid, engine, delivery)]
    checks.extend(_engine_checks(store, pid, revision, qa.get("checks", {}), stale))
    checks.extend(_browser_checks(engine, contract, reports, invalid, stale))
    if current:
        checks.extend(_acceptance_checks(contract, qa, revision, reports, invalid))
        checks.extend(_findings(run, revision, qa, {} if invalid else experience))
        checks.extend(_design_checks(run.get("game_production") or {}, reports))
    checks.append(_human_check(store, pid, revision, [] if invalid else experience.get("unverified", [])))
    latest = store.run_index.latest_delivery(pid) or {}
    if (store.game_revision(pid) != revision or latest.get("id") != delivery["run_id"]
            or run and latest.get("status") != run["status"]):
        raise ValueError("体检期间版本或运行已变化，请重新体检。")
    state, reason = delivery["state"], delivery["reason"]
    if invalid and state == "passed":
        state, reason = "incomplete", "原交付曾通过，但体检无法核对全部试玩原件，请重新验证。"
    return GameHealthReport(current_revision=revision, checked_revision=delivery.get("checked_revision"),
                            run_id=delivery["run_id"], state=state, reason=reason,
                            goal=(contract or {}).get("goal"), checks=checks)
