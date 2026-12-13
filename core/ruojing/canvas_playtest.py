"""Replay a saved canvas node against the connected game's current project revision."""
import json
from contextlib import closing
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import Field

from .canvas_api import ID, Strict, _check_revision, _read, _storage
from .canvas_runtime import game_nodes, input_scenarios
from .capabilities import BROWSER_ENGINES
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .project_baselines import replay_project_baselines
from .rule_batch import BOT_FILE
from .runtime.rollout import RecoveryRequired, RunLease
from .runtime.tools import ToolContext
from .storage import FileConflictError, _write_json, content_revision
from .verification import assert_revision
from .web_rules import RULE_CONFIG, RULE_MODULE, RuleSuite, check_rules, read_rule_file

router = APIRouter(prefix="/api/projects/{pid}/canvas/playtests", tags=["canvas"])
NodeId = Annotated[str, Path(pattern=ID)]
RULE_SUITE = "playtests/rules.json"


class CanvasPlaytestIn(Strict):
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    game_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["replay", "rules"] = "replay"


def _report_path(store, pid, node_id, action):
    # Canvas IDs are case-sensitive even on case-insensitive filesystems.
    key = content_revision(node_id.encode())
    return store.project_dir(pid) / "runtime" / "canvas-playtests" / f"{key}.{action}.json"


def _controls(doc, node_id):
    game = next((e["from"] for e in (doc or {}).get("edges", []) if e["to"] == node_id), None)
    return input_scenarios(game_nodes(doc, game), game) if game else []


def _state(store, pid, node_id):
    engine = store.get_project(pid)["engine"]
    game = store.game_dir(pid)
    def report(action):
        path = _report_path(store, pid, node_id, action)
        return json.loads(path.read_text("utf-8")) if path.is_file() else None

    inputs = _controls(_read(store, pid)[0], node_id) if engine in BROWSER_ENGINES else []
    return dict(current_revision=store.game_revision(pid), items=[*store.baselines.regression_items(pid), *inputs],
                report=report("replay"), rules_report=report("rules"), replay_supported=engine in BROWSER_ENGINES,
                rules_supported=engine == "web" and (game / RULE_SUITE).is_file(),
                experience_supported=engine == "dsl" or (engine == "web" and all(
                    (game / name).is_file() for name in (RULE_MODULE, RULE_CONFIG, BOT_FILE))))


@router.get("/{node_id}")
def playtest_state(request: Request, pid: str, node_id: NodeId):
    return _state(_storage(request, pid), pid, node_id)


@router.post("/{node_id}")
async def run_canvas_playtest(request: Request, pid: str, node_id: NodeId, body: CanvasPlaytestIn):
    store = _storage(request, pid)
    doc, revision = _read(store, pid)
    _check_revision(revision, body)
    node = next((n for n in (doc or {}).get("nodes", []) if n["type"] == "playtest" and n["id"] == node_id), None)
    if node is None:
        raise HTTPException(404, "试玩验收节点不存在")
    game = next((edge["from"] for edge in doc["edges"] if edge["to"] == node_id), None)
    if game is None:
        raise HTTPException(422, "请先从游戏节点连到试玩验收")

    services = request.app.state.services
    path = _report_path(store, pid, node_id, body.action)
    try:
        if body.action == "replay":
            controls = _controls(doc, node_id)
            await replay_project_baselines(services, pid, body.game_revision, baseline_id=node["data"]["baseline_id"],
                                           report_path=path, game_node_id=game,
                                           **({"extra_items": controls} if controls else {}))
        else:
            with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
                ensure_idle(store, pid)
                assert_revision(store, pid, body.game_revision)
                suite = RuleSuite.model_validate_json(read_rule_file(store.game_dir(pid), RULE_SUITE, 65536))
                # This replay is independent of any expert task's acceptance checklist.
                ctx = ToolContext(services, pid, role="playtester", verification_revision=body.game_revision)
                result = await check_rules(ctx, suite.model_copy(update={"criterion_id": None}))
                assert_revision(store, pid, body.game_revision)
                _write_json(path, {**result, "game_node_id": game})
        return _state(store, pid, node_id)
    except (FileConflictError, LibraryConflict, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except (ValueError, OSError, OperationError) as error:
        raise HTTPException(400, str(error)) from None
