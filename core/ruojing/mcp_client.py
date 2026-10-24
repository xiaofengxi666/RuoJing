"""Small MCP client for stdio and Streamable HTTP tool servers.

Connections are scoped to one discovery/call, so disabling an extension takes
effect on the next call and cancelled tasks do not leave a server process behind.
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
from contextlib import asynccontextmanager

import httpx

from . import __version__
from .engines.base import _kill_tree

LIMIT = 2_000_000
PROTOCOL = "2025-03-26"
# Third-party tool servers must not inherit creator or cloud credentials from the
# shell that launched the desktop app. Explicit config["env"] values still win.
SENSITIVE_ENV = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE", re.IGNORECASE)
SENSITIVE_ENV_NAMES = {"SSH_AUTH_SOCK", "GPG_AGENT_INFO", "KRB5CCNAME"}


class MCPError(ValueError):
    pass


class MCPTimeout(MCPError, TimeoutError):
    """Keep timeouts typed through API and tool-registry boundaries."""


def approval_fingerprint(config, name, arguments):
    # Bind a one-call decision to both the operation and the actual connection,
    # including auth changes. Only the digest is persisted; never the credentials.
    target = {key: config.get(key) for key in ("id", "transport", "url", "command", "args", "env", "headers")}
    payload = json.dumps([target, name, arguments], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def child_env(config: dict) -> dict:
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in SENSITIVE_ENV_NAMES and not SENSITIVE_ENV.search(key)}
    env.update(config.get("env") or {})
    return env


def checked(message):
    if "error" in message:
        # A server error may echo credentials. Keep the message out of API responses and logs,
        # but keep the numeric JSON-RPC code so the model can correct its arguments.
        error = message.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        suffix = f"（错误码 {code}）" if type(code) is int else ""
        raise MCPError(f"MCP 服务返回协议错误{suffix}，请检查工具参数或服务配置")
    return message.get("result", {})


async def _stop(process) -> None:
    """先礼后兵：POSIX 给整个进程组 3 秒正常退出，Windows 直接结束进程树（父进程退出后就找不到子进程了）。"""
    if os.name == "nt":
        if process.returncode is None:
            _kill_tree(process.pid)
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 3)
        except TimeoutError:
            pass
        _kill_tree(process.pid)  # 主进程已退出时，仍清理留在进程组里的孙进程
    await process.wait()


@asynccontextmanager
async def peer(config):
    if config["transport"] == "stdio":
        # 独立进程组，结束时连同 npx → node 这类孙进程一起清理。
        options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == "nt" else {"start_new_session": True})
        env = child_env(config)
        # Windows 上 npx/uvx 是 .cmd，需按 PATHEXT 解析成完整路径才能直接启动。
        command = shutil.which(config["command"], path=env.get("PATH")) or config["command"]
        process = await asyncio.create_subprocess_exec(
            command, *config["args"], stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env=env, limit=LIMIT, **options)

        async def send(message):
            process.stdin.write((json.dumps(message) + "\n").encode())
            await process.stdin.drain()
            if "id" not in message:
                return {}
            for _ in range(1000):
                line = await process.stdout.readline()
                if not line:
                    raise MCPError("MCP 进程已退出，请检查命令与参数")
                try:
                    response = json.loads(line)
                except ValueError:
                    continue  # 服务把日志或空行打到 stdout 时跳过，而不是让整次调用失败
                if not isinstance(response, dict):
                    continue
                if "method" in response and "id" in response:
                    process.stdin.write((json.dumps({"jsonrpc": "2.0", "id": response["id"],
                        "error": {"code": -32601, "message": "Client capability not supported"}}) + "\n").encode())
                    await process.stdin.drain()
                elif response.get("id") == message["id"]:
                    return checked(response)
            raise MCPError("MCP 返回的通知过多")
        try:
            yield send
        finally:
            await _stop(process)
    else:
        headers = {**config["headers"], "Accept": "application/json, text/event-stream"}
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            async def send(message):
                def received(item):
                    result = checked(item)
                    if message.get("method") == "initialize" and result.get("protocolVersion"):
                        headers["MCP-Protocol-Version"] = result["protocolVersion"]
                    return result
                async with client.stream("POST", config["url"], headers=headers, json=message) as response:
                    response.raise_for_status()
                    if session := response.headers.get("mcp-session-id"):
                        headers["Mcp-Session-Id"] = session
                    if "id" not in message:
                        return {}
                    if "text/event-stream" in response.headers.get("content-type", ""):
                        size, data = 0, []
                        async for line in response.aiter_lines():
                            size += len(line)
                            if size > LIMIT:
                                raise MCPError("MCP 响应过大")
                            if line.startswith("data:"):
                                data.append(line[5:].lstrip())
                            elif not line and data:
                                item = json.loads("\n".join(data))
                                data = []
                                if item.get("id") == message["id"]:
                                    return received(item)
                        raise MCPError("MCP 未返回请求结果")
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > LIMIT:
                            raise MCPError("MCP 响应过大")
                        chunks.append(chunk)
                    result = json.loads(b"".join(chunks))
                    if result.get("id") != message["id"]:
                        raise MCPError("MCP 响应编号不匹配")
                    return received(result)
            try:
                yield send
            finally:
                if "Mcp-Session-Id" in headers:
                    try:
                        await client.delete(config["url"], headers=headers, timeout=2)
                    except httpx.HTTPError:
                        pass


async def exchange(config, method, params=None):
    try:
        async with asyncio.timeout(60), peer(config) as send:
            initial = await send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "ruojing", "version": __version__}}})
            if initial.get("protocolVersion") not in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}:
                raise MCPError("MCP 协议版本不受支持")
            config_version = initial["protocolVersion"]
            await send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            result = await send({"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}})
            if method == "tools/list":
                found = list(result.get("tools", []))
                cursor, seen = result.get("nextCursor"), set()
                while cursor and len(found) < 100:
                    if cursor in seen:
                        raise MCPError("MCP 分页游标重复")
                    seen.add(cursor)
                    result = await send({"jsonrpc": "2.0", "id": len(seen) + 2, "method": method, "params": {"cursor": cursor}})
                    found.extend(result.get("tools", []))
                    cursor = result.get("nextCursor")
                return {"tools": found[:100], "truncated": bool(cursor) or len(found) > 100, "protocol": config_version}
            return result
    except asyncio.CancelledError:
        raise
    except MCPError:
        raise
    except TimeoutError:
        raise MCPTimeout("MCP 调用超时（上限 60 秒），执行结果未确认，请先检查实际状态") from None
    except httpx.TimeoutException:
        raise MCPTimeout("MCP 传输超时，执行结果未确认，请先检查实际状态与网络") from None
    except httpx.HTTPStatusError as error:
        raise MCPError(f"MCP 服务返回 HTTP {error.response.status_code}，请检查服务地址与鉴权") from None
    except httpx.HTTPError as error:
        raise MCPError(f"MCP 传输失败（{type(error).__name__}），请检查服务地址、命令、鉴权和网络") from None
    except Exception:
        raise MCPError("MCP 连接或调用失败，请检查服务地址、命令、鉴权和网络（超时上限 60 秒）") from None
