"""Runtime-owned evidence for a complete Web game made in one agent session."""
import json
import re

from ..acceptance import contract_hash, normalize_contract
from ..acceptance_checks import declarative_results
from ..game_production import device_rubrics, gameplay_frames, production_results
from ..llm import ToolCall
from ..playtesting import CORE_AREAS, is_controlled_visual, scenario_key
from ..playtest_evidence import effective_attempts, engine_status, timing_confirmed, verified_attempts
from ..quality_routes import comparison_problem, observed_choice, route_specs
from ..visual import active_visual_issues
from . import goal_review, rule_evidence
from .review_findings import collect_findings, observed_failure
from .workflows import is_model_asset_request, is_presentation_request


GAME_GENRE = re.compile(r"游戏|平台跳跃|跑酷|塔防|三消|视觉小说|打砖块|贪吃蛇|俄罗斯方块|射击|卡牌战|解谜|"
                        r"\b(?:game|platformer|shooter|puzzle|tower defense|visual novel|runner)\b")
GAMEPLAY_PROCEDURE = ("分别用 desktop 键鼠和 mobile 触控调用 play_game，在最终版本实际走过开始、操作、进展、"
                      "结局或里程碑、重开。给每个阶段加对应 area 的 expect。至少一条 controls 或 progress 断言"
                      "放在直接输入的步骤上，核对玩家操作改变的状态。保留局内截图。")


def _game_request(prompt):
    request = re.split(r"[。；;\n]", prompt.strip().casefold(), maxsplit=1)[0]
    return re.sub(r"^(?:(?:请|麻烦|帮我|给我|为我|please\b)\s*)+", "", request)


def continues_game(prompt):
    return bool(re.fullmatch(r"(?:继续(?:制作|完成|上次的游戏)?|重试|重新验收|continue|retry)[！!？?\s]*",
                             _game_request(prompt)))


def game_contract(project, run, storage=None):
    if (run.get("computer_use") or project["engine"] != "web" or run["mode"] != "agent" or run.get("creation_stage") in {"prototype", "refine"}
            or run.get("workflow") == "custom" or run.get("character_stage")
            or run.get("validation_brief") or run.get("iteration_feedback")):
        return None
    prompt = run["prompt"]
    from .maker_scope import NON_GAME, NO_PLAY, local_request
    if NON_GAME.search(prompt.strip()) or NO_PLAY.search(prompt):
        return None
    if storage is not None and continues_game(prompt):
        previous = storage.run_index.latest_delivery(project["id"])
        if previous:
            prior = storage.find_run(previous["id"], include_events=False)
            if prior.get("agent_game_gate"):
                return prior["acceptance"]
    request = _game_request(prompt)
    clauses = re.split(r"[，,]", request)
    objective = clauses[0]
    convert = r"^[把将].+?(?:制作|开发|改编|打造|实现|做|制|改|变)成"
    # "把这个创意做成，一款塔防" puts the target in the next clause; read it as one phrase.
    if len(clauses) > 1 and re.match(convert + r"\s*$", objective):
        objective += clauses[1]
    fresh = (project.get("source") == "created" and run.get("admission_sequence", 1) == 1
             and not project.get("example_id") and not project.get("template_source"))
    # "把X做成塔防游戏" creates a game when the converted-to noun phrase ends in a genre.
    conversion = re.match(convert, objective)
    creates_game = fresh and conversion and re.search(
        rf"(?:{GAME_GENRE.pattern})(?:游戏)?[\s。.!！]*$", objective[conversion.end():])
    if fresh and not creates_game and run.get("creation_stage") == "deliver" and request.startswith(("把", "将")):
        from ..skeletons import named_remix
        creates_game = named_remix(request, project.get("dimension", "2d"))
    # A project can retain its deliver stage on later, narrowly scoped turns.
    if not creates_game and not re.search(r"完整游戏|新游戏|一款", request) and local_request(prompt):
        return None
    if not creates_game and re.search(
        r"^(?:只[需改做把将]|仅|只?(?:修改|修复|修正|调整|优化|添加|增加)|把|将|给.{0,24}(?:加|改|做一张)|"
        r"为.{0,24}(?:添加|修复)|换|fix\b|change\b|update\b|adjust\b|add\b|replace\b)", request
    ):
        return None
    genre = GAME_GENRE.search(request)
    if (is_presentation_request(objective) and not genre or is_model_asset_request(request)
            or re.search(r"(?:素材|头像|图标|海报|背景图|立绘|音效|配乐|文档|策划案|说明书|脚本文件|官网|展示页|查看器|"
                         r"\b(?:gdd|readme|logo|icon|asset|poster|soundtrack|viewer|web\s*site|landing page)\b)"
                         r"(?:[。.,！!\s]*$|\s+for\b)", objective)):
        return None
    if not genre and not (fresh and run.get("creation_stage") == "deliver"
                          and not re.search(r"文档|文件|脚本|演示|展示|网页|页面|网站|应用|组件|\b(?:app|website|page|file|script)\b", objective)):
        return None
    if not fresh and not re.search(r"完整.{0,16}(?:游戏|玩法)|新游戏|(?:做|创作|开发)一款|new game|full game", request):
        return None
    return normalize_contract(dict(goal=prompt.strip()[:2000], scope="game", criteria=[
        dict(id="validate", method="engine_validate", description="最终工程校验通过", procedure="调用 engine_validate。"),
        dict(id="run", method="engine_run", description="最终工程实际运行通过", procedure="调用 engine_run。"),
        dict(id="gameplay", method="playtest", description="桌面和手机均走通核心玩法", procedure=GAMEPLAY_PROCEDURE)]), "web")


