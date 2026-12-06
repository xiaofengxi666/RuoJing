"""Read-only capability inventory. Inspecting it never sends a generation request."""
from urllib.parse import urlsplit

from .capabilities import CAPABILITY_SPECS, parse_mcp_capability
from .engines.base import Engine
from .llm import is_local_model_host
from .model_policy import model_profile
from .providers import image, model3d, tts, video


def mcp_capability_metadata(library, *, workspace: dict | None = None) -> dict[str, dict]:
    """Public metadata for configured MCP servers without exposing endpoints, commands, or credentials."""
    if library is None:
        return {}
    enabled_ids = {item["id"] for item in library.enabled_mcps()}
    workspace_allowed = True if workspace is None else bool((workspace.get("policy") or {}).get("shared_mcps"))
    result = {}
    for item in library.entries("mcps"):
        server_id = item["id"]
        cid = f"mcp:{server_id}"
        enabled = server_id in enabled_ids
        result[cid] = {
            "id": cid,
            "server_id": server_id,
            "name": item["name"],
            "description": item.get("description") or "",
            "roles": list(item.get("roles") or []),
            "transport": item.get("transport", "http"),
            "trusted": bool(item.get("trusted")),
            "enabled": enabled,
            "workspace_enabled": enabled and workspace_allowed,
        }
    return result


def capability_is_available(availability: dict[str, bool], cap_id: str) -> bool:
    """Resolve availability for both built-in IDs and tool-scoped mcp:<server>/<tool> refs."""
    if cap_id in availability:
        return bool(availability[cap_id])
    parsed = parse_mcp_capability(cap_id)
    if parsed is not None:
        server_id, _ = parsed
        return bool(availability.get(f"mcp:{server_id}", False))
    return False


def capability_availability(settings, *, blender_available: bool = False, library=None,
                            workspace: dict | None = None) -> dict[str, bool]:
    """Read-only check of whether each abstract external API capability is configured."""
    image_provider = settings.get("image.default")
    image_ready = image_provider in image.PROVIDERS and image.create(image_provider, settings).configured()

    # Local Hunyuan3D has a default localhost URL; treat it as configured only when explicitly selected.
    model3d_default = settings.get("model3d.default")
    if model3d_default == "hunyuan3d_local":
        model3d_ready = model3d.PROVIDERS[model3d_default](settings.get("model3d.hunyuan3d_local", {}) or {}).configured()
    else:
        model3d_ready = any(
            model3d.PROVIDERS[pid](settings.get(f"model3d.{pid}", {}) or {}).configured()
            for pid in ("tripo", "meshy")
        )

    tts_default = settings.get("tts.default")
    tts_ready = (
        (tts_default in tts.NAMES and tts.configured(tts_default, settings.get(f"tts.{tts_default}", {}) or {}))
        or any(tts.configured(pid, settings.get(f"tts.{pid}", {}) or {}) for pid in tts.NAMES)
    )

    video_default = settings.get("video.default")
    video_ready = (
        (video_default in video.NAMES and video.configured(settings.get(f"video.{video_default}", {}) or {}))
        or any(video.configured(settings.get(f"video.{pid}", {}) or {}) for pid in video.NAMES)
    )

    availability = {
        "image": bool(image_ready),
        "model3d": bool(model3d_ready),
        "blender": bool(blender_available),
        "sfx": bool(settings.get("game_audio.sfx.base_url")),
        "music": bool(settings.get("game_audio.music.base_url")),
        "tts": bool(tts_ready),
        "video": bool(video_ready),
    }
    for cid, meta in mcp_capability_metadata(library, workspace=workspace).items():
        availability[cid] = meta["workspace_enabled"]
    return availability


