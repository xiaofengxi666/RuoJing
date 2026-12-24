"""Model window estimates and user-declared request capabilities."""
import json
import re
from typing import Literal, get_args
from urllib.parse import urlsplit


CANVAS_MODEL_TIERS = {"fast": "routing", "balanced": "focused", "quality": "complex"}
ResponsesMode = Literal["ultra", "persistent"]
ReasoningEffort = Literal["auto", "off", "low", "medium", "high", "max", ResponsesMode]
RESPONSES_MODES = get_args(ResponsesMode)
REASONING_EFFORTS = get_args(ReasoningEffort)
_ASTRA_RELAYS = {"8888.name", "api.orange30.top"}
MAAS_FLASH = "deepseek-v4.1-flash-1017"


def reasoning_protocol(base_url: str, model: str, protocol: str = "openai", *, managed=False) -> str | None:
    endpoint, name = urlsplit(base_url), model.strip().lower()
    host = endpoint.hostname
    # MaaS standard V2 only. Other compatible endpoints can have different thinking controls.
    maas_v2 = (endpoint.scheme == "https"
               and endpoint.netloc.lower() in {"api.modelarts-maas.com", "api.modelarts-maas.com:443"}
               and endpoint.path.rstrip("/") == "/v2" and not endpoint.query and not endpoint.fragment)
    if protocol == "openai" and name == MAAS_FLASH and (managed or maas_v2):
        return "maas"
    if managed:
        return None
    if protocol == "openai" and host == "api.deepseek.com" and name == "deepseek-flash":
        return "deepseek"
    if host == "api.openai.com" or host in _ASTRA_RELAYS:
        if protocol in {"openai", "openai_responses"} and name in {"gpt-6.2-astra", "gpt-6.3-astra"}:
            return "openai"
        if protocol == "openai_responses" and name in {"gpt-6.1-sol", "gpt-6.2-sol"}:
            return "openai"
    return None


def supports_responses_mode(config, model, mode):
    if config.get("managed_cloud") or config.get("protocol") != "openai_responses":
        return False
    if reasoning_protocol(config.get("base_url", ""), model, config["protocol"]) != "openai":
        return False
    return mode == "ultra" or (mode == "persistent" and model.strip().lower() == "gpt-6.3-astra")


def relay_rejected_mode(url, mode, status, text):
    """Only negotiate on a parameter rejection, before any streamed work."""
    host = urlsplit(url).hostname
    if host not in _ASTRA_RELAYS or status not in {400, 422} or mode not in RESPONSES_MODES:
        return False
    try:
        payload = json.loads(text)
    except ValueError:
        return False
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict) or error.get("type") != "invalid_request_error":
        return False
    message = str(error.get("message") or "").lower()
    param = str(error.get("param") or "").lower()
    if error.get("code") not in (None, "", "unsupported_parameter", "unknown_parameter", "unsupported_value"):
        return False
    # This relay returns the same opaque 400 even for a single hosted clock tool.
    if (host == "api.orange30.top" and status == 400 and not param and not error.get("code")
            and message == "the request parameters are invalid. please check the error code and parameter."):
        return True
    feature = (r"\b(?:clock|reasoning\.experimental(?:\.persistent)?|persistent)\b" if mode == "persistent"
               else r"\b(?:multi_agent|responses_multi_agent)\b")
    return bool(re.search(feature, f"{param} {message}") and (
        error.get("code") or re.search(r"unsupported|not supported|does not support|unknown|unrecognized|not allowed", message)))


def openai_effort(base_url, model, effort):
    if effort == "off":
        # Only the existing 6.2 Astra relays accept none. GPT-6 rejects it on the official API.
        legacy = urlsplit(base_url).hostname in _ASTRA_RELAYS and model.strip().lower() == "gpt-6.2-astra"
        return "none" if legacy else "low"
    return "max" if effort == "ultra" else effort


def select_model(cfg, role, purpose="task", *, tier=None, override=None, fusion=None, supervision=False):
    """Return the request model and the setting responsible for it."""
    if cfg.get("managed_cloud"):
        return cfg["model"], "llm.model"
    if fusion:
        if purpose == "summary":
            return fusion["executor_model"], "llm.team_fusion.executor_model"
        if role in {"producer", "qa"} or supervision:
            return fusion["lead_model"], "llm.team_fusion.lead_model"
    if override:
        return override, "canvas.node.model"
    if fusion:
        return fusion["executor_model"], "llm.team_fusion.executor_model"
    if purpose not in {"summary", "canvas"}:
        for entry in cfg.get("expert_connections", ()):
            if entry["role"] == role:
                return entry["model"], f"llm.expert_connections.{role}"
    if purpose != "summary" and role not in {"qa", "playtester"}:
        category = "routing" if purpose == "routing" else tier
        if category in {"routing", "focused", "complex"} and (name := cfg.get("task_models", {}).get(category, "").strip()):
            return name, f"llm.task_models.{category}"
    group = ("summary" if purpose == "summary" else "canvas" if purpose == "canvas"
             else "engineer" if role.endswith("_engineer") or role == "agent"
             else "qa" if role in {"qa", "playtester"} else role)
    if name := cfg.get("role_models", {}).get(group, "").strip():
        return name, f"llm.role_models.{group}"
    return cfg["model"], "llm.model"


