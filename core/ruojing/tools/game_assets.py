"""Find reusable game assets and generate game audio through configured services."""
import asyncio
import json
import re
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..game_production import production_results
from ..playtest_evidence import verified_attempts
from ..production_contract import ProductionContract
from ..project_assets import MediaKind, ReuseProjectAsset, copy_project_asset, search_project_assets
from ..providers.game_audio import GameAudioError, GameAudioInput
from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import content_revision
from ..template_tuning import project_guide, require_playable
from .builtin import _file_versions, NoArgs

CATALOG = Path(__file__).resolve().parents[1] / "game_assets"


def catalog():
    return json.loads((CATALOG / "catalog.json").read_text("utf-8"))


@registry.register("save_production_contract", "一次校验并保存完整或分批的 Web 游戏设计、调参、素材清单与英文画风。已有文件先 read_file。", ProductionContract)
async def save_production_contract(ctx: ToolContext, args: ProductionContract):
    if ctx.project["engine"] != "web":
        raise ToolFailure("制作契约适用于 Web 工程")
    store, pid = ctx.services.storage, ctx.project_id
    versions = _file_versions(ctx)
    with store._lock:
        documents, receipt = args.documents(store.game_dir(pid), ctx.state.get("game_production"))
        if args.tuning is not None:
            require_playable(project_guide(store, pid, args.tuning), args.tuning)
        writes, digests, changed = [], {}, []
        for path, data in documents.items():
            key = store.game_file_key(pid, path)
            digests[key] = content_revision(data)
            try:
                current, _ = store.game_file_digest(pid, path)
            except FileNotFoundError:
                current = None
            if current != digests[key]:
                changed.append(path)
            writes.append((path, data, versions.get(key)))
        store.write_game_files(pid, writes, allow_identical=True)
        versions.update(digests)
    for path in changed:
        ctx.emit("file.changed", {"path": path, "size": len(documents[path])})
    return dict(files=list(documents), changed=changed, **receipt)


class SearchAssets(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field("", max_length=120)
    kind: MediaKind | None = None
    scope: Literal["builtin", "projects"] = "builtin"


@registry.register("search_game_assets", "搜索内置 CC0 素材，或以 scope=projects 搜索其他本地项目的素材。", SearchAssets, parallel_safe=True)
async def search_game_assets(ctx: ToolContext, args: SearchAssets):
    if args.scope == "projects":
        return {"assets": await asyncio.to_thread(search_project_assets, ctx.services.storage, ctx.project_id,
                                                 args.query, args.kind)}
    words = re.findall(r"[\w-]+", args.query.casefold())
    return {"assets": [item for item in catalog() if args.kind in (None, item["kind"])
                       and all(word in " ".join([item["id"], item["name"], *item["tags"]]).casefold() for word in words)]}


class ImportGameAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=80)
    target: str | None = Field(None, max_length=240)


@registry.register("import_game_asset", "把指定 CC0 素材复制到当前工程 assets 目录并返回来源与许可。", ImportGameAsset)
async def import_game_asset(ctx: ToolContext, args: ImportGameAsset):
    item = next((item for item in catalog() if item["id"] == args.id), None)
    if item is None or ctx.project["engine"] != "web":
        raise ToolFailure("当前 Web 项目没有对应内置素材")
    target = args.target or f"assets/library/{item['file']}"
    path = PurePosixPath(target)
    if path.parts[:1] != ("assets",) or path.suffix.lower() != PurePosixPath(item["file"]).suffix:
        raise ToolFailure("将素材导入 assets 目录并保留原素材的扩展名")
    data = (CATALOG / item["file"]).read_bytes()
    if content_revision(data) != item["sha256"]:
        raise ToolFailure("内置素材与许可索引中的哈希不一致")
    store = ctx.services.storage
    versions = _file_versions(ctx)
    key = store.game_file_key(ctx.project_id, target)
    store.write_game_files(ctx.project_id, [(target, data, versions.get(key))], allow_identical=True)
    versions[key] = item["sha256"]
    ctx.emit("file.changed", {"path": target})
    return {**item, "path": target}


