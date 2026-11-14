"""User-declared model limits and capability checks; no provider claims are inferred."""


class ModelCapabilityError(ValueError):
    pass


def model_profile(model, rows=()):
    name = (model or "").casefold()
    return next((row for row in rows or () if isinstance(row, dict)
                 and (pattern := str(row.get("pattern") or "").strip().casefold()) and pattern in name), None)


def has_images(messages):
    return any(isinstance(message.get("content"), list) and any(
        isinstance(part, dict) and part.get("type") in {"image", "image_url", "input_image"}
        for part in message["content"]) for message in messages)


def prepare_request(config, messages, tools=None, *, model=None, max_tokens=None, reasoning_effort=None,
                    escalated=False):
    name = model or config["model"]
    profile = model_profile(name, config.get("model_limits")) or {}
    has_tools = tools or any(message.get("role") == "tool" or message.get("tool_calls") for message in messages)
    if has_tools and profile.get("tools") is False:
        raise ModelCapabilityError(f"模型 {name} 已配置为不支持工具调用；请在模型设置中更换模型或修正能力声明。")
    images = has_images(messages)
    if images and profile.get("vision") is False:
        raise ModelCapabilityError(f"模型 {name} 已配置为不支持图片；请配置支持视觉的模型。")
    effort = reasoning_effort or config.get("reasoning_effort", "auto")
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
    return limit, effort