def device_evidence(device, entries):
    """Use recorded input steps and browser observations, including several routes per device."""
    routes = [e for e in effective_attempts(entries) if e["device"] == device and not is_controlled_visual(e)
              and e["scenario"].get("entry", "index.html") == "index.html"]
    if not routes:
        return f"{device} 缺少当前版本的玩法试玩"
    inputs = {"touch"} if device == "mobile" else {"key", "click"}
    areas = set()
    observed_input = False
    for entry in routes:
        if entry["ok"] and not timing_confirmed(entry):
            return f"{device} {entry['name']} 输入或截图复测时序未确认，请按原路线补测"
        if not entry["ok"] or not entry["screenshots"]:
            return f"{device} 试玩失败或缺少截图：{entry['name']}"
        actions = entry["scenario"]["steps"]
        for check in entry["checks"]:
            if not check.get("passed") or check.get("operator") in {None, "unchanged"}:
                continue
            areas.add(check["area"])
            index = check.get("step")
            if (check["area"] in {"controls", "progress"} and type(index) is int and 0 <= index < len(actions)
                    and actions[index]["action"] in inputs.intersection(entry["input_actions"])
                    and check.get("actual") != check.get("previous")):
                observed_input = True
    if missing := CORE_AREAS - areas:
        return f"{device} 缺少玩法断言：" + ", ".join(sorted(missing))
    if not observed_input:
        return f"{device} 缺少真实输入引起的玩法状态变化"
    return ""


def route_findings(routes, records, requirement=None):
    """Compare observations from the exact saved scenarios, one complete run per branch."""
    values, problems, _ = assess_routes(routes, records, requirement or {})
    return values, problems