@registry.register("reuse_project_asset", "按跨项目搜索结果的 project_id、资产 ID 和 SHA-256 复制素材入库，之后可用 import_asset 接入工程。",
                   ReuseProjectAsset)
async def reuse_project_asset(ctx: ToolContext, args: ReuseProjectAsset):
    try:
        asset, created = copy_project_asset(ctx.services.storage, ctx.project_id, args)
    except (KeyError, OSError, ValueError) as error:
        raise ToolFailure(f"无法复用素材。{error}") from None
    if created:
        ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return ToolOutput(json.dumps(asset, ensure_ascii=False), [asset["id"]])


@registry.register("generate_game_audio", "使用已配置的音乐或音效服务生成 WAV、MP3 或 Ogg 到项目资产库。", GameAudioInput,
                   timeout=150, background_safe=True)
async def generate_game_audio(ctx: ToolContext, args: GameAudioInput):
    options = ctx.state.get("generation_options") or {}
    if options.get(args.kind) is False:
        raise ToolFailure("用户已关闭此音频生成能力，请记录原因并使用本地素材或程序化合成", error_code="PERMISSION_DENIED")
    policy = ctx.state.get("game_production") or {}
    if policy.get("capabilities", {}).get(args.kind) is False or policy.get("silent"):
        raise ToolFailure("音频生成槽未启用，请记录原因并使用本地素材或 WebAudio")
    try:
        asset = await ctx.services.generate_game_audio(ctx.project_id, args)
    except GameAudioError as error:
        raise ToolFailure(str(error), error_code=error.error_code, uncertain=error.uncertain) from None
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return ToolOutput(json.dumps({"id": asset["id"], "name": asset["name"], "kind": args.kind}, ensure_ascii=False), [asset["id"]])


def _quality_evidence(ctx: ToolContext):
    policy = ctx.state.get("game_production")
    if not policy:
        raise ToolFailure("本轮没有完整 Web 游戏成品清单")
    store = ctx.services.storage
    revision = store.game_revision(ctx.project_id)
    evidence = [*ctx.state.get("acceptance_playtests", []), *ctx.state.get("playtests", {}).values()]
    from ..acceptance import contract_hash
    contract = ctx.state.get("acceptance")
    checksum = contract_hash(contract) if contract else None
    _, reports, invalid = verified_attempts(store, ctx.project_id, (
        entry for entry in evidence if entry["revision"] == revision and entry.get("run_id") == ctx.run_id
        and entry.get("contract_hash") == checksum))
    if invalid:
        raise ToolFailure(invalid[0])
    return production_results(store.game_dir(ctx.project_id), policy, reports, revision), reports


def production_quality_checks(ctx: ToolContext):
    return _quality_evidence(ctx)[0]


def _gameplay_gaps(reports, devices):
    """Use the same replay policy as verify_agent_delivery."""
    from ..runtime.agent_delivery import device_evidence

    return [problem for device in devices if (problem := device_evidence(device, reports))]


@registry.register("check_production_quality", "检查当前完整 Web 游戏已采集的质量数据，返回每项门槛和缺失证据。", NoArgs, parallel_safe=True)
async def check_production_quality(ctx: ToolContext, args: NoArgs):
    if not (ctx.state.get("game_production") or {}).get("creation_focus"):
        return {"gates": production_quality_checks(ctx)}
    gates, reports = _quality_evidence(ctx)
    devices = (ctx.state.get("acceptance") or {}).get("web_coverage", {}).get("devices", ())
    gaps = _gameplay_gaps(reports, devices)
    if gaps:
        return {"gameplay_gaps": gaps,
                "advice": "玩法验收仍有缺口。核对原失败路线并在当前版本复测，成品分项通过仍不能据此宣称交付。",
                "gates": gates}
    return {"gates": gates}