def connection_config(cfg, source):
    """Resolve the private request configuration from the selected setting."""
    if source.startswith("llm.expert_connections."):
        role = source.rsplit(".", 1)[1]
        entry = next(row for row in cfg["expert_connections"] if row["role"] == role)
        return {**cfg, "model": entry["model"], "base_url": entry["base_url"], "api_key": entry["api_key"],
                "protocol": entry.get("protocol", "openai")}
    return cfg


class ModelCapabilityError(ValueError):
    code = "model_capability"


class ModelContextError(ModelCapabilityError):
    code = "context_limit"


def estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    ascii_chars = len(text) if text.isascii() else sum(ord(char) < 128 for char in text)
    return max(1, round(ascii_chars / 4 + (len(text) - ascii_chars) / 1.5))


def message_tokens(message) -> int:
    total = 4
    content = message.get("content")
    if isinstance(content, str):
        total += estimate_text_tokens(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                total += (1500 if part.get("type") in {"image_url", "image", "input_image"}
                          else estimate_text_tokens(str(part.get("text") or "")))
    total += estimate_text_tokens(str(message.get("reasoning_content") or ""))
    # Native image references are attached at send time; reserve their cost while they are still in history.
    total += 1500 * len(message.get("_images") or ())
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        total += estimate_text_tokens(str(function.get("name", ""))) + estimate_text_tokens(str(function.get("arguments", "")))
    return total


def calibrated_tokens(total, factor) -> int:
    return max(1, round(total * max(0.1, factor))) if total else 0


def estimate_tokens(messages, tools=None, factor=1.0) -> int:
    total = sum(message_tokens(message) for message in messages)
    if tools:
        total += estimate_text_tokens(json.dumps(tools, ensure_ascii=False))
    return calibrated_tokens(total, factor)


def window_margin(window):
    return min(1024, window // 32)


def model_profile(model, rows=()):
    name = (model or "").casefold()
    return next((row for row in rows or () if isinstance(row, dict)
                 and (pattern := str(row.get("pattern") or "").strip().casefold()) and pattern in name), None)


# Match complete model identifiers. An arbitrary relay alias, text-only sibling
# or an unknown model must not receive a screenshot as a capability probe.
_VISUAL_MODEL = re.compile(
    r"(?:gpt-4o(?:-mini)?|gpt-4\.1(?:-mini|-nano)?|gpt-5(?:\.[1-9])?(?:-mini|-nano)?|o3|o4-mini"
    r"|claude-3(?:-[57])?-(?:haiku|sonnet|opus)|claude-(?:sonnet|opus|haiku)-4(?:-[0-9])?"
    r"|gemini-(?:1\.5|2\.[05]|3(?:\.1)?)-(?:pro|flash|flash-lite)"
    r"|qwen-vl-(?:max|plus)|qwen(?:2(?:\.5)?|3)-vl-(?:plus|max|\d+b(?:-a\d+b)?-instruct)"
    r"|qwen3\.5-(?:plus|flash|max))"
    r"(?:-latest|-\d{4}-?\d{2}-?\d{2})?", re.I)


def model_vision(model, rows=()):
    """Return True, an explicit False, or None when the capability is unknown."""
    declared = (model_profile(model, rows) or {}).get("vision")
    if isinstance(declared, bool):
        return declared
    if _VISUAL_MODEL.fullmatch((model or "").strip()):
        return True
    return None


# 按顺序做包含匹配，先匹配先生效。新一代模型的窗口取自 FreeHand session.py 的 CONTEXT_WINDOWS
#（MIT，只取数值，未复制代码；其来源为 2026-10/11 的 /models 返回与各家文档），没有逐一向服务商实测；
# 网关限制更低时由用户能力表或服务端报告的窗口覆盖。
MODEL_CONTEXT_WINDOWS = (
    ("deepseek-flash", 1_048_576), ("deepseek-v4", 1_048_576), ("1m", 1_000_000),
    ("256k", 256_000), ("200k", 200_000),
    ("gpt-6.3-astra", 1_050_000), ("gpt-6.2", 1_050_000), ("gpt-6.1-terra", 1_050_000),
    ("gpt-6.1-sol", 500_000), ("gpt-6", 272_000),
    ("gpt-5.6", 272_000),
    ("claude-fable-5", 1_000_000), ("claude-opus-5", 1_000_000), ("claude-sonnet-5", 1_000_000),
    ("claude-haiku-5", 1_000_000), ("claude-opus-4-6", 1_000_000), ("claude-opus-4-7", 1_000_000),
    ("claude-opus-4-8", 1_000_000), ("claude-sonnet-4-6", 1_000_000),
    ("gemini-2.5", 1_048_576), ("gemini-3", 1_048_576), ("gemini-4", 1_048_576),
    ("kimi-k3", 1_048_576), ("kimi-k2.", 262_144),
    ("qwen4-max", 1_000_000), ("qwen3.8", 1_000_000),
    ("glm-5.3", 1_048_576), ("glm-5", 200_000), ("glm-4.7", 200_000),
    ("minimax-m3", 1_000_000), ("grok-4.5", 500_000), ("grok-4.6", 500_000), ("grok-4.7", 500_000), ("grok-4", 256_000),
    ("claude-", 200_000), ("gpt-5", 256_000),
    ("o3", 200_000), ("o4", 200_000), ("128k", 128_000), ("gpt-4o", 128_000),
    ("qwen", 128_000), ("deepseek", 64_000), ("glm-4", 128_000), ("kimi", 128_000),
    ("moonshot-v1-128k", 128_000), ("moonshot-v1-32k", 32_000), ("moonshot-v1-8k", 8_192),
    ("32k", 32_000), ("16k", 16_000), ("8k", 8_192),
)


def model_context_window(model: str | None, default: int = 128_000, overrides=(), *, reported=None) -> int:
    if override := model_profile(model, overrides):
        try:
            limit = max(4_096, int(override["context_window"]))
            return min(limit, reported) if reported else limit
        except (KeyError, TypeError, ValueError):
            pass
    name = (model or "").casefold()
    limit = next((limit for pattern, limit in MODEL_CONTEXT_WINDOWS if pattern in name), None)
    if reported:
        return min(limit, reported) if limit else reported
    return limit or default


def has_images(messages):
    return any(isinstance(message.get("content"), list) and any(
        isinstance(part, dict) and part.get("type") in {"image", "image_url", "input_image"}
        for part in message["content"]) for message in messages)


def request_model(config, messages, model=None):
    if config.get("managed_cloud"):
        if config.get("vision_model") and has_images(messages):
            return config["vision_model"]
        return config["model"]
    return model or config["model"]


def prepare_request(config, messages, tools=None, *, model=None, max_tokens=None, reasoning_effort=None,
                    escalated=False, token_factor=1.0, reported_window=None):
    name = request_model(config, messages, model)
    profile = model_profile(name, config.get("model_limits")) or {}
    has_tools = tools or any(message.get("role") == "tool" or message.get("tool_calls") for message in messages)
    if has_tools and profile.get("tools") is False:
        raise ModelCapabilityError(f"模型 {name} 已配置为不支持工具调用；请在模型设置中更换模型或修正能力声明。")
    images = has_images(messages)
    if images and profile.get("vision") is False:
        raise ModelCapabilityError(f"模型 {name} 已配置为不支持图片；请配置支持视觉的模型。")
    effort = reasoning_effort or config.get("reasoning_effort", "auto")
    # An expert, vision or summary route can use a different model and protocol from the main one.
    if effort in RESPONSES_MODES:
        if not supports_responses_mode(config, name, effort):
            effort = "auto"
        elif profile.get("tools") is False:
            raise ModelCapabilityError(f"模型 {name} 已配置为不支持工具，无法使用 Ultra 或持续推理。")
    if profile.get("reasoning") is False:
        if effort not in {"auto", "off"}:
            raise ModelCapabilityError(f"模型 {name} 已配置为不支持思考控制；请关闭指定思考强度或更换模型。")
        effort = "off"
    limit = int(config.get("max_tokens", 8192))
    if escalated:
        # 截断恢复的请求可以超过常规上限，但不超过用户设置的截断后上限和下面的模型能力表。
        limit = max(limit, int(config.get("truncation_max_tokens", 0) or 0))
    if max_tokens is not None:
        limit = min(limit, int(max_tokens))
    if profile.get("max_output"):
        limit = min(limit, int(profile["max_output"]))
    if window := model_context_window(name, default=0, overrides=config.get("model_limits"), reported=reported_window):
        room = window - window_margin(window) - estimate_tokens(messages, tools, max(1.0, token_factor))
        if room < min(limit, 256):
            raise ModelContextError(f"模型 {name} 的 {window} Token 窗口无法容纳本次输入和回答，请精简任务或工具，或改用更大窗口。")
        limit = min(limit, room)
    return limit, effort
