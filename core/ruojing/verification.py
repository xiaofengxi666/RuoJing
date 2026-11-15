"""Frozen, read-only Web verification policy (also enforced at tool execution)."""
from .storage import FileConflictError

TOOLS = frozenset({"read_project", "list_files", "read_file", "search_files", "list_assets",
                   "check_model_delivery", "engine_validate", "engine_run", "read_runtime_errors",
                   "play_game", "review_playtest", "report_experience", "report_qa", "read_tool_output"})


def assert_revision(store, pid, expected):
    if store.game_revision(pid) != expected:
        raise FileConflictError("验证期间工程内容或模型来源已变化，请基于当前版本重新验证。")


def repair_draft(run):
    issues = [issue.get("detail", "") for task in run.get("tasks", [])
              for field in ("experience", "qa") for issue in (task.get(field) or {}).get("issues", [])]
    details = "\n".join(dict.fromkeys(item for item in issues if item)) or run.get("error", "请补齐未验证的行为。")
    return ("请按以下验证结果修复当前 Web 原型，并保留已实现的行为。修改后需要重新验证。\n"
            f"验证运行：{run['id']}\n固定版本：{run['verification']['expected_revision']}\n" + details)[:8000]
