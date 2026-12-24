"""Frozen, read-only Web verification policy (also enforced at tool execution)."""
from .acceptance import contract_hash
from .storage import FileConflictError
from .web_artifact import web_build_files

TOOLS = frozenset({"read_project", "list_files", "read_file", "search_files", "goto_definition", "goto_references", "list_assets",
                   "check_model_delivery", "check_game_rules", "engine_validate", "engine_run", "read_runtime_errors",
                   "play_game", "compare_player_strategies", "review_playtest", "report_experience", "report_qa", "read_tool_output"})


def playtest_checkpoint(run):
    """Remember which final review and which contract the saved device reports belong to."""
    task_id = run.get("final_playtest_id") or run.get("final_qa_id")
    task = next((t for t in run["tasks"] if t["id"] == task_id), None)
    if not task or not run.get("acceptance"):
        return None
    reports = task.get("playtests") or (task.get("experience") or {}).get("evidence", [])
    if not reports:
        return None
    return dict(task_id=task_id, contract_hash=contract_hash(run["acceptance"]), reports=[
        {key: report[key] for key in ("id", "name", "device", "revision")} for report in reports])


def outdated_playtests(run, revision):
    checkpoint = run.get("playtest_checkpoint")
    if not checkpoint:
        return []
    same_contract = checkpoint["contract_hash"] == contract_hash(run["acceptance"])
    return [report for report in checkpoint["reports"] if report["revision"] != revision or not same_contract]


def stale_playtest_notice(reports):
    devices = {"desktop": "桌面", "mobile": "手机"}
    names = "、".join(f'{devices.get(r["device"], r["device"])}「{r["name"]}」({r["id"]})' for r in reports)
    return "以下试玩证据对应旧版本或旧验收清单：" + names


def assert_revision(store, pid, expected, *, run=None):
    revision = store.game_revision(pid, verify_content=True)
    if revision != expected:
        message = "验证期间工程内容或模型来源已变化，请基于当前版本重新验证。"
        stale = outdated_playtests(run, revision) if run else []
        if stale:
            message = f"{stale_playtest_notice(stale)}。{message}"
        raise FileConflictError(message)
    if store.get_project(pid)["engine"] == "dsl":
        return web_build_files(store, pid, expected)


def repair_draft(run):
    issues = [issue.get("detail", "") for task in run.get("tasks", [])
              for field in ("experience", "qa") for issue in (task.get(field) or {}).get("issues", [])]
    details = "\n".join(dict.fromkeys(item for item in issues if item)) or run.get("error", "请补齐未验证的行为。")
    return ("请按以下验证结果修复当前 Web 原型，并保留已实现的行为。修改后需要重新验证。\n"
            f"验证运行：{run['id']}\n固定版本：{run['verification']['expected_revision']}\n" + details)[:8000]