def assess_routes(routes, records, requirement):
    by_scenario = {}
    for entry in effective_attempts(records):
        key = scenario_key(entry["scenario"])
        if key not in by_scenario or by_scenario[key].get("ok"):
            by_scenario[key] = entry
    matched = {name: by_scenario.get(scenario_key(scenario.model_dump())) for name, scenario in routes.items()}
    observations, problems, failed = {}, [], False
    for name, scenario in routes.items():
        entry = matched[name]
        if not entry:
            problems.append(f"{name} 缺少该路线当前版本的试玩报告")
            continue
        if problem := device_evidence(scenario.device, [entry]):
            failure = next((c for c in entry["checks"] if not c["passed"]), None)
            if failure:
                failed = True
                problem += (f"；步骤 {failure.get('step')} {failure.get('label')}，{failure.get('path')} "
                            f"预期 {failure.get('operator')} {failure.get('value')!r}，实测 {failure.get('actual')!r}")
                if touch := failure.get("touch_retarget"):
                    problem += f"；按下 #{touch['pressed']} 后 click 命中 #{touch['clicked']}。{touch['advice']}"
            elif entry.get("errors"):
                problem += "；" + str(entry["errors"][0])[:400]
            problems.append(f"{name}：{problem}")
        value, problem = observed_choice(entry, requirement, name.rsplit("-", 1)[1], scenario=scenario)
        if problem:
            failed = failed or value is not None
            problems.append(f"{name}：{problem}")
        else:
            observations[name] = value
    for device in dict.fromkeys(s.device for s in routes.values()):
        branches = (f"{device}-A", f"{device}-B")
        if all(b in observations for b in branches):
            values = [observations[b] for b in branches]
            pair = [matched[name] for name in branches]
            if problem := comparison_problem(device, values, requirement, records=pair):
                failed = True
                problems.append(problem)
    return observations, problems, failed


