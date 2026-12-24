"""Settings live in one JSON file under RUOJING_HOME; secrets never leave the process unmasked."""
import copy
import json
import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from .agent_features import AGENT_FEATURES, REMOVED_AGENT_KEYS
from .cloud_model.client import CloudConnection
from .credentials import SecretFilter, settings_secrets
from .model_policy import REASONING_EFFORTS, RESPONSES_MODES, model_profile, supports_responses_mode
from .model_protocols import MODEL_PROTOCOLS, ModelProtocol
from .quality import Quality

MASK = "***"
SECRET_KEYS = {"api_key", "deepseek_harness_api_key"}

DEFAULTS = {
    "llm": {"protocol": "openai", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "", "model": "qwen-plus",
            "vision_model": "qwen-vl-max", "temperature": 0.4, "max_tokens": 8192, "max_retries": 3, "max_stream_retries": 2,
            # 限流或过载（429/503/529）的独立等待次数；输出被截断后临时使用的输出上限，0 关闭。
            "max_rate_limit_retries": 6, "truncation_max_tokens": 32768,
            # 工具回合后等待首个有效模型事件（思考、正文、工具调用或结束）的秒数；只有心跳时超时补发。
            # 0 按近期延迟分布自动标定（样本不足时沿用整体读超时）。
            "post_tool_first_event_timeout": 0,
            # 百炼千问等白名单模型的显式缓存断点；与隐式缓存互斥且写入按 125% 计费，对比实际命中后再决定是否开启。
            "explicit_cache": False, "reasoning_effort": "auto", "use_environment_proxy": True,
            "role_models": {"producer": "", "engineer": "", "qa": "", "summary": "", "canvas": ""},
            "task_models": {"routing": "", "focused": "", "complex": ""},
            "team_fusion": {"enabled": False, "lead_model": "", "executor_model": ""},
            # 用户维护的模型能力表；pattern 按模型名包含匹配，先匹配先生效。
            "model_limits": [], "model_prices": [], "expert_connections": []},
    "image": {
        "default": "dashscope",
        "qwen_maas": {"model": "qwen-image", "edit_model": "qwen-image-edit-2509"},
        "dashscope": {"api_key": "", "model": "wanx2.1-t2i-turbo", "base_url": "https://dashscope.aliyuncs.com"},
        "openai": {"api_key": "", "base_url": "https://api.openai.com/v1", "model": "gpt-image-1"},
        "kling": {"api_key": "", "base_url": "https://api-beijing.klingai.com", "model": "kling-4.0"},
        "comfyui": {"base_url": "http://127.0.0.1:8188", "checkpoint": "sd_xl_base_1.0.safetensors", "workflow_path": ""},
    },
    "video": {
        "default": "openai",
        "vidu": {"model": "turbo"},
        "pixverse": {"model": "v6"},
        "openai": {"api_key": "", "base_url": "https://api.openai.com/v1", "model": ""},
        "kling": {"api_key": "", "base_url": "https://api-beijing.klingai.com", "model": "kling-4.0"},
    },
    "tts": {
        "default": "fishaudio",
        "fishaudio": {"base_url": "https://api.fish.audio", "api_key": "", "model": "s2.1-pro", "voice": ""},
        "minimax": {"base_url": "https://api.minimaxi.com", "api_key": "", "model": "speech-2.8-hd", "voice": "female-shaonv"},
        "volcengine": {"base_url": "https://openspeech.bytedance.com", "api_key": "", "app_id": "",
                       "resource_id": "seed-tts-2.0", "voice": "zh_female_vv_uranus_bigtts"},
        "qwentts": {"base_url": "https://dashscope.aliyuncs.com", "api_key": "", "model": "qwen3-tts-flash", "voice": "Cherry"},
    },
    "game_audio": {
        "music": {"provider": "custom", "base_url": "", "api_key": "", "model": ""},
        "sfx": {"provider": "custom", "base_url": "", "api_key": "", "model": ""},
    },
    "model3d": {
        "default": "parametric",
        "tripo": {"api_key": ""},
        "meshy": {"api_key": ""},
        "hunyuan3d_local": {"base_url": "http://127.0.0.1:8081"},
    },
    "engines": {"godot_path": "", "blender_path": "", "cocos_creator_path": "", "unity_path": "", "unreal_path": "",
                "browser_path": "", "node_path": "", "ffmpeg_path": "", "ffprobe_path": "",
                "wechat_cli_path": "", "wechat_automator_path": "",
                "android_sdk_path": "", "android_java_path": "", "android_gradle_path": "", "android_studio_path": "",
                "android_serial": "", "android_avd": "",
                # Engine source trees are used as offline API references for the engineers.
                # Optional; see source_dir() for the environment fallbacks.
                "godot_source": "", "cocos_source": ""},
    "concurrency": {"tasks": 2, "subagents": 2, "llm": 4, "image": 2, "model3d": 2, "video": 2, "tts": 2,
                    "blender": 1, "engine": 1, "image_dashscope": 0, "image_openai": 0, "image_comfyui": 0, "image_kling": 0,
                    "model3d_tripo": 0, "model3d_meshy": 0, "model3d_hunyuan3d_local": 0},
    "agent": {"max_steps": 0, "max_fix_rounds": 2, "context_budget": 160000,
              "auto_compact_token_limit": 320_000,
              "max_parallel_tools": 4, "max_context_retries": 3,
              "max_task_output_tokens": 262144, "max_task_seconds": 1800,
              "claude_code_command": "", "jiuwenswarm_acp_command": "",
              "jiuwenswarm_gateway_url": "ws://127.0.0.1:19001/acp",
              "deepseek_harness_provider": "deepseek-official", "deepseek_harness_model": "deepseek-v4-flash",
              "deepseek_harness_profile": "sdk", "deepseek_harness_reasoning_effort": "",
              "deepseek_harness_base_url": "", "deepseek_harness_api_key": "", "deepseek_harness_dsh_home": "",
              "max_subagents": 4, "max_subagent_steps": 8, "max_subagent_output_tokens": 8192,
              "max_subagent_seconds": 300,
              "loop_hard_limit": 8, "elide_superseded_writes": False,
              # 0 disables the run-level cap; prompt + completion tokens across the whole run.
              "max_run_tokens": 0,
              # Model prices weight input, cache hits and output (raw tokens still capped at 4× the limit).
              "budget_cost_weighted": True,
              # With a finite cap, build leaves separate shares for verification and repair.
              "verification_reserve": 0.2,
              "repair_reserve": 0.15,
              **{key: feature.default for key, feature in AGENT_FEATURES.items() if key not in REMOVED_AGENT_KEYS}},
    "creation": {"engine": "web", "dimension": "2d", "mode": "agent", "quality": "high", "project_directory": ""},
    "appearance": {"theme": "light", "reduce_motion": False},
    "memory": {"enabled": True, "items": []},
    "skill_market": {"base_url": "https://agentichub.openjiuwen.com", "api_key": "", "oauth_provider": "gitcode"},
}


class SkillMarketSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    base_url: str = Field(default="https://agentichub.openjiuwen.com", min_length=1, max_length=2000)
    api_key: str = Field(default="", max_length=8192, repr=False)
    oauth_provider: Literal["gitcode", "github", "agentos"] = "gitcode"

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value):
        from urllib.parse import urlsplit
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or any(ord(char) < 33 for char in value)):
            raise ValueError("市场地址须为不含凭据和查询参数的 HTTP(S) 根地址")
        try:
            parsed.port
        except ValueError:
            raise ValueError("市场地址的端口无效") from None
        value = value.rstrip("/")
        if value.endswith("/api/v1"):
            value = value[:-7]
        return value

    @field_validator("api_key")
    @classmethod
    def token(cls, value):
        if any(ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("用户令牌不能包含空白或非 ASCII 字符")
        return value


class MemoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=500)
    enabled: bool = True


class ModelLimit(BaseModel):
    """User-supplied limits for models the built-in table does not know."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pattern: str = Field(min_length=1, max_length=200)
    context_window: int = Field(ge=4_096, le=4_000_000, strict=True)
    max_output: int = Field(ge=256, le=1_000_000, strict=True)
    tool_output_tokens: int | None = Field(None, ge=256, le=12000, strict=True)
    vision: bool | None = Field(None, strict=True)
    tools: bool | None = Field(None, strict=True)
    reasoning: bool | None = Field(None, strict=True)


def service_endpoint(value):
    from urllib.parse import urlsplit
    url = urlsplit(value)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment or "\\" in value
            or any(char.isspace() or ord(char) < 32 for char in value)):
        raise ValueError("服务地址须为不含凭据、查询参数和片段的 HTTP(S) 地址")
    url.port  # Validate the port before retaining credentials.
    return value.rstrip("/")


class ExpertConnection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: str = Field(pattern=r"^[a-z][a-z0-9_]{0,79}$")
    protocol: ModelProtocol = "openai"
    base_url: str = Field(min_length=1, max_length=2000)
    model: str = Field(min_length=1, max_length=200)
    api_key: str = Field("", max_length=8192, repr=False)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value):
        return service_endpoint(value)

    @field_validator("api_key")
    @classmethod
    def credential(cls, value):
        if any(ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("专家 API Key 须为不含空白的 ASCII 字符")
        return value


class ModelPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: str = Field(min_length=1, max_length=200)
    base_url: str = Field(min_length=1, max_length=2000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    input: float = Field(ge=0, le=1_000_000, allow_inf_nan=False, strict=True)
    output: float = Field(ge=0, le=1_000_000, allow_inf_nan=False, strict=True)
    cache_read: float | None = Field(None, ge=0, le=1_000_000, allow_inf_nan=False, strict=True)
    cache_write: float | None = Field(None, ge=0, le=1_000_000, allow_inf_nan=False, strict=True)
    source: str = Field("", max_length=500)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value):
        from urllib.parse import urlsplit
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("单价服务地址须为不含凭据、查询参数的 HTTP(S) 地址")
        return value.rstrip("/")


class TeamFusionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    enabled: bool = False
    lead_model: str = Field("", max_length=200)
    executor_model: str = Field("", max_length=200)

    @field_validator("lead_model", "executor_model", mode="before")
    @classmethod
    def model_name(cls, value):
        if isinstance(value, str) and any(ord(char) < 32 for char in value):
            raise ValueError("混合模式模型名称不能包含控制字符")
        return value


class MemorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    items: list[MemoryItem] = Field(default_factory=list, max_length=50)

    @field_validator("items")
    @classmethod
    def unique_items(cls, value):
        if len({item.id for item in value}) != len(value) or len({item.text.casefold() for item in value}) != len(value):
            raise ValueError("不能添加重复的记忆")
        return value


class CreationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Literal["web", "dsl", "godot", "aot", "wechat", "android", "cocos", "unity", "unreal"] = "web"
    dimension: Literal["2d", "3d"] = "2d"
    mode: Literal["agent", "auto", "team", "expert"] = "agent"
    quality: Quality = "high"
    project_directory: str = Field("", max_length=2000)

    @field_validator("project_directory")
    @classmethod
    def directory(cls, value):
        value = value.strip().strip('"').strip()
        if value and (not Path(value).expanduser().is_absolute() or any(ord(c) < 32 for c in value)):
            raise ValueError("默认项目目录必须是绝对路径，留空使用应用管理的位置")
        return value


class AppearanceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark", "system"] = "light"
    reduce_motion: bool = False


def _drop_removed_agent_keys(data: dict) -> None:
    agent = data.get("agent") if isinstance(data, dict) else None
    if isinstance(agent, dict):
        for key in REMOVED_AGENT_KEYS:
            agent.pop(key, None)


def validate_settings(data: dict) -> dict:
    def shape(value, default, path=""):
        if not isinstance(value, dict):
            raise ValueError(f"{path} 必须是对象")
        for key, item in value.items():
            label = f"{path}.{key}".strip(".")
            if key not in default:
                raise ValueError(f"未知设置：{label}")
            expected = default[key]
            if isinstance(expected, dict):
                shape(item, expected, label)
            elif isinstance(expected, list):
                if not isinstance(item, list):
                    raise ValueError(f"{label} 必须是列表")
            elif isinstance(expected, bool):
                if type(item) is not bool:
                    raise ValueError(f"{label} 必须是布尔值")
            elif isinstance(expected, (int, float)):
                if type(item) not in (int, float) or (isinstance(expected, int) and type(item) is not int):
                    raise ValueError(f"{label} 必须是有效数字")
            elif not isinstance(item, str):
                raise ValueError(f"{label} 必须是文本")
    _drop_removed_agent_keys(data)
    shape(data, DEFAULTS)
    for section, model in (("memory", MemorySettings), ("creation", CreationSettings), ("appearance", AppearanceSettings),
                           ("skill_market", SkillMarketSettings)):
        data[section] = model.model_validate(data[section]).model_dump()
    for key, value in data["concurrency"].items():
        minimum = 0 if key.startswith(("image_", "model3d_")) else 1
        if not minimum <= value <= 16:
            raise ValueError(f"并发数 {key} 必须在 {minimum}–16 之间")
    for section, key, low, high in (("agent", "max_steps", 0, 100), ("agent", "max_fix_rounds", 0, 5),
                                    ("agent", "max_replans", 0, 3),
                                    ("agent", "max_subagents", 0, 8), ("agent", "max_subagent_steps", 1, 24),
                                    ("agent", "loop_hard_limit", 0, 100),
                                    ("agent", "max_subagent_output_tokens", 1024, 65536),
                                    ("agent", "max_subagent_seconds", 30, 600),
                                    ("agent", "context_budget", 16000, 2000000), ("agent", "max_parallel_tools", 1, 16),
                                    ("agent", "auto_compact_token_limit", 0, 2_000_000),
                                    ("agent", "max_context_retries", 0, 5),
                                    ("agent", "max_continuations", 0, 3), ("agent", "max_session_resumes", 0, 3),
                                    ("agent", "max_task_output_tokens", 1024, 2000000),
                                    ("agent", "max_task_seconds", 60, 86400),
                                    ("agent", "max_run_tokens", 0, 100000000), ("agent", "verification_reserve", 0, 0.5),
                                    ("agent", "repair_reserve", 0, 0.5),
                                    ("llm", "max_retries", 0, 8), ("llm", "max_stream_retries", 0, 5),
                                    ("llm", "max_rate_limit_retries", 0, 12),
                                    ("llm", "post_tool_first_event_timeout", 0, 900),
                                    ("llm", "truncation_max_tokens", 0, 131072),
                                    ("llm", "temperature", 0, 2), ("llm", "max_tokens", 256, 131072)):
        if not low <= data[section][key] <= high:
            raise ValueError(f"{section}.{key} 必须在 {low}–{high} 之间")
    claude_command = data["agent"]["claude_code_command"].strip().strip('"').strip()
    if len(claude_command) > 2000 or any(ord(char) < 32 for char in claude_command):
        raise ValueError("Claude Code CLI 路径须为不超过 2000 字且不含控制字符的文本")
    data["agent"]["claude_code_command"] = claude_command
    acp_command = data["agent"]["jiuwenswarm_acp_command"].strip().strip('"').strip()
    if len(acp_command) > 2000 or any(ord(char) < 32 for char in acp_command):
        raise ValueError("JiuwenSwarm ACP 命令须为不超过 2000 字且不含控制字符的文本")
    data["agent"]["jiuwenswarm_acp_command"] = acp_command
    gateway_url = data["agent"]["jiuwenswarm_gateway_url"].strip()
    from urllib.parse import urlsplit
    parsed_gateway = urlsplit(gateway_url)
    try:
        parsed_gateway.port
    except ValueError:
        raise ValueError("JiuwenSwarm Gateway URL 的端口无效") from None
    if (len(gateway_url) > 2000 or parsed_gateway.scheme not in {"ws", "wss"} or not parsed_gateway.hostname
            or parsed_gateway.username or parsed_gateway.password or parsed_gateway.query or parsed_gateway.fragment
            or "\\" in gateway_url or any(ord(char) < 33 for char in gateway_url)):
        raise ValueError("JiuwenSwarm Gateway URL 须为不含凭据、查询参数或片段的 ws:// 或 wss:// 地址")
    data["agent"]["jiuwenswarm_gateway_url"] = gateway_url.rstrip("/")
    dsh = data["agent"]
    provider = dsh["deepseek_harness_provider"].strip()
    if not provider or len(provider) > 64 or not provider[0].islower() or not provider[0].isascii() or any(
            not (char.isascii() and (char.islower() or char.isdigit() or char in "_-")) for char in provider):
        raise ValueError("DeepSeek Harness Provider 须为小写字母开头的标识符")
    dsh["deepseek_harness_provider"] = provider
    dsh_model = dsh["deepseek_harness_model"].strip()
    if not dsh_model or len(dsh_model) > 200 or any(ord(char) < 32 for char in dsh_model):
        raise ValueError("DeepSeek Harness Model 须为 1–200 个字符")
    dsh["deepseek_harness_model"] = dsh_model
    profile = dsh["deepseek_harness_profile"].strip()
    if (not profile or len(profile) > 64 or not profile[0].isascii() or not profile[0].islower()
            or any(not (char.isascii() and (char.islower() or char.isdigit() or char in "_-"))
                   for char in profile)):
        raise ValueError("DeepSeek Harness Profile 须为小写字母开头的标识符")
    dsh["deepseek_harness_profile"] = profile
    effort = str(dsh.get("deepseek_harness_reasoning_effort") or "").strip()
    if len(effort) > 32 or any(not (char.isascii() and (char.islower() or char.isdigit() or char in "_-"))
                               for char in effort):
        raise ValueError("DeepSeek Harness 推理强度须为空或不超过 32 字的小写标识符")
    dsh["deepseek_harness_reasoning_effort"] = effort
    dsh_url = dsh["deepseek_harness_base_url"].strip()
    if dsh_url:
        parsed_dsh_url = urlsplit(dsh_url)
        try:
            parsed_dsh_url.port
        except ValueError:
            raise ValueError("DeepSeek Harness Base URL 的端口无效") from None
        if (parsed_dsh_url.scheme not in {"http", "https"} or not parsed_dsh_url.hostname
                or parsed_dsh_url.username or parsed_dsh_url.password or parsed_dsh_url.query
                or parsed_dsh_url.fragment or "\\" in dsh_url
                or any(ord(char) < 33 for char in dsh_url)):
            raise ValueError("DeepSeek Harness Base URL 须为不含凭据、查询参数或片段的 HTTP(S) 地址")
        dsh["deepseek_harness_base_url"] = dsh_url.rstrip("/")
    api_key = dsh["deepseek_harness_api_key"]
    if len(api_key) > 8192 or any(ord(char) < 33 or ord(char) > 126 for char in api_key):
        raise ValueError("DeepSeek Harness API Key 须为不含空白的 ASCII 字符")
    dsh_home = dsh["deepseek_harness_dsh_home"].strip().strip('"')
    if len(dsh_home) > 2000 or any(ord(char) < 32 for char in dsh_home):
        raise ValueError("DeepSeek Harness DSH_HOME 须为不超过 2000 字且不含控制字符的路径")
    dsh["deepseek_harness_dsh_home"] = dsh_home
    limits = []
    if len(data["llm"].get("model_limits", [])) > 50 or len(data["llm"].get("model_prices", [])) > 50:
        raise ValueError("模型能力表与价格表各最多 50 条")
    seen_patterns = set()
    for item in data["llm"].get("model_limits", []):
        if not isinstance(item, dict):
            raise ValueError("模型能力表的每一项必须是对象")
        limit = ModelLimit.model_validate(item)
        key = limit.pattern.casefold()
        if key in seen_patterns:
            raise ValueError(f"模型匹配串重复：{limit.pattern}")
        seen_patterns.add(key)
        limits.append(limit.model_dump(exclude={"tool_output_tokens"} if limit.tool_output_tokens is None else set()))
    data["llm"]["model_limits"] = limits
    connections = [ExpertConnection.model_validate(item) for item in data["llm"]["expert_connections"]]
    if len(connections) > 80 or len({item.role for item in connections}) != len(connections):
        raise ValueError("每个专家只可指定一个独立连接，最多 80 项")
    data["llm"]["expert_connections"] = [item.model_dump() for item in connections]
    prices, seen_prices = [], set()
    for item in data["llm"].get("model_prices", []):
        price = ModelPrice.model_validate(item)
        key = (price.base_url, price.model)
        if key in seen_prices:
            raise ValueError("同一服务和模型只能配置一条价格")
        seen_prices.add(key)
        prices.append(price.model_dump())
    data["llm"]["model_prices"] = prices
    if not data["llm"]["model"].strip():
        raise ValueError("请填写大模型名称")
    if data["llm"]["protocol"] not in MODEL_PROTOCOLS:
        raise ValueError("未知的大模型协议")
    if data["llm"]["reasoning_effort"] not in REASONING_EFFORTS:
        raise ValueError("思考强度须为 " + " / ".join(REASONING_EFFORTS))
    fusion = TeamFusionSettings.model_validate(data["llm"]["team_fusion"])
    if fusion.enabled and not (fusion.lead_model and fusion.executor_model):
        raise ValueError("启用专家团混合模式前，请填写领导模型和执行模型")
    data["llm"]["team_fusion"] = fusion.model_dump()
    for group in ("role_models", "task_models"):
        for role, model in data["llm"][group].items():
            if len(model) > 200 or any(ord(c) < 32 for c in model):
                raise ValueError(f"llm.{group}.{role} 须为不超过 200 字的模型名称")
            data["llm"][group][role] = model.strip()
    # Windows Explorer's “copy as path” adds quotes; these are not part of the path.
    for key, value in data["engines"].items():
        data["engines"][key] = value.strip().strip('"').strip()
    from urllib.parse import urlparse
    speech = data["tts"]
    if speech["default"] not in DEFAULTS["tts"].keys() - {"default"}:
        raise ValueError("未知的语音生成服务商")
    for provider, cfg in speech.items():
        if provider == "default":
            continue
        for key, value in cfg.items():
            cfg[key] = value.strip()
        if cfg["base_url"]:
            try:
                cfg["base_url"] = service_endpoint(cfg["base_url"])
            except ValueError:
                raise ValueError("语音服务地址须为不含凭据和查询参数的完整 HTTP(S) 地址") from None
        if any(ord(char) < 33 or ord(char) > 126 for char in cfg["api_key"]):
            raise ValueError("语音 API Key 须为不含空白的 ASCII 字符")
    from .providers.game_audio import PROVIDERS as audio_providers
    for cfg in data["game_audio"].values():
        for key in cfg:
            cfg[key] = cfg[key].strip()
        if cfg["provider"] not in audio_providers:
            raise ValueError("未知的游戏音频服务商")
        if cfg["base_url"]:
            cfg["base_url"] = service_endpoint(cfg["base_url"])
        if any(ord(char) < 33 or ord(char) > 126 for char in cfg["api_key"]):
            raise ValueError("游戏音频 API Key 须为不含空白的 ASCII 字符")
    for section in (data["llm"], *[v for v in data["image"].values() if isinstance(v, dict)],
                    *[v for v in data["model3d"].values() if isinstance(v, dict)]):
        url = section.get("base_url", "")
        if url and (urlparse(url).scheme not in {"http", "https"} or not urlparse(url).hostname):
            raise ValueError("服务地址须为完整的 http:// 或 https:// URL")
    if data["model3d"]["default"] not in {"parametric", "tripo", "meshy", "hunyuan3d_local"}:
        raise ValueError("未知的生成服务商")
    for kind in ("image", "video"):
        if data[kind]["default"] not in DEFAULTS[kind].keys() - {"default"}:
            raise ValueError("未知的生成服务商")
        cfg = data[kind]["kling"]
        if cfg["base_url"]:
            cfg["base_url"] = service_endpoint(cfg["base_url"].strip())
        cfg["api_key"] = cfg["api_key"].strip()
        if any(ord(char) < 33 or ord(char) > 126 for char in cfg["api_key"]):
            raise ValueError("可灵 API Key 须为不含空白的 ASCII 字符")
        models = {"kling-4.0", "kling-4.0-flash"} if kind == "video" else {"kling-4.0"}
        if cfg["model"] not in models:
            raise ValueError("请选择支持的可灵模型：" + "、".join(sorted(models)))
    if (data["image"]["qwen_maas"]["edit_model"] not in {"qwen_image_edit", "qwen-image-edit-2509"}
            or data["image"]["qwen_maas"]["model"] != "qwen-image"
            or data["video"]["vidu"]["model"] not in {"turbo", "pro"}
            or data["video"]["pixverse"]["model"] != "v6"):
        raise ValueError("请选择已支持的华为云图片或视频型号")
    return data


def home() -> Path:
    root = Path(os.environ.get("RUOJING_HOME") or Path(__file__).resolve().parents[2] / "storage")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _merge(base: dict, patch: dict, keep_masked: bool) -> dict:
    out = copy.deepcopy(base)
    # Credentials belong to the endpoint where the user supplied them. Enforce
    # this here, not just in the settings form (imports and direct API writes too).
    if keep_masked and "base_url" in patch and "api_key" in base:
        old_url = str(base.get("base_url", "")).strip().rstrip("/")
        new_url = str(patch["base_url"]).strip().rstrip("/")
        if old_url != new_url:
            out["api_key"] = ""
            # 视觉模型名同样属于旧服务（默认 qwen-vl-max 只在百炼可用）；未随地址一起指定时改为沿用主模型。
            if "vision_model" in base and "vision_model" not in patch:
                out["vision_model"] = ""
    if keep_masked and "oauth_provider" in patch and patch["oauth_provider"] != base.get("oauth_provider") and "api_key" in base:
        out["api_key"] = ""
    if keep_masked and "provider" in base and patch.get("provider", base["provider"]) != base["provider"] and "api_key" in base:
        out["api_key"] = ""
    for key, value in patch.items():
        if keep_masked and key == "expert_connections" and isinstance(value, list):
            # Lists replace atomically. A masked or omitted key carries over only
            # for the same role and endpoint, independent of ordering.
            saved = {item["role"]: item for item in base.get(key, [])}
            rows = []
            for item in value:
                if not isinstance(item, dict):
                    raise ValueError("专家连接须为对象")
                previous = saved.get(item.get("role")) if isinstance(item.get("role"), str) else None
                rows.append(_merge(previous or {"api_key": ""}, {"protocol": "openai", **item}, keep_masked=True))
            out[key] = rows
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value, keep_masked)
        elif keep_masked and key in SECRET_KEYS and value == MASK:
            continue
        else:
            out[key] = value
    return out


def _mask(value):
    if isinstance(value, dict):
        return {k: (MASK if item else "") if k in SECRET_KEYS else _mask(item) for k, item in value.items()}
    if isinstance(value, list):
        return [_mask(item) for item in value]
    return value


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or home() / "settings.json"
        self._lock = threading.Lock()
        stored = json.loads(self.path.read_text("utf-8")) if self.path.is_file() else {}
        _drop_removed_agent_keys(stored)
        # Keep a custom character limit from an older installation until explicitly opted in.
        agent = stored.get("agent", {})
        if isinstance(agent, dict) and agent.get("context_budget", 160000) != 160000:
            agent.setdefault("auto_compact_token_limit", 0)
        self._data = _merge(DEFAULTS, stored, keep_masked=False)
        self._redact = SecretFilter(settings_secrets(self._data, SECRET_KEYS))
        self.cloud = CloudConnection(self.path.parent)

    def redact(self, text):
        return self.cloud.redact(self._redact(text))

    def get(self, dotted: str, default=None):
        node = self._data
        parts = dotted.split(".")
        if parts[0] == "llm":
            node = self.cloud.configure(node["llm"])
            parts = parts[1:]
        elif parts[:2] in (["image", "qwen_maas"], ["video", "vidu"], ["video", "pixverse"]):
            node = self.cloud.media_config(node[parts[0]][parts[1]])
            parts = parts[2:]
        for part in parts:
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str, *, custom=False) -> dict:
        section = self._data.get(name, {})
        return copy.deepcopy(self.cloud.configure(section) if name == "llm" and not custom else section)

    def masked(self) -> dict:
        # Lists (including memory entries) must not expose mutable settings state.
        return copy.deepcopy(_mask(self._data))

    def update(self, patch: dict) -> dict:
        with self._lock:
            data = validate_settings(_merge(self._data, patch, keep_masked=True))
            llm = data["llm"]
            mode = llm["reasoning_effort"]
            if mode in RESPONSES_MODES:
                profile = model_profile(llm["model"], llm["model_limits"]) or {}
                if (not supports_responses_mode(llm, llm["model"], mode)
                        or profile.get("tools") is False or profile.get("reasoning") is False):
                    if "reasoning_effort" in patch.get("llm", {}):
                        raise ValueError("请使用支持该模式的 OpenAI Responses 模型，并允许工具和思考控制。持续推理仅适用于 GPT-6.3 Astra。")
                    # Switching the main model/connection must not re-enable an expensive mode later.
                    llm["reasoning_effort"] = "auto"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
            os.replace(tmp, self.path)
            self._redact = SecretFilter(settings_secrets(data, SECRET_KEYS))
            self._data = data
        return self.masked()


def source_dir(settings: "Settings", key: str, env: str) -> Path | None:
    """Explicit setting, then env var; None when neither names an existing directory."""
    for value in (settings.get(key, ""), os.environ.get(env, "")):
        value = (value or "").strip().strip('"').strip()
        if value and Path(value).expanduser().is_dir():
            return Path(value).expanduser()
    return None


def find_executable(configured: str, env: str, names: list[str], candidates: list[str] = (), *,
                    resolve_hint: Callable[[Path], Path | None] | None = None) -> str | None:
    """Explicit setting, then env var, then PATH, then well-known install locations."""
    for value in (configured, os.environ.get(env, "")):
        if value:
            path = resolve_hint(Path(value)) if resolve_hint else Path(value)
            if path and path.is_file():
                return str(path)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for candidate in candidates:
        path = Path(candidate)
        matches = sorted(Path(path.anchor).glob(str(path.relative_to(path.anchor))), reverse=True) \
            if "*" in candidate else [path]
        for match in matches:
            if match.is_file():
                return str(match)
    return None
