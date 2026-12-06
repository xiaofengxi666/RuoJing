"""Search and import audited CC0 assets and generate game audio through configured services."""
import json
import re
from pathlib import Path, PurePosixPath
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..game_production import production_results
from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import _atomic_write, content_revision
from .builtin import _file_versions, NoArgs
from .playtest import verify_playtest_files

CATALOG = Path(__file__).resolve().parents[1] / "game_assets"
AUDIO_BYTES = 12 * 1024 * 1024


def catalog():
    return json.loads((CATALOG / "catalog.json").read_text("utf-8"))


class SearchAssets(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field("", max_length=120)
    kind: Literal["model", "image", "audio"] | None = None


@registry.register("search_game_assets", "搜索内置 CC0 游戏素材，返回 ID、用途、作者和许可。", SearchAssets, parallel_safe=True)
async def search_game_assets(ctx: ToolContext, args: SearchAssets):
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


class GenerateGameAudio(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["music", "sfx"]
    prompt: str = Field(min_length=3, max_length=800)
    seconds: float = Field(4, ge=.25, le=45)
    name: str = Field("", max_length=64)


@registry.register("generate_game_audio", "使用已配置的音乐或音效服务生成 WAV、MP3 或 Ogg 到项目资产库。", GenerateGameAudio,
                   timeout=150, background_safe=True)
async def generate_game_audio(ctx: ToolContext, args: GenerateGameAudio):
    options = ctx.state.get("generation_options") or {}
    if options.get(args.kind) is False:
        raise ToolFailure("用户已关闭此音频生成能力，请记录原因并使用本地素材或程序化合成", error_code="PERMISSION_DENIED")
    config = ctx.services.settings.get("game_audio." + args.kind, {})
    policy = ctx.state.get("game_production") or {}
    if (not config.get("base_url") or policy.get("capabilities", {}).get(args.kind) is False
            or policy.get("silent")):
        raise ToolFailure("音频生成槽未启用，请记录原因并使用本地素材或 WebAudio")
    body = {"kind": args.kind, "prompt": args.prompt, "duration_seconds": args.seconds, "model": config["model"]}
    headers = {"Authorization": "Bearer " + config["api_key"]} if config["api_key"] else {}
    formats = {"audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3", "audio/ogg": ".ogg"}
    try:
        async with ctx.lane("tts"), httpx.AsyncClient(timeout=110, follow_redirects=False) as http:
            async with http.stream("POST", config["base_url"], headers=headers, json=body) as response:
                if response.status_code != 200:
                    raise ToolFailure(f"音频生成返回 HTTP {response.status_code}，请记录原因并降级")
                suffix = formats.get(response.headers.get("content-type", "").split(";")[0].strip().lower())
                if not suffix:
                    raise ToolFailure("音频服务须返回 WAV、MP3 或 Ogg 二进制响应")
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > AUDIO_BYTES:
                        raise ToolFailure("音频服务返回的文件超过 12 MiB")
    except httpx.HTTPError:
        raise ToolFailure("音频服务连接失败，请记录原因并降级") from None
    valid = {".wav": data[:4] == b"RIFF" and data[8:12] == b"WAVE",
             ".mp3": data[:3] == b"ID3" or len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224,
             ".ogg": data[:4] == b"OggS"}
    if not valid[suffix]:
        raise ToolFailure("音频文件格式与响应头不符")
    store = ctx.services.storage
    output = store.new_asset_path(ctx.project_id, "audio", suffix, args.name or args.kind)
    _atomic_write(output, bytes(data))
    asset = store.add_asset(ctx.project_id, "audio", output, name=args.name or args.kind, source="game_audio",
                            prompt=args.prompt, meta={"kind": args.kind, "model": config["model"]})
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return ToolOutput(json.dumps({"id": asset["id"], "name": asset["name"], "kind": args.kind}, ensure_ascii=False), [asset["id"]])


def production_quality_checks(ctx: ToolContext):
    policy = ctx.state.get("game_production")
    if not policy:
        raise ToolFailure("本轮没有完整 Web 游戏成品清单")
    store = ctx.services.storage
    revision = store.game_revision(ctx.project_id)
    evidence = [*ctx.state.get("acceptance_playtests", []), *ctx.state.get("playtests", {}).values()]
    from ..acceptance import contract_hash
    contract = ctx.state.get("acceptance")
    checksum = contract_hash(contract) if contract else None
    reports = [verify_playtest_files(store, ctx.project_id, entry) for entry in evidence
               if entry["revision"] == revision and entry.get("run_id") == ctx.run_id and entry.get("contract_hash") == checksum]
    return production_results(store.game_dir(ctx.project_id), policy, reports, revision)


@registry.register("check_production_quality", "检查当前完整 Web 游戏已采集的质量数据，返回每项门槛和缺失证据。", NoArgs, parallel_safe=True)
async def check_production_quality(ctx: ToolContext, args: NoArgs):
    return {"gates": production_quality_checks(ctx)}
