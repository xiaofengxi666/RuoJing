import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest

from ruojing import mcp_client
from ruojing.mcp_client import MCPError, checked, child_env


def test_protocol_error_keeps_the_code_but_not_the_server_message():
    with pytest.raises(MCPError) as error:
        checked({"error": {"code": -32602, "message": "api_key=sk-secret"}})
    assert "-32602" in str(error.value)
    assert "sk-secret" not in str(error.value)


def test_child_env_scrubs_secrets_but_keeps_explicit_values(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-parent")
    monkeypatch.setenv("ALIPAY_PRIVATE_KEY", "merchant-private")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("PATH", "/usr/bin")

    env = child_env({"env": {"MCP_TOKEN": "explicit"}})

    assert "OPENAI_API_KEY" not in env
    assert "ALIPAY_PRIVATE_KEY" not in env
    assert "SSH_AUTH_SOCK" not in env
    assert env.get("PATH") == "/usr/bin"
    assert env["MCP_TOKEN"] == "explicit"


def test_exchange_reports_timeout_without_leaking_details(monkeypatch):
    @asynccontextmanager
    async def slow_peer(config):
        raise TimeoutError()
        yield

    monkeypatch.setattr(mcp_client, "peer", slow_peer)
    with pytest.raises(MCPError) as error:
        asyncio.run(mcp_client.exchange({"transport": "http"}, "tools/list"))
    assert "超时" in str(error.value)
    assert isinstance(error.value, TimeoutError)
    assert "可重试" not in str(error.value)


def test_exchange_classifies_transport_errors(monkeypatch):
    @asynccontextmanager
    async def broken_peer(config):
        raise httpx.ConnectError("boom")
        yield

    monkeypatch.setattr(mcp_client, "peer", broken_peer)
    with pytest.raises(MCPError) as error:
        asyncio.run(mcp_client.exchange({"transport": "http"}, "tools/list"))
    assert "传输失败" in str(error.value)
    assert "boom" not in str(error.value)
