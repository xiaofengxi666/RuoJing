import asyncio
import json
import sys

import pytest

from ruojing.egress_proxy import (
    EgressProxy,
    WebsitePolicy,
    is_public_ip,
    proxy_environment,
)
from ruojing.runtime.permissions import HOST_TOOLS
from ruojing.runtime.tools import ToolContext, registry


@pytest.mark.parametrize("addr", [
    "127.0.0.1", "10.0.0.1", "100.64.0.1", "169.254.169.254", "192.168.1.1",
    "192.0.2.1", "198.18.0.1", "224.0.0.1", "::1", "::ffff:10.0.0.1",
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::10.0.0.1",
    "fc00::1", "fe80::1", "2001:db8::1",
])
def test_rejects_non_public_ips(addr):
    assert not is_public_ip(addr)


@pytest.mark.parametrize("addr", ["8.8.8.8", "1.1.1.1", "::ffff:8.8.8.8", "2606:4700:4700::1111"])
def test_allows_public_ips(addr):
    assert is_public_ip(addr)


def test_website_policy_domain_matching():
    policy = WebsitePolicy.from_csv("*.example.com, api.github.com", "secret.example.com")
    assert policy.allows("example.com")
    assert policy.allows("docs.example.com")
    assert policy.allows("API.GITHUB.COM")
    assert not policy.allows("secret.example.com")
    assert not policy.allows("notexample.com")


def _send_raw(addr, payload: bytes) -> bytes:
    async def run():
        reader, writer = await asyncio.open_connection(addr[0], addr[1])
        writer.write(payload)
        await writer.drain()
        data = await asyncio.wait_for(reader.read(4096), 5.0)
        writer.close()
        return data
    return asyncio.run(run())


