"""Explicit native Godot diagnostics, independent of browser reports and release verification."""
import asyncio
from contextlib import closing
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..engines.godot import reviewed_forward_axes
from ..history import manifest_revision
from ..iteration import ensure_idle
from ..run_staging import _manifest
from ..runtime.rollout import RunLease
from ..storage import FileConflictError, _write_json, content_revision, safe_join
from ..verification import assert_revision

PLAN = "ruojing-playtest.json"
RUNNER = Path(__file__).resolve().parents[1] / "engines" / "scripts" / "godot_playtest.gd"
MAX_SIZE = 128 * 1024


class GodotObservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class GodotStep(BaseModel):
    step: int
    action: str
    node: str
    property: str
    before: bool | int | float | str
    after: bool | int | float | str
    start_frame: int
    end_frame: int


class GodotObservation(BaseModel):
    scope: Literal["native_logic"] = "native_logic"
    revision: str
    engine_version: str
    build_sha: str
    scenario_sha: str
    runner_sha: str
    report_sha: str
    scene: str
    fps: Literal[60] = 60
    steps: list[GodotStep]


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/world-godot.json")


def _scalar(value):
    return (type(value) is bool or type(value) is str and len(value) <= 96
            or type(value) is int and abs(value) <= 2 ** 53 - 1
            or type(value) is float and math.isfinite(value))


def _plan(store, pid):
    data, digest = store.read_game_bytes_snapshot(pid, PLAN)
    if len(data) > MAX_SIZE:
        raise ValueError("场景路线过大。")
    plan = json.loads(data)
    steps = plan.get("steps") if isinstance(plan, dict) else None
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise ValueError("需要 1 至 64 步场景路线。")
    for step in steps:
        expect = step.get("expect") if isinstance(step, dict) else None
        if not isinstance(expect, dict) or not _scalar(expect.get("equals")):
            raise ValueError("每步须显式指定可比较的标量断言。")
        node, prop = expect.get("node", "."), expect.get("property")
        if (not isinstance(prop, str) or not re.fullmatch(r"[a-zA-Z][\w]{0,63}", prop)
                or prop in {"script", "owner", "scene_file_path", "multiplayer"}
                or not isinstance(node, str) or len(node) > 160
                or node != "." and not re.fullmatch(r"[\w -]+(?:/[\w -]+)*", node)):
            raise ValueError("仅可读取主场景内明确指定的节点和公开标量属性。")
        if "key" in step and (not isinstance(step["key"], str) or not 1 <= len(step["key"]) <= 40):
            raise ValueError("键名无效。")
        if any(name in step and (type(step[name]) is not int or not low <= step[name] <= high)
               for name, low, high in (("hold_frames", 1, 180), ("wait_frames", 0, 300))):
            raise ValueError("按键时长须为 1 至 180 帧，等待时长须为 0 至 300 帧的整数。")
        if "click" in step and (not isinstance(step["click"], dict) or any(
                type(step["click"].get(k)) not in (int, float) or not -32768 <= step["click"][k] <= 32768
                for k in ("x", "y"))):
            raise ValueError("点击坐标无效。")
    return steps, digest


def _action(step):
    parts = []
    if "key" in step:
        parts.append(f'按键 {step["key"]}（按住 {max(1, min(180, int(step.get("hold_frames", 1))))} 帧）')
    if "click" in step:
        parts.append(f'点击 ({step["click"]["x"]}, {step["click"]["y"]})')
    if step.get("wait_frames"):
        parts.append(f'等待 {max(0, min(300, int(step["wait_frames"])))} 帧')
    return " → ".join(parts) or "读取状态"


def _decode(receipt, pid, revision, plan, plan_sha):
    raw = receipt["original"].encode("utf-8")
    report = json.loads(raw)
    if (receipt["project"] != pid or receipt["revision"] != revision or receipt["scenario_sha"] != plan_sha
            or receipt["runner_sha"] != content_revision(RUNNER.read_bytes())
            or receipt["report_sha"] != content_revision(raw)
            or not re.fullmatch("[0-9a-f]{64}", receipt["build_sha"])
            # Engine.get_version_info().string includes the build name, e.g. 4.7.2-stable (official).
            or not re.fullmatch(r"4\.[0-9][\w.+-]{0,63}(?: \([\w.+-]{1,32}\))?", report["engine_version"])
            or not re.fullmatch(r"(?:res://|uid://).{1,256}", report["scene"])
            or len(report["steps"]) != len(plan)):
        raise ValueError("原生场景观测不完整，或工程、运行器和原件无法核对。")
    steps, previous = [], 0
    for index, (row, item) in enumerate(zip(report["steps"], plan, strict=True), 1):
        expect = item["expect"]
        before, after = row["before"], row["after"]
        start, end = row["start_frame"], row["end_frame"]
        if (type(row["step"]) is not int or row["step"] != index or row["node"] != expect.get("node", ".")
                or row["property"] != expect["property"] or not _scalar(before) or not _scalar(after)
                or after != expect["equals"] or isinstance(after, bool) != isinstance(expect["equals"], bool)
                or type(start) is not int or type(end) is not int or not previous <= start <= end <= 20000):
            raise ValueError("场景属性、期望值或帧序列与路线不符。")
        steps.append(GodotStep(step=index, action=_action(item), node=row["node"], property=row["property"],
                               before=before, after=after, start_frame=start, end_frame=end))
        previous = end
    return GodotObservation(revision=revision, engine_version=report["engine_version"], scene=report["scene"],
                            runner_sha=receipt["runner_sha"], scenario_sha=plan_sha, report_sha=receipt["report_sha"],
                            build_sha=receipt["build_sha"], steps=steps)


