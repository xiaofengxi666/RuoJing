import asyncio
import sys

import pytest

from ruojing.runtime.codex_app_server import (
    CodexAppServerClosedError,
    CodexAppServerProtocolError,
    CodexAppServerRpcError,
    CodexAppServerTransport,
)


FAKE_APP_SERVER = r'''
import json
import sys
import threading
import time

write_lock = threading.Lock()

def write(message):
    with write_lock:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()

def respond(message):
    method = message["method"]
    params = message.get("params") or {}
    if method == "hang":
        return
    if method == "fail":
        write({"jsonrpc": "2.0", "id": message["id"],
               "error": {"code": -32000, "message": "expected failure"}})
        return
    if method == "without_version":
        write({"id": message["id"], "result": {"value": "accepted"}})
        return
    if method == "malformed":
        with write_lock:
            sys.stdout.write("not-json\n")
            sys.stdout.flush()
        return
    if method == "trigger_server_request":
        write({"jsonrpc": "2.0", "id": "server-request-1",
               "method": "host/echo", "params": {"value": "from-server"}})
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"server_request": "sent"}})
        return
    if method == "trigger_notification":
        write({"jsonrpc": "2.0", "method": "server/event", "params": params})
        return
    if method == "trigger_notifications":
        write({"jsonrpc": "2.0", "method": "server/event", "params": {"value": "first"}})
        write({"jsonrpc": "2.0", "method": "server/event", "params": {"value": "second"}})
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"sent": True}})
        return
    if method == "delay":
        time.sleep(params.get("delay", 0))
    write({"jsonrpc": "2.0", "id": message["id"],
           "result": {"method": method, "value": params.get("value")}})

for raw in sys.stdin:
    message = json.loads(raw)
    if message.get("method") == "exit":
        break
    if "method" not in message:
        write({"jsonrpc": "2.0", "method": "server/request-result", "params": message})
        continue
    if "id" not in message:
        respond({"method": message["method"], "params": message.get("params")})
    else:
        threading.Thread(target=respond, args=(message,), daemon=True).start()
'''


@pytest.fixture
def fake_app_server(tmp_path):
    script = tmp_path / "fake_app_server.py"
    script.write_text(FAKE_APP_SERVER, encoding="utf-8")
    return (sys.executable, "-u", str(script))


def test_concurrent_requests_correlate_out_of_order_responses(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            slow, fast = await asyncio.gather(
                transport.request("delay", {"value": "slow", "delay": 0.08}),
                transport.request("delay", {"value": "fast", "delay": 0.01}),
            )
            assert slow["value"] == "slow"
            assert fast["value"] == "fast"
        finally:
            await transport.close()

    asyncio.run(run())


def test_notify_and_server_requests_use_registered_callbacks(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        request_seen = asyncio.Event()
        notification_seen = asyncio.Event()
        received = {}

        async def handle_request(method, params):
            received["request"] = (method, params)
            return {"echo": params["value"]}

        async def handle_notification(method, params):
            if method == "server/event":
                received["notification"] = (method, params)
                notification_seen.set()
            elif method == "server/request-result":
                received["request_result"] = params
                request_seen.set()

        transport.register_server_request_handler(handle_request)
        transport.register_notification_handler(handle_notification)
        await transport.start()
        try:
            await transport.notify("trigger_notification", {"value": "notice"})
            await asyncio.wait_for(notification_seen.wait(), timeout=1)
            await transport.request("trigger_server_request", {})

            await asyncio.wait_for(request_seen.wait(), timeout=1)
            assert received["notification"] == ("server/event", {"value": "notice"})
            assert received["request"] == ("host/echo", {"value": "from-server"})
            assert received["request_result"]["result"] == {"echo": "from-server"}

        finally:
            await transport.close()

    asyncio.run(run())


def test_remote_error_is_exposed_as_rpc_error(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            with pytest.raises(CodexAppServerRpcError) as error:
                await transport.request("fail", {})
            assert error.value.code == -32000
            assert error.value.message == "expected failure"
        finally:
            await transport.close()

    asyncio.run(run())


def test_codex_app_server_response_without_jsonrpc_version_is_accepted(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            result = await transport.request("without_version")
            assert result["value"] == "accepted"
        finally:
            await transport.close()

    asyncio.run(run())


def test_notifications_are_delivered_in_jsonl_order(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        received = []

        async def handle_notification(method, params):
            if method == "server/event":
                if params["value"] == "first":
                    await asyncio.sleep(0.03)
                received.append(params["value"])

        transport.register_notification_handler(handle_notification)
        await transport.start()
        try:
            await transport.request("trigger_notifications")
            for _ in range(20):
                if len(received) == 2:
                    break
                await asyncio.sleep(0.01)
            assert received == ["first", "second"]
        finally:
            await transport.close()

    asyncio.run(run())


def test_malformed_message_rejects_pending_request(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            with pytest.raises(CodexAppServerProtocolError, match="malformed"):
                await transport.request("malformed", {})
        finally:
            await transport.close()

    asyncio.run(run())


def test_eof_rejects_pending_request(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            with pytest.raises(CodexAppServerClosedError, match="stdout"):
                await transport.request("exit", {})
        finally:
            await transport.close()

    asyncio.run(run())


def test_wait_closed_wakes_when_app_server_exits(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            await transport.notify("exit")
            with pytest.raises(CodexAppServerClosedError, match="stdout"):
                await asyncio.wait_for(transport.wait_closed(), timeout=1)
        finally:
            await transport.close()

    asyncio.run(run())


def test_request_timeout_does_not_close_transport(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            with pytest.raises(TimeoutError, match="timed out"):
                await transport.request("hang", {}, timeout=0.02)
            result = await transport.request("after-timeout", {"value": "ok"})
            assert result["value"] == "ok"
        finally:
            await transport.close()

    asyncio.run(run())


def test_non_json_params_do_not_leave_a_pending_request(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        try:
            with pytest.raises(ValueError, match="not JSON serializable"):
                await transport.request("invalid", {"value": object()})
            result = await transport.request("valid", {"value": "ok"})
            assert result["value"] == "ok"
        finally:
            await transport.close()

    asyncio.run(run())


def test_only_one_callback_of_each_kind_can_be_registered():
    transport = CodexAppServerTransport((sys.executable, "-c", "pass"))

    async def server_request_handler(method, params):
        return {"method": method, "params": params}

    transport.register_server_request_handler(server_request_handler)
    transport.register_notification_handler(lambda method, params: None)
    with pytest.raises(RuntimeError, match="already registered"):
        transport.register_server_request_handler(server_request_handler)
    with pytest.raises(RuntimeError, match="already registered"):
        transport.register_notification_handler(lambda method, params: None)


def test_close_terminates_owned_child_process(fake_app_server):
    async def run():
        transport = CodexAppServerTransport(fake_app_server)
        await transport.start()
        pid = transport.pid
        assert pid is not None
        await asyncio.gather(transport.close(), transport.close())
        assert transport.returncode is not None

    asyncio.run(run())
