"""Explicit native Godot diagnostics, independent of browser reports and release verification."""
import asyncio
from contextlib import closing
from dataclasses import dataclass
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
MAX_ALTERNATIVES = 2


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


class GodotRoute(BaseModel):
    revision: str
    engine_version: str
    build_sha: str
    scenario_sha: str
    runner_sha: str
    report_sha: str
    scene: str
    fps: Literal[60] = 60
    steps: list[GodotStep]


class GodotAlternative(GodotRoute):
    name: str
    comparable_steps: int
    first_difference: int | None


class GodotObservation(GodotRoute):
    scope: Literal["native_logic"] = "native_logic"
    alternatives: list[GodotAlternative] = Field(default_factory=list)


@dataclass(frozen=True)
class _Route:
    name: str
    steps: list[dict]
    digest: str
    replacement: bytes | None = None


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/world-godot.json")


def _scalar(value):
    return (type(value) is bool or type(value) is str and len(value) <= 96
            or type(value) is int and abs(value) <= 2 ** 53 - 1
            or type(value) is float and math.isfinite(value))


def _routes(store, pid):
    data, digest = store.read_game_bytes_snapshot(pid, PLAN)
    if len(data) > MAX_SIZE:
        raise ValueError("场景路线过大。")
    plan = json.loads(data)
    steps = plan.get("steps") if isinstance(plan, dict) else None
    _validate_steps(steps)
    routes = [_Route("主路线", steps, digest)]
    alternatives = plan.get("alternatives", [])
    if not isinstance(alternatives, list) or len(alternatives) > MAX_ALTERNATIVES:
        raise ValueError("最多可添加两条 Godot 对照路线。")
    for item in alternatives:
        if not isinstance(item, dict) or set(item) != {"name", "steps"}:
            raise ValueError("对照路线须包含 name 和 steps。")
        name = item["name"]
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or not name.isprintable()
                or any(r.name == name.strip() for r in routes)):
            raise ValueError("路线名称应为不重复的 1 至 48 个可见字符。")
        _validate_steps(item["steps"])
        payload = json.dumps({"steps": item["steps"]}, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()
        if len(payload) > MAX_SIZE:
            raise ValueError("场景路线过大。")
        routes.append(_Route(name.strip(), item["steps"], content_revision(payload), payload))
    return routes


def _validate_steps(steps):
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


def _action(step):
    parts = []
    if "key" in step:
        parts.append(f'按键 {step["key"]}（按住 {max(1, min(180, int(step.get("hold_frames", 1))))} 帧）')
    if "click" in step:
        parts.append(f'点击 ({step["click"]["x"]}, {step["click"]["y"]})')
    if step.get("wait_frames"):
        parts.append(f'等待 {max(0, min(300, int(step["wait_frames"])))} 帧')
    return " → ".join(parts) or "读取状态"


def _decode(receipt, pid, revision, route):
    plan, plan_sha = route.steps, route.digest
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
    return GodotRoute(revision=revision, engine_version=report["engine_version"], scene=report["scene"],
                      runner_sha=receipt["runner_sha"], scenario_sha=plan_sha, report_sha=receipt["report_sha"],
                      build_sha=receipt["build_sha"], steps=steps)


def _comparison(primary: GodotRoute, other: GodotRoute, name: str) -> GodotAlternative:
    if (primary.scene, primary.engine_version) != (other.scene, other.engine_version):
        raise ValueError("对照路线必须使用同一场景和 Godot 版本。")
    comparable = 0
    first = None
    for left, right in zip(primary.steps, other.steps):
        if (left.node, left.property) != (right.node, right.property):
            continue
        comparable += 1
        if first is None and (left.after != right.after or isinstance(left.after, bool) != isinstance(right.after, bool)):
            first = left.step
    return GodotAlternative(**other.model_dump(), name=name, comparable_steps=comparable, first_difference=first)


def _observation(receipt, pid, revision, routes):
    primary = _decode(receipt, pid, revision, routes[0])
    records = receipt.get("alternatives", [])
    if not isinstance(records, list) or len(records) != len(routes) - 1:
        raise ValueError("Godot 对照路线记录不完整。")
    alternatives = [_comparison(primary, _decode(record, pid, revision, route), route.name)
                    for route, record in zip(routes[1:], records, strict=True)]
    return GodotObservation(**primary.model_dump(), alternatives=alternatives)


def _seal(receipt):
    return content_revision(json.dumps(receipt, sort_keys=True, ensure_ascii=False, allow_nan=False).encode())


def load_native(store, pid, revision, graph):
    try:
        path = _path(store, pid)
        if not path.is_file():
            return None
        if path.stat().st_size > 4 * MAX_SIZE * (MAX_ALTERNATIVES + 1):
            raise ValueError("oversized receipt")
        receipt = json.loads(path.read_bytes())
        if receipt.pop("checksum") != _seal(receipt):
            raise ValueError("invalid receipt")
        result = _observation(receipt, pid, revision, _routes(store, pid))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        graph.warnings.append("最近的 Godot 逻辑观测已过期或原件无法核对，未纳入。")
        return None
    _add_steps(graph, result, "godot:step", "")
    for index, route in enumerate(result.alternatives, 1):
        _add_steps(graph, route, f"godot:alt:{index}:step", f"{route.name} · ")
    return result


def _add_steps(graph, route, prefix, label_prefix):
    for row in route.steps:
        label = f"{'主场景' if row.node == '.' else row.node} · {row.property}"
        action = graph.node(f"{prefix}:{row.step}", "input", f"{label_prefix}第 {row.step} 步 · {row.action}",
                            f"Godot 无头运行 · 第 {row.start_frame} 至 {row.end_frame} 帧")
        state = graph.node(f"godot:state:{row.node}:{row.property}", "state", label, "原生节点属性 · 只核对逻辑值")
        graph.link(action, state, "binding", f"{row.before} → {row.after}")


async def observe_native(services, pid, request):
    store, revision = services.storage, request.expected_revision
    if store.get_project(pid)["engine"] != "godot":
        raise ValueError("仅原生 Godot 工程支持场景逻辑观测。")
    engine = services.engines["godot"]
    if not engine.executable():
        raise ValueError("请先在设置中指定 Godot 4 程序。")
    with closing(RunLease(store.project_dir(pid) / "runtime/project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        try:
            routes = _routes(store, pid)
        except FileNotFoundError:
            raise ValueError("请先在工程根目录添加 ruojing-playtest.json 场景路线。") from None
        records = []
        for route in routes:
            records.append(await _run_route(services, pid, revision, route, routes[0].digest))
        receipt = records[0]
        if len(records) > 1:
            receipt["alternatives"] = records[1:]
        observed = _observation(receipt, pid, revision, routes)
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            _write_json(_path(store, pid), dict(receipt, checksum=_seal(receipt)))
        return observed


async def _run_route(services, pid, revision, route, source_sha):
    """Run one route in a fresh project, never modifying the authored plan."""
    store, engine = services.storage, services.engines["godot"]
    with TemporaryDirectory(prefix="rjg-") as temp:
        game, output = Path(temp) / "game", Path(temp) / "logic.json"
        game.mkdir()
        files = await asyncio.to_thread(_manifest, store.game_dir(pid), copy_to=game, reject_links=True,
                                        allow_hardlinks=False, label="Godot")
        if manifest_revision(files) != store.source_revision(pid) or files.get(PLAN, {}).get("hash") != source_sha:
            raise FileConflictError("复制场景时工程已变化。")
        if route.replacement is not None:
            (game / PLAN).write_bytes(route.replacement)
            files[PLAN] = {"hash": route.digest}
        runner_sha = content_revision(RUNNER.read_bytes())
        async with services.lanes.use("engine"):
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            result = await engine.validate_playable(game, reviewed_axes=reviewed_forward_axes(store.list_assets(pid)),
                                                    logic_file=output)
        if (not result.ok or result.details.get("route_check") != {"total": len(route.steps), "passed": len(route.steps)}
                or not output.is_file() or output.is_symlink() or output.stat().st_size > MAX_SIZE):
            raise ValueError(f"「{route.name}」未完成或没有可核对的逻辑记录，请检查 Godot 验证日志。")
        built = await asyncio.to_thread(_manifest, game, reject_links=True, label="Godot")
        if any(built.get(name) != item for name, item in files.items()) or any(
                not name.endswith((".uid", ".import")) for name in built.keys() - files.keys()):
            raise FileConflictError("运行时场景源码发生变化，未保存观测。")
        data = output.read_bytes()
        return dict(project=pid, revision=revision, runner_sha=runner_sha, scenario_sha=route.digest,
                    build_sha=manifest_revision(built), report_sha=content_revision(data), original=data.decode("utf-8"))