async def review_delivery_frames(agent, *, quality_results=()):
    """Review verified gameplay, with one bounded GameMind retake for missing feedback."""
    from .mind_review import feedback_retake, only_visual_evidence_missing
    from .route_verification import _feedback
    from .starter_regression import replay_issue, review_outcomes

    ctx = agent.ctx
    if "review_playtest" not in agent._call_scope():
        return
    storage = ctx.services.storage
    revision = storage.game_revision(ctx.project_id)
    checks = ctx.state.get("engine_checks", {})
    if not all(checks.get(name, {}).get("ok") and checks[name].get("revision") == revision for name in ("validate", "run")):
        return
    checksum = contract_hash(ctx.state["acceptance"])
    latest, reports, invalid = verified_attempts(storage, ctx.project_id, (
        row for row in ctx.state.get("playtests", {}).values()
        if row.get("revision") == revision and row.get("run_id") == ctx.run_id and row.get("contract_hash") == checksum))
    devices = ctx.state["acceptance"]["web_coverage"]["devices"]
    if invalid or any(device_evidence(device, latest) for device in devices):
        return
    playable = [report for report in reports if report.get("ok") and report.get("entry") == "index.html"
                and not report.get("standalone") and not is_controlled_visual(report) and any(gameplay_frames(report))]
    scored = device_rubrics(playable)
    attempts = agent.execution.setdefault("delivery_visual_attempts", [])
    prior = len(attempts)
    witness = agent.execution.get("starter_walk", {}).get("replay")
    if witness and (issue := replay_issue(ctx, revision, witness)):
        _feedback(agent, issue)
        return
    policy = ctx.state.get("game_production") or {}
    mind = agent.execution.get("mind_opening") and not agent.execution.get("steering_seen")
    retake = (mind and policy.get("game_mind") and not witness and not policy.get("choice_routes")
              and not policy.get("autonomous") and only_visual_evidence_missing(quality_results, revision)
              and not any(issue.get("severity") in {"major", "blocker"} for item in reports
                          for issue in active_visual_issues(item.get("visual_review"))))
    selected, contrasts = [], {}
    for device in devices:
        if agent._has_steering(interrupt_only=False) or storage.game_revision(ctx.project_id) != revision:
            return
        rubric = scored.get(device)
        options = [item for item in playable if item["device"] == device]
        if rubric and retake and rubric["feedback"]["score"] is None:
            if candidate := feedback_retake(options, attempts):
                report, pair = candidate
                selected.append(report)
                contrasts[report["id"]] = pair
            continue
        if rubric and (not witness or rubric["feedback"]["score"] is not None
                       or any(item["score"] == 0 for item in rubric.values())):
            continue
        if witness:
            report = await review_outcomes(agent, revision, options, witness)
            if not report:
                if not agent._has_steering(interrupt_only=False) and storage.game_revision(ctx.project_id) == revision:
                    _feedback(agent, f"{device} 缺少胜负对照，未自动送审。用 play_game 在同一页通关、重开、复走原死局，"
                              "拍下核心推箱前后和两种结局，核心推箱标 purpose=core。不要重审只有胜利的截图。")
                return
        else:
            report = max(options, key=lambda item: len(item["steps"]), default=None)
        if not report or report["id"] in attempts:
            continue
        selected.append(report)
    draft = mind and agent.execution.get("mind_draft_done") and policy.get("game_mind_draft")
    # Regular GameMind can also repair a failed build before paying for a
    # review. Only defer for the exact revision it just played automatically.
    assisted = mind and policy.get("game_mind") and agent.execution.get("mind_attempted") == revision
    if selected and (draft or assisted):
        from .mind_draft import defer_review
        if defer_review(agent, revision, quality_results):
            return
    from . import review_budget
    forecast = None
    if (mind and policy.get("game_mind") and not contrasts and not witness
            and not ctx.polish_candidate and not ctx.review_runtime):
        forecast = review_budget.begin(agent, revision, checksum, selected)
    for report in selected:
        if agent._has_steering(interrupt_only=False) or storage.game_revision(ctx.project_id) != revision:
            break
        device = report["device"]
        identity = report["id"]
        key = "delivery-visual:" + identity
        args = dict(evidence_id=identity, focus=f"复核 {device} 最终局内画面：主体、风格、操作反馈、布局与素材。")
        if pair := contrasts.get(identity):
            args["focus"] += (f"同版新增结果对照 {pair[0]}、{pair[1]}。请独立评价本次全部五项，"
                              "核实操作前后、不同结果和结算文字，画面无法证明的项仍填 null。")
        if draft:
            args["focus"] += ("指出行动前的判断线索、主体在实拍中能辨认的特征、近景与次景的尺度关系。"
                              "按时间追踪反馈落点和对象接替过程。缺少中间帧时标明未知，不能用结果正确推断转场正确。")
        if report.get("canvas_scale"):
            args["focus"] += "实测画布横纵缩放不等，请看主体是否变形，考虑绘制补偿和有意造型。"
        if report.get("turn_trade"):
            args["focus"] += ("对照操作前图和连拍，检查玩家出手前能看见哪些代价和收益，"
                              "奖励出现时能否辨认对应的对象。无法从截图判断的部分请注明。")
        if first := report.get("first_choice"):
            left, right = first["frames"]
            args["focus"] += (f"对照首局与重开后不同首步的结果图 {left} 和 {right}。"
                              "分别指出画面中能读到的后果和下一步线索。取帧时机可能不同，看不清的部分保留未知。")
        if report.get("result_warning"):
            args["focus"] += "核对结算截图的回合和数字有无错位或未填值。只有截图确认时才作为可见缺陷。"
        if (report.get("scene_reading") or {}).get("kind") == "fixed_labels":
            args["focus"] += "两处标记位置近似不动而数字已递进。若场景有对象接替，留意反馈是否落到了新对象上。"
        elif report.get("scene_reading"):
            args["focus"] += ("实测有递进数值与按钮共用底栏。请先忽略底栏，分别指出画面内可比较的对象、"
                              "各自信息及所在位置。若仅能从底栏读出，在构图评价中写明缺口与具体改法。")
        ok, output = await agent._call(ToolCall(key, "review_playtest", json.dumps(args, ensure_ascii=False)), key)
        review_budget.observe(agent, forecast, report, ok)
        attempts.append(identity)
        agent.result.artifacts.extend(item for item in output.artifacts if item not in agent.result.artifacts)
        agent._checkpoint()
    return len(attempts) > prior


def verify_session_delivery(ctx, run, *, results=None, candidate=None, play_repair=None):
    run["retired_playtests"] = ctx.state.get("retired_playtests", ())
    task = dict(id=ctx.task_id, diagnostics=dict(play_repair=play_repair), engine_checks=ctx.state.get("engine_checks", {}),
                playtests=list(ctx.state.get("playtests", {}).values()))
    delivery = verify_agent_delivery(ctx.services.storage, run, [task])
    if candidate is not None:
        candidate.update(evidence=task["experience"]["evidence_ids"], findings=task["qa"].get("findings", [])[:12])
    if results is not None:
        results.extend(task.get("qa", {}).get("acceptance_results", ()))
    if ctx.state.get("agent_goal_loop") and delivery[0] == "completed":
        ctx.state["goal_facts"] = goal_review.facts(task)
    return delivery


