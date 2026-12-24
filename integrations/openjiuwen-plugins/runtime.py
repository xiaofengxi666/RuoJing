"""Runtime shared by the two native plugins. Each ZIP contains only its own tools."""
import json
import os
import re

import httpx
from jsonschema import Draft202012Validator
from openjiuwen.core.foundation.tool import Tool, ToolCard


def _connection():
    url = os.environ.get("RUOJING_CORE_URL", "http://127.0.0.1:8765").rstrip("/")
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})", url)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("RUOJING_CORE_URL 仅接受本机 Core 地址，例如 http://127.0.0.1:8765")
    token = os.environ.get("RUOJING_AUTH_TOKEN", "")
    if not re.fullmatch(r"[!-~]{32,}", token):
        raise ValueError("请在受信任的本机宿主环境配置 RUOJING_AUTH_TOKEN，请勿在对话中提供令牌。")
    return url, token


async def _request(name, params):
    method, route, path_keys, timeout = ENDPOINTS[name]
    url, token = _connection()
    args = params.copy()
    path = {key: args.pop(key) for key in path_keys}
    # Path values are limited to typed identifiers even if a host modifies the tool card.
    if any(not re.fullmatch(r"[a-z]+_[a-zA-Z0-9_]+", value) for value in path.values()):
        raise ValueError("无效的项目或记录编号")
    args.pop("confirmed", None)
    async with httpx.AsyncClient(base_url=url, headers={"Authorization": "Bearer " + token},
                                 trust_env=False, follow_redirects=False, timeout=timeout) as client:
        kwargs = {"json": args} if method == "POST" else {}
        if name == "lab_report" and args.get("evaluation_id"):
            kwargs["params"] = {"evaluation_id": args["evaluation_id"]}
        response = await client.request(method, route.format(**path), **kwargs)
    if not response.is_success:
        status = response.status_code
        reason = "本机 Core 请求失败，请检查安装版本和项目。"
        if status in (401, 403):
            reason = "本机创作授权无效，请检查启动环境。"
        elif status in (400, 404, 409, 422):
            try:
                detail = response.json().get("detail")
                if isinstance(detail, str):
                    reason = detail.replace(token, "[redacted]")[:500]
                elif isinstance(detail, list):
                    reason = "请检查输入字段 " + ", ".join(str(e.get("loc")) for e in detail[:5])
            except (ValueError, AttributeError):
                pass
        return {"ok": False, "http_status": status, "error": reason}
    return {"ok": True, "data": _project_result(name, response.json(), params)}


async def _invoke(name, inputs):
    if not isinstance(inputs, dict) or not inputs:
        return {"ok": False, "error": "请按工具定义提供必要参数。"}
    try:
        json.dumps(inputs, allow_nan=False)
        problem = next(Draft202012Validator(SCHEMAS[name]).iter_errors(inputs), None)
        if problem:
            key = ".".join(str(p) for p in problem.absolute_path)
            if problem.validator == "required":
                key = next((p for p in problem.validator_value if p not in problem.instance), key)
            return {"ok": False, "error": f"请检查参数 {key or 'inputs'}（{problem.validator}）"}
        if name in OFFLINE:
            return {"ok": True, "data": OFFLINE[name](inputs)}
        return await _request(name, inputs)
    except httpx.TimeoutException:
        return {"ok": False, "error": "Core 请求超时。操作结果未知，请先查看当前状态，避免重复提交。"}
    except httpx.HTTPError:
        return {"ok": False, "error": "无法访问本机若境 Core，请检查服务和端口。"}
    except json.JSONDecodeError:
        return {"ok": False, "error": "Core 响应格式无效，请核对服务版本。"}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except (KeyError, TypeError, AttributeError, OverflowError):
        return {"ok": False, "error": "输入或返回数据与当前插件版本不匹配。"}
