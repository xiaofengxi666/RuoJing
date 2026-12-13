"""Replay the project's declared native route before replacing a GLB slot."""
import asyncio
import json
import re
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import asset_delivery, asset_lineage, godot_staging
from .engines.godot import reviewed_forward_axes
from .history_api import storage
from .iteration import ensure_idle
from .modeling.clip_merge import replace_clip
from .preview import ordinary_file
from .runtime.rollout import RunLease
from .storage import FileConflictError, _atomic_write, _write_json, content_revision, new_id, safe_join

router = APIRouter(prefix="/api/projects/{pid}/godot-slots", tags=["godot"])
LIBRARY = Path(__file__).with_name("game_assets")


class TrySlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    slot: str | None = Field(None, min_length=1, max_length=80)
    asset_id: str | None = Field(None, max_length=100)
    capture: bool = False
    record: bool = False


class RepairSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_id: str = Field(pattern=r"^slot_[a-f0-9]{12}$")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def model_slots(store, pid):
    if store.get_project(pid)["engine"] != "godot":
        return {}
    plan = safe_join(store.game_dir(pid), "ruojing-playtest.json")
    if not plan.is_file():
        return {}
    route = json.loads(plan.read_text("utf-8"))
    if not isinstance(route, dict):
        raise ValueError("试玩路线需要 JSON 对象")
    slots = route.get("model_slots", {})
    if not isinstance(slots, dict) or len(slots) > 32:
        raise ValueError("试玩路线最多支持 32 个模型槽位")
    steps = route.get("steps")
    if slots and (not isinstance(steps, list) or not all(isinstance(step, dict) for step in steps)):
        raise ValueError("模型槽位需要有效的试玩步骤")
    for key, slot in slots.items():
        if (not 0 < len(key) <= 80 or not isinstance(slot, dict)
                or not isinstance(slot.get("node"), str) or not slot["node"]
                or not isinstance(slot.get("label", key), str)):
            raise ValueError("无效的模型槽位")
        target = slot.get("target")
        if (not isinstance(target, str) or not target.startswith("assets/") or not target.endswith(".glb")
                or "\\" in target or any(part in {"", ".", ".."} for part in target.split("/"))):
            raise ValueError("槽位必须指向工程 assets 里的现有 GLB")
        ordinary_file(store.game_dir(pid), target)
        if not any(step.get("model_slot") == key for step in steps):
            raise ValueError(f"试玩路线没有检查槽位 {key}")
    return slots


def has_route(store, pid):
    return store.get_project(pid)["engine"] == "godot" and (store.game_dir(pid) / "ruojing-playtest.json").is_file()


def candidates(store, pid):
    library = json.loads((LIBRARY / "catalog.json").read_text("utf-8"))
    builtin_copies = set()
    for item in library:
        if item["kind"] == "model" and item["file"].lower().endswith(".glb"):
            builtin_copies.add("ast_" + item["sha256"][:12])
            yield item["id"], item["name"], LIBRARY / item["file"], item
    for asset in store.list_assets(pid):
        if asset["kind"] == "model" and asset["path"].lower().endswith(".glb") and asset["id"] not in builtin_copies:
            yield asset["id"], asset["name"], store.asset_path(pid, asset), None


@router.get("")
def slot_state(pid: str, request: Request):
    store = storage(request, pid)
    try:
        with store._lock:
            slots = model_slots(store, pid)
            report = store.project_dir(pid) / "runtime/godot-slots/latest.json"
            return dict(slots=slots, has_route=has_route(store, pid), revision=store.game_revision(pid),
                        candidates=[dict(id=i, name=n) for i, n, _, _ in candidates(store, pid)] if slots else [],
                        report=json.loads(report.read_text("utf-8")) if report.is_file() else None)
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


def require_revision(store, pid, expected):
    if store.game_revision(pid) != expected:
        raise FileConflictError("工程已改变，请重新打开槽位并复验")