def test_egress_proxy_enforces_credentials_policy_and_public_ip():
    async def scenario():
        async def upstream_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
            writer.close()

        upstream = await asyncio.start_server(upstream_handler, "127.0.0.1", 0)
        up_port = upstream.sockets[0].getsockname()[1]

        async def fake_resolver(host, port):
            if host == "ssrf.example.com":
                return ["169.254.169.254"]
            return ["93.184.216.34"]

        async def fake_connector(ip, port):
            assert ip == "93.184.216.34"
            return await asyncio.open_connection("127.0.0.1", up_port)

        policy = WebsitePolicy.from_csv("*.example.com")
        proxy = EgressProxy(policy, resolver=fake_resolver, connector=fake_connector)
        addr = await proxy.start()
        try:
            cred = proxy.mint_call_credential("call:1")
            auth = cred.proxy_authorization()

            # Missing auth -> 407
            r1 = await _send_raw_async(addr, b"GET http://api.example.com/ HTTP/1.1\r\nHost: api.example.com\r\n\r\n")
            assert r1.startswith(b"HTTP/1.1 407")

            # Policy deny -> 403
            r2 = await _send_raw_async(
                addr,
                f"GET http://evil.org/ HTTP/1.1\r\nHost: evil.org\r\nProxy-Authorization: {auth}\r\n\r\n".encode(),
            )
            assert r2.startswith(b"HTTP/1.1 403")

            # Private IP resolved -> 403
            r3 = await _send_raw_async(
                addr,
                f"GET http://ssrf.example.com/ HTTP/1.1\r\nHost: ssrf.example.com\r\nProxy-Authorization: {auth}\r\n\r\n".encode(),
            )
            assert r3.startswith(b"HTTP/1.1 403")

            # Allowed domain + public IP -> 200
            r4 = await _send_raw_async(
                addr,
                f"GET http://api.example.com/ HTTP/1.1\r\nHost: api.example.com\r\nProxy-Authorization: {auth}\r\n\r\n".encode(),
            )
            assert b"HTTP/1.1 200 OK" in r4 and r4.endswith(b"ok")

            # Revoked credential -> 407
            assert proxy.revoke_credential(cred)
            r5 = await _send_raw_async(
                addr,
                f"GET http://api.example.com/ HTTP/1.1\r\nHost: api.example.com\r\nProxy-Authorization: {auth}\r\n\r\n".encode(),
            )
            assert r5.startswith(b"HTTP/1.1 407")
            assert proxy.metrics.allowed == 1
            assert proxy.metrics.denied_policy == 1
            assert proxy.metrics.denied_address == 1
            assert proxy.metrics.denied_auth == 2
        finally:
            await proxy.close()
            upstream.close()
            await upstream.wait_closed()

    async def _send_raw_async(addr, payload: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(addr[0], addr[1])
        writer.write(payload)
        await writer.drain()
        chunks = []
        while True:
            part = await asyncio.wait_for(reader.read(4096), 5.0)
            if not part:
                break
            chunks.append(part)
        writer.close()
        return b"".join(chunks)

    asyncio.run(scenario())


def test_host_run_command_mints_and_revokes_egress_credential(services, tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_EGRESS_PROXY_DOMAINS", "example.com")
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("egress", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_egress", active_call_key="1:0", permission_mode="full")
    captured_env = {}

    async def spy(command, **options):
        from ruojing.process_env import child_environment
        captured_env.update(child_environment(options.get("env")))
        return 0, "ok"

    monkeypatch.setattr("ruojing.tools.host_access.run_process", spy)

    async def scenario():
        try:
            ok, out = await registry.call(
                ctx, "host_run_command", {"command": f"{sys.executable} -V", "description": "test", "cwd": str(tmp_path)},
                sorted(HOST_TOOLS),
            )
            assert ok, out.text
            assert "HTTP_PROXY" in captured_env and "127.0.0.1:" in captured_env["HTTP_PROXY"]
            assert svc.egress_proxy is not None
            # Credential must be revoked after the tool call finishes.
            assert svc.egress_proxy.credentials._calls == {}
        finally:
            if svc.egress_proxy is not None:
                await svc.egress_proxy.close()

    asyncio.run(scenario())


def test_http_mcp_client_uses_call_scoped_egress_proxy(services, monkeypatch):
    from ruojing.mcp_client import peer
    from ruojing.runtime.egress_scope import managed_egress

    monkeypatch.setenv("RUOJING_EGRESS_PROXY_DOMAINS", "mcp.example")
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("MCP 出站代理", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="mcp_egress", active_call_key="3:0", permission_mode="full")
    captured = {}

    class Client:
        def __init__(self, **options):
            captured.update(options)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("ruojing.mcp_client.httpx.AsyncClient", Client)

    async def scenario():
        try:
            async with managed_egress(svc, "mcp_call_tool", ctx, {"name": "read"}):
                async with peer({"transport": "http", "url": "https://mcp.example/mcp", "headers": {}}):
                    pass
                assert "rjpx_" in captured["proxy"]
                from ruojing.mcp_client import child_env
                child = child_env({"env": {"MCP_TOKEN": "explicit"}})
                assert child["HTTP_PROXY"] == captured["proxy"]
                assert child["MCP_TOKEN"] == "explicit"
            assert svc.egress_proxy.credentials._calls == {}
            assert svc.egress_proxy._deciders == {}
        finally:
            await svc.egress_proxy.close()

    asyncio.run(scenario())


def test_unlisted_domain_is_held_for_call_decision_before_dns():
    async def scenario():
        resolved = []
        held = asyncio.Event()
        answer = asyncio.Event()

        async def upstream_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
            writer.close()

        upstream = await asyncio.start_server(upstream_handler, "127.0.0.1", 0)
        up_port = upstream.sockets[0].getsockname()[1]

        async def fake_resolver(host, port):
            resolved.append(host)
            return ["93.184.216.34"]

        async def fake_connector(ip, port):
            assert ip == "93.184.216.34"
            return await asyncio.open_connection("127.0.0.1", up_port)

        proxy = EgressProxy(WebsitePolicy.from_csv("allowed.example"), resolver=fake_resolver,
                            connector=fake_connector, hold_timeout=2)
        addr = await proxy.start()
        cred = proxy.mint_call_credential("run:call")

        async def decider(host):
            assert host == "new.example:80"
            held.set()
            await answer.wait()
            return True

        proxy.register_call_decider(cred.tag, decider, call_key="run:call")

        async def request():
            reader, writer = await asyncio.open_connection(*addr)
            writer.write((f"GET http://new.example/ HTTP/1.1\r\nHost: new.example\r\n"
                          f"Proxy-Authorization: {cred.proxy_authorization()}\r\n\r\n").encode())
            await writer.drain()
            response = await reader.read()
            writer.close()
            return response

        pending = asyncio.create_task(request())
        try:
            await asyncio.wait_for(held.wait(), 1)
            assert resolved == []
            answer.set()
            response = await asyncio.wait_for(pending, 2)
            assert b"HTTP/1.1 200 OK" in response
            assert resolved == ["new.example"]
        finally:
            if not pending.done():
                pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            await proxy.close()
            upstream.close()
            await upstream.wait_closed()

    asyncio.run(scenario())


def test_live_card_decision_is_bound_to_one_running_call(services, monkeypatch):
    from urllib.parse import urlsplit
    from ruojing.process_env import child_environment

    monkeypatch.setenv("RUOJING_EGRESS_PROXY_DOMAINS", "allowed.example")
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("外联审批", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="egress_run", task_id="task", active_call_key="2:0",
                      permission_mode="full")
    records = []
    ctx.record_permission = records.append
    calls = []
    async def command(*args, **kwargs):
        calls.append(True)
        url = urlsplit(child_environment()["HTTP_PROXY"])
        reader, writer = await asyncio.open_connection(url.hostname, url.port)
        writer.write(f"CONNECT new.example:443 HTTP/1.1\r\nHost: new.example\r\nProxy-Authorization: Bearer {url.password}\r\n\r\n".encode())
        await writer.drain()
        response = await reader.read()
        writer.close()
        return 0, response.decode() + url.password
    monkeypatch.setattr("ruojing.tools.host_access.run_process", command)

    async def scenario():
        with svc.bus.subscribe(pid) as events:
            pending = asyncio.create_task(registry.call(ctx, "host_run_command",
                {"command": "echo ok", "description": "test"}, sorted(HOST_TOOLS)))
            async with asyncio.timeout(3):
                event = await events.get()
                while event["type"] != "permission.live":
                    event = await events.get()
                card, = event["data"]["cards"]
                assert card["detail"] == "未放行域名 new.example:443" and card["call_id"] == "2:0"
                assert not svc.live_permissions.resolve("other_run", card["id"], "allow")
                assert svc.live_permissions.resolve(ctx.run_id, card["id"], "deny")
                assert not svc.live_permissions.resolve(ctx.run_id, card["id"], "allow")
                ok, output = await pending
                assert calls == [True] and ok and "403" in output.text
                assert "[REDACTED]" in output.text
                assert not svc.live_permissions.cards(ctx.run_id)
                assert not svc.egress_proxy.credentials._calls
                assert records[-1]["actor"] == "user" and records[-1]["decision"] == "deny"
        await svc.egress_proxy.close()
    asyncio.run(scenario())


def test_egress_approval_is_bound_to_the_authority_and_port(services, monkeypatch):
    from ruojing.runtime.egress_scope import EgressCall

    monkeypatch.setenv("RUOJING_EGRESS_PROXY_DOMAINS", "allowed.example")
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("出站审批范围", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="scope_run", task_id="task", active_call_key="4:0",
                      permission_mode="full")
    records = []
    ctx.review_permission_grants = lambda: records
    prompted = []

    class LivePermissions:
        async def request(self, _ctx, tool, detail, *, target, scope, timeout):
            prompted.append(detail)
            records.append({"actor": "user", "decision": "allow", "scope": "call",
                            "tool": tool, "target": target})
            return "allow"

    svc.live_permissions = LivePermissions()

    async def scenario():
        call = EgressCall(svc, "host_run_command", ctx, {"command": "curl https://new.example"}, None)
        assert await call.approve("new.example:443")
        assert await call.approve("new.example:443")
        assert await call.approve("new.example:8443")

    asyncio.run(scenario())
    assert prompted == ["未放行域名 new.example:443", "未放行域名 new.example:8443"]
    assert records[0]["target"] != records[1]["target"]
