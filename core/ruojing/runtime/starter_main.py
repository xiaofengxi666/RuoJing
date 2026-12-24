"""Warn a fresh Web maker once when other files changed but the loaded starter script did not."""
import json
import re

from .request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME

MAIN = "src/main.js"
WRITES = frozenset({"write_file", "edit_file", "patch_files"})
LOADS_MAIN = re.compile(r'''<script\b[^>]*\bsrc=["'](?:\./)?src/main\.js["']''', re.I)
NOTE = ("src/main.js 仍是初始移动示例，index.html 仍加载它，游戏逻辑尚未写入。"
        "下一批先用 write_file 写 src/main.js，实现开局、核心操作、结算和重开，素材和样式之后再补。"
        "进入验证阶段后将无法写入文件。")


def remember(agent):
    """Record the verified starter script digest. Called only after a ready creation preload."""
    ctx = agent.ctx
    try:
        agent.execution["starter_main"] = ctx.services.storage.game_file_digest(
            ctx.project_id, MAIN, verify_content=True)[0]
    except (OSError, ValueError):
        agent.execution.pop("starter_main", None)


def _paths(calls):
    paths = []
    for call in calls:
        if call.name not in WRITES:
            continue
        try:
            args = json.loads(call.arguments)
        except (TypeError, ValueError, RecursionError):
            continue
        if isinstance(args, dict) and isinstance(args.get("path"), str):
            paths.append(args["path"])
    return paths


def check(agent, calls):
    """Run after a committed tool batch in the build phase. Never blocks or changes tools."""
    ctx, state = agent.ctx, agent.execution
    starter = state.get("starter_main")
    if not starter:
        return False
    if (state.get("steering_seen") or ctx.budget_phase not in (None, "build")
            or ctx.verification_revision is not None or agent._has_steering(interrupt_only=False)):
        state.pop("starter_main", None)
        return False
    if state.get("mind_drafting"):
        return False
    store, pid = ctx.services.storage, ctx.project_id
    try:
        current = store.game_file_digest(pid, MAIN, verify_content=True)[0]
        entry = store.read_game_file(pid, "index.html")
    except (OSError, ValueError):
        state.pop("starter_main", None)
        return False
    if current != starter or not LOADS_MAIN.search(entry):
        # The maker replaced the script or no longer loads it. Nothing to remind.
        state.pop("starter_main", None)
        return False
    written = [path for path in _paths(calls) if path != MAIN]
    changed = {item["path"] for item in ctx.state.get("file_changes", ()) if not item.get("deleted")}
    if not written or not changed.intersection(written):
        return False
    state.pop("starter_main", None)
    agent.result.diagnostics["starter_main"] = dict(step=state["step"], written=sorted(set(written)))
    agent._history.append({"role": "user", "content": NOTE, PROVENANCE_KEY: PROVENANCE_RUNTIME})
    ctx.emit("agent.recovery", {"kind": "starter_main", "message": NOTE})
    return True
