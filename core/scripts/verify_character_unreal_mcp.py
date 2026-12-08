"""Discover the installed Unreal MCP through the real extension API; no tools/call."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time


def verify(editor, output):
    output.mkdir(parents=True, exist_ok=False)
    config = output / "Config"
    config.mkdir()
    (config / "DefaultEngine.ini").write_text("[HTTPServer.Listeners]\nDefaultBindAddress=127.0.0.1\n", encoding="utf-8")
    project = output / "McpProof.uproject"
    project.write_text(json.dumps(dict(FileVersion=3, Plugins=[dict(Name="ModelContextProtocol", Enabled=True)])), encoding="utf-8")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    token = secrets.token_urlsafe(32)
    os.environ.update(RUOJING_HOME=str(output / "data"), RUOJING_AUTH_TOKEN=token,
        RUOJING_CREATOR_HOSTS="127.0.0.1,localhost,::1,testserver")
    os.environ.pop("RUOJING_ORDERS_DIR", None)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fastapi.testclient import TestClient
    from ruojing.app import app
    from ruojing.process_env import child_environment
    from ruojing.sandbox import kill_tree, popen

    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client, (output / "stdout.log").open("wb") as log:
        entry = client.post("/api/extensions/mcp", json=dict(name="Unreal MCP", description="Isolated discovery proof", roles=["modeler"],
            transport="http", url=f"http://127.0.0.1:{port}/mcp", enabled=False, trusted=False))
        assert entry.status_code == 201, entry.text
        server_id = entry.json()["id"]
        child = popen([str(editor), str(project), "-unattended", "-nullrhi", "-nosplash", "-nosound", "-RenderOffscreen",
            "-NoSourceControl", "-ModelContextProtocolStartServer", f"-ModelContextProtocolPort={port}", f"-abslog={output / 'editor.log'}"],
            stdout=log, stderr=subprocess.STDOUT, env=child_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=os.name != "nt")
        try:
            deadline = time.monotonic() + 180
            while True:
                if child.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Isolated Unreal MCP did not start; see editor.log")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(.25)
            response = client.post(f"/api/extensions/mcp/{server_id}/test")
            assert response.is_success, response.text
            discovery = response.json()
            tools = [tool["name"] for tool in discovery["tools"]]
            assert "list_toolsets" in tools, tools
            after = next(item for item in client.get("/api/extensions/mcp").json() if item["id"] == server_id)
            assert not after["enabled"] and not after["trusted"]
            proof = dict(protocol=discovery["protocol"], tools=tools, enabled=after["enabled"], trusted=after["trusted"], tool_calls=0)
            (output / "proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
            print(json.dumps(proof))
        finally:
            if os.name == "nt" or child.poll() is None:
                asyncio.run(kill_tree(child))
            child.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify(args.editor.resolve(), args.output.resolve())