def _active_provider(settings, cap_id: str) -> str | None:
    if cap_id == "image":
        provider = settings.get("image.default")
        if provider in image.PROVIDERS and image.create(provider, settings).configured():
            return image.PROVIDERS[provider].name
        return None
    if cap_id == "model3d":
        default = settings.get("model3d.default")
        if default == "hunyuan3d_local" and model3d.PROVIDERS[default](settings.get("model3d.hunyuan3d_local", {}) or {}).configured():
            return model3d.PROVIDERS[default].name
        if default in ("tripo", "meshy") and model3d.PROVIDERS[default](settings.get(f"model3d.{default}", {}) or {}).configured():
            return model3d.PROVIDERS[default].name
        for pid in ("tripo", "meshy"):
            cls = model3d.PROVIDERS[pid]
            if cls(settings.get(f"model3d.{pid}", {}) or {}).configured():
                return cls.name
        return None
    if cap_id == "blender":
        return "Blender"
    if cap_id in {"sfx", "music"}:
        cfg = settings.get(f"game_audio.{cap_id}", {}) or {}
        return (cfg.get("model") or cfg.get("base_url") or None) if cfg.get("base_url") else None
    if cap_id == "tts":
        default = settings.get("tts.default")
        if default in tts.NAMES and tts.configured(default, settings.get(f"tts.{default}", {}) or {}):
            return tts.NAMES[default]
        for pid, name in tts.NAMES.items():
            if tts.configured(pid, settings.get(f"tts.{pid}", {}) or {}):
                return name
        return None
    if cap_id == "video":
        default = settings.get("video.default")
        if default in video.NAMES and video.configured(settings.get(f"video.{default}", {}) or {}):
            return video.NAMES[default]
        for pid, name in video.NAMES.items():
            if video.configured(settings.get(f"video.{pid}", {}) or {}):
                return name
        return None
    return None


def capability_summary(services) -> list[dict]:
    """Unified abstract external capabilities (built-in + configured MCP servers) with read-only readiness."""
    settings = services.settings
    library = getattr(services, "library", None)
    ready = capability_availability(settings, blender_available=bool(services.blender.executable()), library=library)
    items = []
    for spec in CAPABILITY_SPECS:
        cid = spec["id"]
        configured = ready[cid]
        items.append({
            "id": cid,
            "label": spec["label"],
            "description": spec["description"],
            "configured": configured,
            "provider": _active_provider(settings, cid) if configured else None,
            "tools": list(spec["tools"]),
            "roles": list(spec["roles"]),
            "settings_section": spec["settings_section"],
            "fallback": spec["fallback"],
            "source": "builtin",
        })
    for cid, meta in mcp_capability_metadata(library).items():
        items.append({
            "id": cid,
            "label": f"MCP · {meta['name']}",
            "description": meta["description"] or "自定义 MCP 外部 API 服务",
            "configured": meta["enabled"],
            "provider": f"MCP ({meta['transport'].upper()})",
            "tools": ["mcp_list_tools", "mcp_call_tool"],
            "roles": meta["roles"],
            "settings_section": "extensions",
            "fallback": "改用内置工具或已有素材",
            "source": "mcp",
            "server_id": meta["server_id"],
            "trusted": meta["trusted"],
        })
    return items


def planning_status(services):
    lines = ["# 最近能力调用（仅供规划参考，不是本次执行或验收凭据）"]
    entries = [
        ("image", services.settings.get("image.default")),
        ("model3d", services.settings.get("model3d.default")),
        ("tts", services.settings.get("tts.default")),
        ("video", services.settings.get("video.default")),
    ]
    for kind, provider_id in entries:
        key = f"{kind}.{provider_id}"
        cfg = services.settings.get(key, {})
        view = services.operations.view(key, cfg, remote=True)
        last = view["last_execution"]
        if kind in {"tts", "video"} and not last and view["connection"] == "unknown":
            continue
        connection = {"unknown": "未验证或已过期", "reachable": "近期可连接", "unreachable": "近期连接失败"}[view["connection"]]
        lines.append(f"- {key}：{connection}；" + (
            f"最近 {last['operation']}={last['status']}（{last['error_code'] or '无错误'}）" if last else "尚无执行记录"))
    lines.append("按任务依赖调用工具；仅能力未配置才允许约定的可选跳过，已配置服务失败须修复或明确报告。")
    return "\n".join(lines)