def verify_agent_delivery(storage, run, tasks, *, legacy_contract=None):
    """Build the same history/preview verdicts as QA using the maker's archived tool results."""
    contract = run["acceptance"] if legacy_contract is None else legacy_contract
    revision = storage.game_revision(run["project_id"])
    checksum = contract_hash(run["acceptance"]) if run.get("acceptance") else None
    if not tasks:
        return "incomplete", "缺少制作任务和最终版本的验收证据"
    checks, attempts = {}, []
    problems, issues = [], []
    for task in tasks:
        checks.update(task.get("engine_checks", {}))
        for entry in task.get("playtests", []):
            if entry.get("id") in run.get("retired_playtests", ()):
                continue
            if entry.get("revision") == revision and entry.get("run_id") == run["id"] and entry.get("contract_hash") == checksum:
                attempts.append(entry)
                problems.extend(f'{entry["device"]} 自检未通过：{check["label"]}' for check in entry.get("checks", [])
                                if check.get("source") == "self_test" and not check["passed"])
                issues.extend(issue for issue in active_visual_issues(entry.get("visual_review"))
                              if issue.get("severity") in {"blocker", "major"})
    records, verified, invalid = verified_attempts(storage, run["project_id"], attempts)
    problems.extend(invalid)
    for task in tasks:
        if repair := (task.get("diagnostics") or {}).get("play_repair"):
            from .play_repair import replay_problem
            if issue := replay_problem(repair, run["id"], checksum, verified):
                problems.append(issue)
    choice_values = {}
    choice_failed = False
    policy = run.get("game_production") or {}
    autonomous = policy.get("autonomous")
    failures = []
    if autonomous:
        failures = [f'P0 {detail} [{report["id"]}]' for report in verified if (detail := observed_failure(report))]
        problems.extend(failures)
        issues = [dict(item, detail=f'{"P0" if item["severity"] == "blocker" else "P1"} '
                       f'{item["detail"]} [{entry["id"]}/{item["frame"]}]')
                  for entry in verified if not is_controlled_visual(entry) and not entry.get("standalone")
                  for item in active_visual_issues(entry.get("visual_review"))
                  if item.get("severity") in {"blocker", "major"} and item.get("frame") and item.get("kind") == "defect"]
    if requirement := policy.get("choice_routes"):
        try:
            routes = route_specs(storage.game_dir(run["project_id"]), requirement, requirement["seed"])
            choice_values, defects, choice_failed = assess_routes(routes, verified, requirement)
            problems.extend(defects)
        except (OSError, ValueError) as exc:
            problems.append(str(exc))
    elif not problems:
        routes = [row for row in records if not row["scenario"].get("standalone")] if autonomous else records
        problems.extend(error for device in contract["web_coverage"]["devices"]
                        if (error := device_evidence(device, routes)))
    problems.extend(issue["detail"] for issue in issues)
    automatic = declarative_results(storage, run["project_id"], contract, revision, verified)
    rows = []
    for criterion in contract["criteria"]:
        if criterion["id"] in automatic:
            rows.append(automatic[criterion["id"]])
            continue
        action = criterion["method"].removeprefix("engine_")
        failed = False
        if action == "playtest":
            detail = "；".join(problems)
            failed = bool(autonomous and (failures or issues))
            evidence = [entry["report_url"] for entry in records]
        elif action == "simulate":
            key = "simulate/" + criterion["id"]
            check = checks.get(key, {})
            valid = check.get("ok") and check.get("revision") == revision and check.get("contract_hash") == checksum
            detail = "" if valid else "缺少当前清单和工程版本的成功仿真记录"
            evidence = [key] if valid else []
        else:
            check = checks.get(action, {})
            detail = "" if check.get("ok") and check.get("revision") == revision else f"缺少最终版本 engine_{action} 通过记录"
            if autonomous and check.get("revision") == revision and check.get("ok") is False:
                failed = engine_status(action, check) == "failed"
                detail = f'engine_{action} {str(check.get("log") or check.get("error_code") or "未通过")[:480]}'
            evidence = [criterion["method"]] if not detail else []
        rows.append({**criterion, "revision": revision, "status": "failed" if failed else "unverified" if detail else "passed",
                     "detail": detail or criterion["description"], "evidence": evidence})
        if action == "playtest" and requirement:
            rows[-1].update(choice_values=choice_values, choice_relation=requirement.get("relation", "different"))
            if choice_failed:
                rows[-1]["status"] = "failed"
    rules = rule_evidence.results(run, verified, revision) if legacy_contract is None else []
    play_errors = [row["detail"] for row in rows if row.get("expect") and row["required"] and row["status"] != "passed"]
    play_errors.extend(row["detail"] for row in rules if row["status"] != "passed")
    rows.extend(rules)
    gameplay_detail = "；".join(problems + play_errors) or next((row["detail"] for row in rows if row["method"] == "playtest"), "")
    if legacy_contract is None and (production := run.get("game_production")):
        quality = production_results(storage.game_dir(run["project_id"]), production, verified, revision)
        run["quality_results"] = quality
        rows.extend(quality)
    missing = []
    for row in rows:
        if row.get("required", True) and row["status"] != "passed":
            label = ("实测未通过：" if row["status"] == "failed" else "未验证：") if autonomous else ""
            missing.append(label + row["detail"])
    if problems and not any(row["method"] == "playtest" and row["detail"] == "；".join(problems) for row in rows):
        missing.append("；".join(problems))
    if storage.game_revision(run["project_id"]) != revision:
        missing.append("验收期间工程版本发生变化，请重新验证")
    if autonomous and run.get("maker_plan"):
        # The live session computes its verdict before the candidate can be
        # marked complete. Publishing a saved run requires that confirmation.
        from .candidate_review import completed_candidate
        if not completed_candidate(storage, run, tasks[-1], revision, records):
            missing.append("当前版本与验收要求缺少已通过的候选版本记录")
    summary = "；".join(missing) or "最终版本的工程检查和桌面、手机试玩均已通过"
    final = tasks[-1]
    run.update(final_qa_id=final["id"], final_playtest_id=final["id"])
    final["qa"] = dict(kind="runtime", passed=not missing, summary=summary, revision=revision,
                       contract_hash=checksum, checks=checks, issues=issues, acceptance_results=rows)
    if rules:
        final["qa"]["rule_evidence_version"] = 1
    final["experience"] = dict(kind="runtime", passed=not (problems or play_errors), summary=gameplay_detail, revision=revision,
                               contract_hash=checksum, evidence=records, evidence_ids=[e["id"] for e in records],
                               issues=issues, suggestions=[], unverified=problems + play_errors)
    if autonomous:
        routes = [entry for entry in verified if entry.get("entry") == "index.html"
                  and not entry.get("standalone") and not is_controlled_visual(entry)]
        findings = collect_findings(checks, routes, invalid, revision, run=run, storage=storage)
        for device in contract["web_coverage"]["devices"]:
            if not any(row["device"] == device and not row["ok"] for row in routes):
                if missing_play := device_evidence(device, routes):
                    findings.add("target", "unverified", missing_play)
        for row in rules:
            if row["status"] == "unverified":
                findings.add("target", "unverified", row["detail"])
        for row in rows:
            if row["id"].startswith("production_") and row["status"] != "passed":
                findings.add(row["id"], "P0" if row["status"] == "failed" else "unverified", row["detail"][:400])
        final["qa"]["findings"] = findings.ordered()
        final["experience"]["suggestions"] = list(dict.fromkeys(
            f["detail"] for f in final["qa"]["findings"] if f["level"] == "P2"))
    if goal_review.enabled(run):
        review = (final.get("diagnostics") or {}).get("goal_review") or {}
        if review:
            final["qa"]["goal_review"] = dict(review)
        if not missing and not goal_review.approved(final):
            summary = goal_review.BLOCKERS.get(review.get("stop_reason"), "缺少当前目标、工程版本与试玩证据对应的独立验收通过记录")
            final["qa"].update(passed=False, summary=summary)
            return "incomplete", summary
    return ("incomplete", summary) if missing else ("completed", "")