def slot_passed(result, slot, target, digest):
    rows = [row for row in result.details.get("model_observations", []) if row.get("slot") == slot]
    return result.ok and bool(rows) and all(row.get("target") == target and row.get("ok") is True
                                            and row.get("sha256") == digest for row in rows)


def resolve_choice(store, pid, asset_id):
    choice = next((item for item in candidates(store, pid) if item[0] == asset_id), None)
    if choice is None:
        raise ValueError("模型候选已移除")
    data = choice[2].read_bytes()
    if choice[3] and content_revision(data) != choice[3]["sha256"]:
        raise ValueError("内置素材指纹与许可清单不符")
    return choice, data


def library_asset(store, pid, item, data):
    identity = "ast_" + item["sha256"][:12]
    for existing in store.list_assets(pid):
        if existing["id"] == identity:
            if content_revision(store.asset_path(pid, existing).read_bytes()) != item["sha256"]:
                raise FileConflictError("项目中的素材副本已改变")
            return existing
    path = store.new_asset_path(pid, "model", ".glb", item["name"])
    _atomic_write(path, data)
    return store.add_asset(pid, "model", path, identity=identity, name=item["name"], source="builtin",
                           meta={key: item[key] for key in ("author", "license", "source", "sha256", "forward_axis",
                                                            "orientation_views") if key in item})


