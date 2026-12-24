"""Build the public GamePlay connector from an explicit file list, without starting Core."""
import asyncio
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SLUG = "ruojing-gameplay-mcp"
SOURCE = ROOT / "integrations" / SLUG
TOOLS = ("game_preview", "game_use", "game_frame", "game_check_rules", "game_delivery", "verify_game", "get_run")
MANIFEST = json.loads((SOURCE / "manifest.json").read_text("utf-8"))
VERSION = MANIFEST["version"]
PACKAGE = f"{SLUG}-{VERSION}"


def tool_catalog():
    """Freeze the same nested input schemas as the full MCP, without bundling the workspace runtime."""
    if __name__ == "__main__":
        sys.path.insert(0, str(ROOT / "core"))
    from ruojing.mcp_server import create_server

    # Registration only. Never read credentials from the build machine or make Core requests.
    available = {tool.name: tool for tool in asyncio.run(create_server(client=object()).list_tools())}
    catalog = []
    for name in TOOLS:
        item = available[name].model_dump(mode="json", by_alias=True, exclude_none=True)
        schema = item["inputSchema"]
        schema["additionalProperties"] = False
        fields = schema["properties"]
        if "project_id" in fields:
            fields["project_id"].update(pattern="^prj_[A-Za-z0-9_]+$", description="若境现有项目编号")
        if name == "game_frame":
            fields["evidence_id"].update(pattern="^pt_[a-f0-9]{32}$")
            fields["frame"].update(minimum=0, maximum=7)
        if name == "get_run":
            fields["run_id"].update(pattern="^run_[a-f0-9]{12,32}$")
            item["description"] = "Poll a verify_game run by id. Check game_delivery for the final verdict."
        if name == "verify_game":
            item["description"] += " May incur model costs. Reuse request_id only for identical retries."
        catalog.append(item)
    return catalog


def build_package() -> bytes:
    if MANIFEST["id"] != SLUG or MANIFEST["package_type"] != "mcp":
        raise ValueError("连接器名称或类型与发布清单不一致")
    hub = {
        "name": SLUG, "version": VERSION, "runtime": {"type": "agent-mcp"},
        "display_name": MANIFEST["display_name"]["zh"], "description": MANIFEST["display_description"]["zh"],
        "metadata": {"author": "若境 RuoJing contributors", "tags": [tag["zh"] for tag in MANIFEST["tags"]]},
    }
    files = {name: (SOURCE / name).read_bytes() for name in (
        "manifest.json", "mcp.json", "token-schema.json", "README.md", "server.py", "requirements.txt")}
    # Only placeholders may enter the published environment, even after local setup.
    servers = json.loads(files["mcp.json"])["mcpServers"]
    fields = json.loads(files["token-schema.json"])["fields"]
    keys = {"RUOJING_CORE_URL", "RUOJING_AUTH_TOKEN"}
    if (list(servers) != [SLUG] or servers[SLUG]["env"] != {key: "$" + "{" + key + "}" for key in keys}
            or {f["key"] for f in fields} != keys
            or any(field.keys() & {"value", "default", "defaultValue"} for field in fields)):
        raise ValueError("请只使用声明的连接参数占位符，发布包不能包含实际配置")
    files["tools.json"] = (json.dumps(tool_catalog(), ensure_ascii=False, indent=2) + "\n").encode()
    files["icon.png"] = (ROOT / "web/public/logo.png").read_bytes()
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["NOTICE"] = "若境 RuoJing GamePlay MCP\nCopyright 2026 若境 RuoJing contributors\nApache-2.0\nhttps://atomgit.com/xiaofengxi/RuoJing\n".encode()
    entries = {"plugin.yaml": yaml.safe_dump(hub, allow_unicode=True, sort_keys=False).encode()}
    entries.update({f"{SLUG}/{name}": data for name, data in files.items()})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(f"{PACKAGE}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            if info.file_size > 50 * info.compress_size:
                raise ValueError(f"超过 Agentic Hub 单文件压缩比上限 {name}")
    return output.getvalue()


if __name__ == "__main__":
    raw = build_package()
    target = ROOT / "dist/openjiuwen" / f"{PACKAGE}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    print(f"{target}\nSHA-256 {hashlib.sha256(raw).hexdigest()}")