def model_capability(services, model=None, *, cfg=None):
    cfg = cfg or services.settings.section("llm")
    selected = cfg["model"] if model is None else model
    profile = model_profile(selected, cfg.get("model_limits")) or {}
    try:
        parsed = urlsplit(cfg["base_url"])
        local = is_local_model_host(parsed.hostname or "")
        configured = bool(parsed.hostname and parsed.scheme in {"http", "https"} and selected
                          and (cfg.get("api_key") or local))
    except ValueError:
        configured = False
    return dict(id="llm", name="大语言模型", kind="llm", configured=configured,
                operations={"chat": True, "tools": profile.get("tools"), "vision": profile.get("vision")},
                **services.operations.view("llm", cfg, remote=True, target=model))


def snapshot(services):
    settings, monitor = services.settings, services.operations
    items = [model_capability(services)]

    def add(key, name, kind, configured, operations, configuration, *, remote=False, targets=None):
        item = dict(id=key, name=name, kind=kind, configured=bool(configured), operations=operations,
                    **monitor.view(key, configuration, remote=remote))
        if targets is not None:
            item["targets"] = targets
        items.append(item)
    for kind, providers in (("image", image.PROVIDERS), ("model3d", model3d.PROVIDERS)):
        for provider_id, cls in providers.items():
            cfg = settings.get(f"{kind}.{provider_id}", {})
            backend = cls(cfg)
            operations = {"generate": True} if kind == "image" else {
                "text_to_3d": "text" in cls.modes, "image_to_3d": "image" in cls.modes,
                "animate": bool(cls.rig_types)}
            if provider_id == "hunyuan3d_local":
                operations["text_to_3d"] = None  # depends on server --enable_t23d, not its URL
            add(f"{kind}.{provider_id}", cls.name, kind, backend.configured(), operations, cfg, remote=True)
    for slot, label in (("sfx", "AI 音效生成"), ("music", "AI 音乐生成")):
        cfg = settings.get(f"game_audio.{slot}", {})
        add(f"game_audio.{slot}", label, "game_audio", bool(cfg.get("base_url")), {"generate": True}, cfg, remote=True)
    for provider_id, label in tts.NAMES.items():
        cfg = settings.get(f"tts.{provider_id}", {})
        add(f"tts.{provider_id}", f"{label} 语音", "tts", tts.configured(provider_id, cfg), {"speech": True}, cfg, remote=True)
    for provider_id, label in video.NAMES.items():
        cfg = settings.get(f"video.{provider_id}", {})
        add(f"video.{provider_id}", f"{label} 视频", "video", video.configured(cfg),
            {"text_to_video": True, "image_to_video": True}, cfg, remote=True)
    add("blender", "Blender 本机建模", "blender", bool(services.blender.executable()),
        {name: True for name in ("model", "inspect", "views", "sprites", "merge_clips", "contact_sheet")},
        settings.section("engines"))
    for cid, meta in mcp_capability_metadata(getattr(services, "library", None)).items():
        add(cid, f"MCP · {meta['name']}", "mcp", meta["enabled"],
            {"list_tools": True, "call_tool": True}, {"enabled": meta["enabled"], "transport": meta["transport"]},
            remote=meta["transport"] == "http")
    for engine_id, engine in services.engines.items():
        public = engine.public()
        targets = public.get("targets")
        configured = (any(status["configured"] for status in targets.values()) if targets
                      else public["available"])
        operations = {"validate": type(engine).validate is not Engine.validate,
                      "run": engine_id == "web" or type(engine).run is not Engine.run,
                      "export": type(engine).export is not Engine.export}
        operations.update(public.get("operations", {}))
        add(f"engine.{engine_id}", engine.name, "engine", configured, operations,
            settings.section("engines"), targets=targets)
    return {"capabilities": items, "summary": capability_summary(services), "connection_ttl_seconds": 300,
            "execution_scope": "current_process", "checked_without_generation": True}
