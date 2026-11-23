"""Local stdio fixture serving the bundled Blender MCP App with two deterministic screenshots."""
import base64
import json
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
URI = "ui://mcp-for-blender/viewport-v2"
MIME = "text/html;profile=mcp-app"


def respond(method, params):
    if method == "initialize":
        assert "io.modelcontextprotocol/ui" in params["capabilities"]["extensions"]
        return {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}, "resources": {}}}
    if method == "tools/list":
        return {"tools": [{"name": "get_viewport_screenshot", "title": "Blender 视口", "_meta": {"ui": {"resourceUri": URI}}},
                          *[{"name": name, "_meta": {"ui": {"visibility": ["app"]}}}
                            for name in ("viewport_capture", "viewport_latest")]]}
    if method == "resources/read":
        assert params["uri"] == URI
        html = ROOT / "integrations/mcp-for-blender/blender_mcp/apps/viewport.html"
        return {"contents": [{"uri": URI, "mimeType": MIME, "text": html.read_text("utf-8")}]}
    assert method == "tools/call"
    name = params["name"]
    if name == "viewport_latest":
        return {"content": []}
    assert name in ("get_viewport_screenshot", "viewport_capture")
    capture = name == "viewport_capture"
    image = "star-spirit-night.webp" if capture else "star-spirit.webp"
    with Image.open(ROOT / "web/public" / image) as source, BytesIO() as png:
        source.thumbnail((256, 256))
        source.save(png, format="PNG")
        data = base64.b64encode(png.getvalue()).decode("ascii")
    return {"content": [{"type": "image", "mimeType": "image/png", "data": data}],
            "structuredContent": {"seq": 2 if capture else 1, "file": "fixture.blend", "source": "user" if capture else "model"}}


for line in sys.stdin:
    message = json.loads(line)
    if "id" in message:
        result = respond(message["method"], message.get("params", {}))
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
        if message["method"] != "initialize":
            break  # The client opens a fresh stdio connection for each exchange.