def _seal(receipt):
    return content_revision(json.dumps(receipt, sort_keys=True, ensure_ascii=False, allow_nan=False).encode())


def load_native(store, pid, revision, graph):
    try:
        path = _path(store, pid)
        if not path.is_file():
            return None
        if path.stat().st_size > 4 * MAX_SIZE:
            raise ValueError("oversized receipt")
        receipt = json.loads(path.read_bytes())
        if receipt.pop("checksum") != _seal(receipt):
            raise ValueError("invalid receipt")
        result = _decode(receipt, pid, revision, *_plan(store, pid))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        graph.warnings.append("最近的 Godot 逻辑观测已过期或原件无法核对，未纳入。")
        return None
    for row in result.steps:
        label = f"{'主场景' if row.node == '.' else row.node} · {row.property}"
        action = graph.node(f"godot:step:{row.step}", "input", f"第 {row.step} 步 · {row.action}",
                            f"Godot 无头运行 · 第 {row.start_frame} 至 {row.end_frame} 帧")
        state = graph.node(f"godot:state:{row.node}:{row.property}", "state", label, "原生节点属性 · 只核对逻辑值")
        graph.link(action, state, "binding", f"{row.before} → {row.after}")
    return result


async def observe_native(services, pid, request):
    store, revision = services.storage, request.expected_revision
    if store.get_project(pid)["engine"] != "godot":
        raise ValueError("仅原生 Godot 工程支持场景逻辑观测。")
    engine = services.engines["godot"]
    if not engine.executable():
        raise ValueError("请先在设置中指定 Godot 4 程序。")
    with closing(RunLease(store.project_dir(pid) / "runtime/project")), TemporaryDirectory(prefix="rjg-") as temp:
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        try:
            plan, plan_sha = _plan(store, pid)
        except FileNotFoundError:
            raise ValueError("请先在工程根目录添加 ruojing-playtest.json 场景路线。") from None
        game, output = Path(temp) / "game", Path(temp) / "logic.json"
        game.mkdir()
        files = await asyncio.to_thread(_manifest, store.game_dir(pid), copy_to=game, reject_links=True,
                                        allow_hardlinks=False, label="Godot")
        if manifest_revision(files) != store.source_revision(pid) or files[PLAN]["hash"] != plan_sha:
            raise FileConflictError("复制场景时工程已变化。")
        runner_sha = content_revision(RUNNER.read_bytes())
        async with services.lanes.use("engine"):
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            result = await engine.validate_playable(game, reviewed_axes=reviewed_forward_axes(store.list_assets(pid)),
                                                    logic_file=output)
        if (not result.ok or result.details.get("route_check") != {"total": len(plan), "passed": len(plan)}
                or not output.is_file() or output.is_symlink() or output.stat().st_size > MAX_SIZE):
            raise ValueError("场景路线未完成或没有可核对的逻辑记录，请检查 Godot 验证日志。")
        built = await asyncio.to_thread(_manifest, game, reject_links=True, label="Godot")
        if any(built.get(name) != item for name, item in files.items()) or any(
                not name.endswith((".uid", ".import")) for name in built.keys() - files.keys()):
            raise FileConflictError("运行时场景源码发生变化，未保存观测。")
        data = output.read_bytes()
        receipt = dict(project=pid, revision=revision, runner_sha=runner_sha, scenario_sha=plan_sha,
                       build_sha=manifest_revision(built), report_sha=content_revision(data), original=data.decode("utf-8"))
        observed = _decode(receipt, pid, revision, plan, plan_sha)
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            _write_json(_path(store, pid), dict(receipt, checksum=_seal(receipt)))
        return observed