@router.post("")
async def try_slot(pid: str, body: TrySlot, request: Request):
    svc = request.app.state.services
    store = storage(request, pid)
    rid = new_id("slot")
    output = store.project_dir(pid) / "runtime/godot-slots" / rid
    try:
        with closing(RunLease(store.project_dir(pid) / "runtime/project")):
            ensure_idle(store, pid)
            with store._lock:
                require_revision(store, pid, body.expected_revision)
                slot = model_slots(store, pid).get(body.slot)
                if body.slot and not slot:
                    raise ValueError("工程没有这个模型槽位")
                if not slot and (body.asset_id or not has_route(store, pid)):
                    raise ValueError("试玩需要工程路线，换装还需要指定模型槽位")
                target = slot["target"] if slot else None
                delivery_specs = asset_delivery.requirements(store, pid)
                old = store.game_file_digest(pid, target)[0] if slot else None
                choice, data = resolve_choice(store, pid, body.asset_id) if body.asset_id else (None, None)
                digest = content_revision(data) if data is not None else old
                axes = reviewed_forward_axes(store.list_assets(pid))
                staged = godot_staging.begin(store, pid, rid)
            try:
                if data is not None:
                    _atomic_write(safe_join(staged, target), data)
                engine = svc.engines["godot"]
                async with svc.lanes.use("engine"):
                    if body.capture or body.record:
                        result = await engine.capture_frames(staged, output, allow_window=True, reviewed_axes=axes, record=body.record)
                    else:
                        result = await engine.validate_playable(staged, reviewed_axes=axes)
                probes = result.details.get("model_observations", [])
                selected = [row for row in probes if row.get("slot") == body.slot]
                ok = slot_passed(result, body.slot, target, digest) if slot else result.ok
                with store._lock:
                    require_revision(store, pid, body.expected_revision)
                    if ok and choice:
                        asset = (library_asset(store, pid, choice[3], data) if choice[3] else
                                 store.get_asset(pid, body.asset_id))
                        if content_revision(store.asset_path(pid, asset).read_bytes()) != digest:
                            raise FileConflictError("复验期间源素材已改变")
                        version = asset_lineage.replace_model_version(store, pid, asset, target, data, old,
                            label="模型换装 · " + slot.get("label", body.slot))
                        svc.bus.publish("project.version", pid, store.history.public(version))
                    frames = [{**frame, "url": store.url(pid, output / frame["file"])}
                              for frame in result.details.get("captures", [])]
                    report = dict(id=rid, ok=ok, revision=store.game_revision(pid), base_revision=body.expected_revision,
                                  slot=body.slot, candidate=body.asset_id, sha256=digest, observations=probes,
                                  route_check=result.details.get("route_check"), frames=frames,
                                  log=result.log if not slot or selected or not result.ok else "试玩未取得选中槽位的模型观测")
                    if recording := result.details.get("recording"):
                        report["recording"] = {**recording, "frames": [
                            {**frame, "url": store.url(pid, output / frame["file"])} for frame in recording["frames"]]}
                        if video := recording.get("video_file"):
                            report["recording"]["video_url"] = store.url(pid, output / video)
                    _write_json(output / "report.json", report)
                    _write_json(output.parent / "latest.json", report)
                    if ok and delivery_specs:
                        asset_delivery.record_runtime(store, pid, report["revision"], dict(
                            id=rid, engine="godot", ok=True, model_observations=probes))
                    return report
            finally:
                godot_staging.clear_candidate(store, pid, rid)
    except (ValueError, OSError, RuntimeError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/repair")
async def repair_slot(pid: str, body: RepairSlot, request: Request):
    store = storage(request, pid)
    team = request.app.state.team

    def start(metadata, identity):
        ensure_idle(store, pid)
        require_revision(store, pid, body.expected_revision)
        path = store.project_dir(pid) / "runtime/godot-slots" / body.report_id / "report.json"
        report = json.loads(path.read_text("utf-8"))
        if (report.get("id") != body.report_id or report.get("ok") is not False or not report.get("candidate")
                or report.get("revision") != body.expected_revision):
            raise ValueError("需要当前版本中一次失败的模型换装记录")
        slot = report["slot"]
        target = model_slots(store, pid)[slot]["target"]
        failed_choice, failed_data = resolve_choice(store, pid, report["candidate"])
        if content_revision(failed_data) != report["sha256"]:
            raise FileConflictError("失败候选的内容已变化，请重新复验")
        route = ordinary_file(store.game_dir(pid), "ruojing-playtest.json")
        route_data = json.loads(route.read_bytes())
        steps = route_data.get("steps") if isinstance(route_data, dict) else None
        if not isinstance(steps, list):
            raise ValueError("失败记录的工程缺少原始试玩路线")
        route_check = report.get("route_check") or {}
        failed_walk = _route_failure_step(report, slot)
        if not 1 <= failed_walk["step"] <= len(steps) or (
                route_check and route_check.get("total") != len(steps)):
            raise ValueError("失败报告对应的试玩路线长度已经改变")
        spec = dict(report=body.report_id, base_revision=body.expected_revision, slot=slot, target=target,
                    original=store.game_file_digest(pid, target)[0], failed=report["sha256"],
                    failed_candidate=report["candidate"], clip=failed_walk.get("clip"),
                    failed_step=failed_walk["step"],
                    forward_axis=failed_walk.get("facing", {}).get("forward_axis"),
                    route=content_revision(route.read_bytes()))
        names = [dict(id=i, name=n) for i, n, _, _ in candidates(store, pid)]
        failures = [dict(observation=failed_walk, action=steps[failed_walk["step"] - 1])]
        evidence = dict(slot=slot, target=target, failed_candidate=report["candidate"], sha256=report["sha256"],
                        failed_step=spec["failed_step"], passed_steps=route_check.get("passed"),
                        model_name=failed_choice[1], failures=failures, log=report["log"][-1800:], candidates=names)
        prompt = ("修复这次 Godot 换装。副本目标文件是失败的模型。先按失败的动作名称选择同骨架候选，调用 "
                  "try_slot_candidate 的 repair_clip=true，只移植这段同名骨骼动作，保留失败模型的网格和外观。"
                  "动作候选不兼容时再依次检查其他模型。工具每次都会从失败模型重新构建候选并重放完整原路线。\n"
                  + json.dumps(evidence, ensure_ascii=False))
        return team.start(pid, prompt, mode="expert", role="godot_engineer", production_route="engine",
                          skill_ids=[], knowledge_enabled=False, persist_project_settings=False,
                          slot_repair=spec, identity=identity, submission=metadata)

    try:
        return team.gateway.start_once(pid, body.model_dump(), channel="godot_slot_repair",
                                      request_id=body.report_id, start=start)
    except (KeyError, ValueError, OSError, RuntimeError) as error:
        raise HTTPException(409, str(error)) from None


def failed_model(store, pid, spec):
    choice, data = resolve_choice(store, pid, spec["failed_candidate"])
    if content_revision(data) != spec["failed"]:
        raise FileConflictError("失败候选的内容已改变，请重新复验")
    return choice, data


def _route_failure_step(report, slot):
    observations = report.get("observations")
    if not isinstance(observations, list):
        raise ValueError("失败报告缺少槽位动作观测")
    matches = [row for row in observations if isinstance(row, dict) and row.get("slot") == slot and row.get("clip")
               and row.get("sha256") == report.get("sha256") and row.get("ok") is False
               and isinstance(row.get("step"), int)]
    if len(matches) != 1:
        raise ValueError("失败报告没有唯一且对应模型摘要的动作断言")
    step = matches[0]["step"]
    check = report.get("route_check")
    if check is not None:
        if (not isinstance(check, dict) or check.get("failed_step") != step or check.get("passed") != step - 1):
            raise ValueError("失败报告中的模型动作和试玩进度不一致")
    else:
        passed = [int(number) for number in re.findall(r"(?m)^步骤 (\d+) 通过：", report.get("log", ""))]
        if passed != list(range(1, step)):
            raise ValueError("失败报告缺少动作失败前的试玩步骤记录")
    return matches[0]


def prepare_repair(store, pid, staged, spec):
    require_revision(store, pid, spec["base_revision"])
    if spec.get("failed_candidate") and not (staged.parent / "slot-attempt.json").exists():
        _, data = failed_model(store, pid, spec)
        _atomic_write(ordinary_file(staged, spec["target"]), data)


async def replay_repair(svc, pid, rid, spec, asset_id, *, repair_clip=False):
    store = svc.storage
    staged = godot_staging.staged_dir(store, pid, rid)
    if store.game_dir(pid) != staged:
        raise ValueError("修复工具需要本次运行的工程副本")
    attempt, _ = await _check_replacement(svc, pid, staged, spec, asset_id, repair_clip)
    _write_json(staged.parent / "slot-attempt.json", attempt)
    return attempt


async def _check_replacement(svc, pid, staged, spec, asset_id, repair_clip):
    store = svc.storage
    _, data = resolve_choice(store, pid, asset_id)
    source_digest = content_revision(data)
    if repair_clip:
        if not spec.get("clip"):
            raise ValueError("失败记录中没有可替换的骨骼动作")
        _, failed = failed_model(store, pid, spec)
        data = await asyncio.to_thread(replace_clip, failed, data, spec["clip"])
    digest = content_revision(data)
    if digest in (spec["original"], spec["failed"]):
        raise ValueError("请选择与原模型和失败模型内容不同的候选")
    if content_revision(ordinary_file(staged, "ruojing-playtest.json").read_bytes()) != spec["route"]:
        raise FileConflictError("试玩路线已经改变")
    target = ordinary_file(staged, spec["target"])
    _atomic_write(target, data)
    axes = reviewed_forward_axes(store.list_assets(pid))
    if repair_clip and spec.get("forward_axis") in ("+X", "-X", "+Z", "-Z"):
        axes[digest] = spec["forward_axis"]
    async with svc.lanes.use("engine"):
        result = await svc.engines["godot"].validate_playable(staged, reviewed_axes=axes)
    passed = slot_passed(result, spec["slot"], spec["target"], digest)
    route_progress = result.details.get("route_check")
    if result.ok and (not isinstance(route_progress, dict) or route_progress.get("passed") != route_progress.get("total")
                      or route_progress.get("failed_step") is not None):
        passed = False
    attempt = dict(candidate=asset_id, sha256=digest, ok=passed, observations=result.details.get("model_observations", []),
                   source_sha256=source_digest, repair_clip=repair_clip, log=result.log, route=spec["route"], slot=spec["slot"],
                   failed_step=spec.get("failed_step"), route_check=route_progress)
    return attempt, data


def repaired_asset(store, pid, spec, attempt, data):
    failed, _ = failed_model(store, pid, spec)
    name = f"{failed[1]} · {spec['clip']} 修复"
    path = store.new_asset_path(pid, "model", ".glb", name)
    _atomic_write(path, data)
    meta = dict(sha256=attempt["sha256"], original_asset=failed[0], original_sha256=spec["failed"],
                clip=spec["clip"], donor_asset=attempt["candidate"], donor_sha256=attempt["source_sha256"])
    if spec.get("forward_axis") in ("+X", "-X", "+Z", "-Z"):
        meta["orientation_review"] = dict(sha256=attempt["sha256"], forward_axis=spec["forward_axis"],
                                          source_sha256=spec["failed"])
    return store.add_asset(pid, "model", path, name=name, source="repair", meta=meta)


async def publish_repair(svc, run, pending_steering):
    store, pid, rid, spec = svc.storage, run["project_id"], run["id"], run["slot_repair"]
    stage = godot_staging.staged_dir(store, pid, rid)
    receipt = stage.parent / "slot-attempt.json"
    if not receipt.is_file():
        return "专家未交付经过复验的替代模型"
    previous = json.loads(receipt.read_text("utf-8"))
    if not previous["ok"]:
        return "替代模型未通过原路线"
    check_id = new_id("slot")
    with store.use_game_dir(pid, store.published_game_dir(pid)):
        with store._lock:
            require_revision(store, pid, spec["base_revision"])
            clean = godot_staging.begin(store, pid, check_id)
        try:
            repair_clip = previous.get("repair_clip", False)
            attempt, data = await _check_replacement(svc, pid, clean, spec, previous["candidate"], repair_clip)
            if (not attempt["ok"] or previous["sha256"] != attempt["sha256"]
                    or previous.get("source_sha256", previous["sha256"]) != attempt["source_sha256"]):
                return "发布前复验失败或候选素材已改变"
            with store._lock:
                require_revision(store, pid, spec["base_revision"])
                choice, current = resolve_choice(store, pid, attempt["candidate"])
                if (content_revision(current) != attempt["source_sha256"] or ordinary_file(clean, spec["target"]).read_bytes() != data
                        or ordinary_file(stage, spec["target"]).read_bytes() != data):
                    raise FileConflictError("复验后模型已改变")
                if pending_steering(run):
                    return "试玩期间收到新的制作要求"
                if repair_clip:
                    asset = repaired_asset(store, pid, spec, attempt, data)
                else:
                    asset = library_asset(store, pid, choice[3], data) if choice[3] else store.get_asset(pid, choice[0])
                version = asset_lineage.replace_model_version(store, pid, asset, spec["target"], data, spec["original"],
                                                             label="专家换装 · " + spec["slot"])
                report = dict(attempt, id=check_id, revision=store.game_revision(pid), base_revision=spec["base_revision"],
                              repair_of=spec["report"], run_id=rid, frames=[])
                if repair_clip:
                    report.update(candidate=asset["id"], donor=choice[0], clip=spec["clip"])
                root = store.project_dir(pid) / "runtime/godot-slots"
                _write_json(root / check_id / "report.json", report)
                _write_json(root / "latest.json", report)
                run["godot_publication"] = dict(revision=report["revision"], files=[spec["target"]], verification=report)
                asset_delivery.record_runtime(store, pid, report["revision"], dict(
                    id=check_id, engine="godot", ok=True, model_observations=attempt["observations"]))
                svc.bus.publish("project.version", pid, store.history.public(version))
        finally:
            godot_staging.clear_candidate(store, pid, check_id)
    return ""

