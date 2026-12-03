"""Runtime-owned evidence for a complete Web game made in one agent session."""
import re

from ..acceptance import contract_hash, normalize_contract
from ..game_production import production_results
from ..playtesting import CORE_AREAS, is_controlled_visual, scenario_key
from ..visual import active_visual_issues
from .workflows import is_model_asset_request, is_presentation_request


GAME_GENRE = re.compile(r"游戏|平台跳跃|跑酷|塔防|三消|视觉小说|打砖块|贪吃蛇|俄罗斯方块|射击|卡牌战|解谜|"
                        r"\b(?:game|platformer|shooter|puzzle|tower defense|visual novel|runner)\b")


def game_contract(project, run, storage=None):
    if (project["engine"] != "web" or run["mode"] != "agent" or run.get("creation_stage") in {"prototype", "refine"}
            or run.get("workflow") == "custom" or run.get("character_stage")
            or run.get("validation_brief") or run.get("iteration_feedback")):
        return None
    prompt = run["prompt"]
    request = re.split(r"[。；;\n]", prompt.strip().casefold(), maxsplit=1)[0]
    request = re.sub(r"^(?:(?:请|麻烦|帮我|给我|为我|please\b)\s*)+", "", request)
    if storage is not None and re.fullmatch(r"(?:继续(?:制作|完成|上次的游戏)?|重试|重新验收|continue|retry)[！!？?\s]*", request):
        previous = storage.run_index.latest_delivery(project["id"])
        if previous:
            prior = storage.find_run(previous["id"], include_events=False)
            if prior.get("agent_game_gate"):
                return prior["acceptance"]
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
    # A project can retain its deliver stage on later, narrowly scoped turns.
    if not creates_game and re.search(
        r"^(?:只[需改做]|仅|修改|修复|修正|调整|优化|添加|增加|把|将|给.{0,24}(?:加|改|做一张)|"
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
        dict(id="gameplay", method="playtest", description="桌面和手机均走通核心玩法",
             procedure="分别用 desktop 键鼠和 mobile 触控调用 play_game，在最终版本实际走过开始、操作、进展、"
                       "结局或里程碑、重开。给每个阶段加对应 area 的 expect。至少一条 controls 或 progress 断言"
                       "放在直接输入的步骤上，核对玩家操作改变的状态。保留局内截图。")]), "web")


def device_evidence(device, entries):
    """Use recorded input steps and browser observations, including several routes per device."""
    routes = [e for e in entries if e["device"] == device and not is_controlled_visual(e)
              and e["scenario"].get("entry", "index.html") == "index.html"]
    if not routes:
        return f"{device} 缺少当前版本的玩法试玩"
    inputs = {"touch"} if device == "mobile" else {"key", "click"}
    areas = set()
    observed_input = False
    for entry in routes:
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


def verify_agent_delivery(storage, run, tasks, *, legacy_contract=None):
    """Build the same history/preview verdicts as QA using the maker's archived tool results."""
    from ..tools.playtest import verify_playtest_files

    contract = run["acceptance"] if legacy_contract is None else legacy_contract
    revision = storage.game_revision(run["project_id"])
    checksum = contract_hash(run["acceptance"]) if run.get("acceptance") else None
    if not tasks:
        return "incomplete", "缺少制作任务和最终版本的验收证据"
    checks, latest = {}, {}
    problems, issues = [], []
    for task in tasks:
        checks.update(task.get("engine_checks", {}))
        for entry in task.get("playtests", []):
            if entry.get("revision") == revision and entry.get("run_id") == run["id"] and entry.get("contract_hash") == checksum:
                latest[scenario_key(entry.get("scenario"))] = entry
                problems.extend(f'{entry["device"]} 自检未通过：{check["label"]}' for check in entry.get("checks", [])
                                if check.get("source") == "self_test" and not check["passed"])
                issues.extend(issue for issue in active_visual_issues(entry.get("visual_review"))
                              if issue.get("severity") in {"blocker", "major"})
    records = list(latest.values())
    verified = []
    for entry in records:
        try:
            verified.append(verify_playtest_files(storage, run["project_id"], entry))
        except (KeyError, OSError, TypeError, ValueError) as exc:
            problems.append(f"{entry['device']} 试玩证据失效：{exc}")
            continue
    if not problems:
        problems.extend(error for device in contract["web_coverage"]["devices"]
                        if (error := device_evidence(device, records)))
    problems.extend(issue["detail"] for issue in issues)
    rows = []
    for criterion in contract["criteria"]:
        action = criterion["method"].removeprefix("engine_")
        if action == "playtest":
            detail = "；".join(problems)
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
            evidence = [criterion["method"]] if not detail else []
        rows.append({**criterion, "revision": revision, "status": "unverified" if detail else "passed",
                     "detail": detail or criterion["description"], "evidence": evidence})
    gameplay_detail = rows[-1]["detail"]
    if legacy_contract is None and (production := run.get("game_production")):
        quality = production_results(storage.game_dir(run["project_id"]), production, verified, revision)
        run["quality_results"] = quality
        rows.extend(quality)
    missing = [row["detail"] for row in rows if row["status"] != "passed"]
    summary = "；".join(missing) or "最终版本的工程检查和桌面、手机试玩均已通过"
    final = tasks[-1]
    run.update(final_qa_id=final["id"], final_playtest_id=final["id"])
    final["qa"] = dict(kind="runtime", passed=not missing, summary=summary, revision=revision,
                       contract_hash=checksum, checks=checks, issues=issues, acceptance_results=rows)
    final["experience"] = dict(kind="runtime", passed=not problems, summary=gameplay_detail, revision=revision,
                               contract_hash=checksum, evidence=records, evidence_ids=[e["id"] for e in records],
                               issues=issues, suggestions=[], unverified=problems)
    return ("incomplete", summary) if missing else ("completed", "")
