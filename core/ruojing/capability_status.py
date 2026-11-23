"""Read-only capability inventory. Inspecting it never sends a generation request."""
from urllib.parse import urlsplit

from .engines.base import Engine
from .llm import is_local_model_host
from .model_policy import model_profile
from .providers import image, model3d


def planning_status(services):
    lines = ["# 最近能力调用（仅供规划参考，不是本次执行或验收凭据）"]
    for kind, provider_id in (("image", services.settings.get("image.default")),
                              ("model3d", services.settings.get("model3d.default"))):
        key = f"{kind}.{provider_id}"
        view = services.operations.view(key, services.settings.get(key, {}), remote=True)
        connection = {"unknown": "未验证或已过期", "reachable": "近期可连接", "unreachable": "近期连接失败"}[view["connection"]]
        last = view["last_execution"]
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
    add("blender", "Blender 本机建模", "blender", bool(services.blender.executable()),
        {name: True for name in ("model", "inspect", "views", "sprites", "merge_clips", "contact_sheet")},
        settings.section("engines"))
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
    return {"capabilities": items, "connection_ttl_seconds": 300,
            "execution_scope": "current_process", "checked_without_generation": True}
