"""随安装包分发的第三方组件路径。

安装版布局：``<安装目录>/mcp-for-blender/mcp_server.py``；
源码运行布局：``<仓库>/integrations/mcp-for-blender/mcp_server.py``。
"""

import os
import shutil
from pathlib import Path

from .capabilities import MCPInput, engineer_for

# core/ruojing/bundled.py -> core/ruojing -> core -> 安装目录（或仓库根目录）
ROOT = Path(__file__).resolve().parents[2]

PINOC_ID = "mcp-pinoc"
PINOC_URL = "https://pinoc.mcp.viggle.ai/mcp"
PINOC_PACKAGE = "mcp-remote@0.17.1"
GODOT_PACKAGE = "@coding-solo/godot-mcp@0.1.1"
NPM_ARGS = ["--yes", "--prefer-offline", "--registry=https://registry.npmjs.org/"]
NODE_MCP_ENTRIES = {
    GODOT_PACKAGE: "node_modules/@coding-solo/godot-mcp/build/index.js",
    PINOC_PACKAGE: "node_modules/mcp-remote/dist/proxy.js",
}
PINOC_AUTH_SECONDS = 180

MCP_PRESETS = {
    "mcp-godot": MCPInput(
        name="Godot MCP",
        description="通过 Godot 4 命令行检查工程、场景和运行输出。若未自动找到 Godot，可在配置里设置 GODOT_PATH。",
        transport="stdio", command="npx", args=[*NPM_ARGS, GODOT_PACKAGE],
        roles=[engineer_for("godot")],
    ),
    "mcp-cocos": MCPInput(
        name="Cocos MCP",
        description="连接 Cocos Creator 的 Funplay MCP 扩展。启动目标工程后，将 MCP Server 面板显示的项目地址填入配置。",
        url="http://127.0.0.1:28765/",
        roles=[engineer_for("cocos")],
    ),
    "mcp-unreal": MCPInput(
        name="Unreal MCP",
        description="在 Unreal 工程启用 Model Context Protocol 插件并启动其 HTTP 服务。连接地址以编辑器设置为准。",
        url="http://127.0.0.1:8000/mcp",
        roles=["modeler", "motion_designer", engineer_for("unreal")],
    ),
    "mcp-unity": MCPInput(
        name="Unity MCP",
        description="在 Unity 工程安装 MCP for Unity，并在 MCP 窗口选择 HTTP Local、启动服务。连接地址以编辑器显示为准。",
        url="http://127.0.0.1:8080/mcp",
        roles=["modeler", "motion_designer", engineer_for("unity")],
    ),
    PINOC_ID: MCPInput(
        name="PINOC MCP",
        description="浏览 PINOC 动作库并生成 3D 角色、动作和场景。首次测试连接时在浏览器完成 Google 授权。",
        transport="stdio", command="npx",
        args=[*NPM_ARGS, PINOC_PACKAGE, PINOC_URL, "--transport", "http-only",
              "--ipv4", "--auth-timeout", str(PINOC_AUTH_SECONDS)],
        roles=["modeler", "motion_designer"],
    ),
}


def is_pinoc(config: dict) -> bool:
    return (config["transport"] == "stdio" and config["command"] == "npx"
            and config["args"][:5] == [*NPM_ARGS, PINOC_PACKAGE, PINOC_URL])


def node_mcp_command(config: dict, env: dict[str, str]) -> tuple[str, list[str]] | None:
    """Resolve the pinned stdio packages without npm or a download on installed desktops."""
    args = config["args"]
    node_name = "node.exe" if os.name == "nt" else "node"
    if config["command"] == "node" and config.get("catalog_connection"):
        for candidate in (ROOT / "node" / node_name, ROOT / "desktop/.stage/node" / node_name):
            if candidate.is_file():
                return str(candidate), args
    if config["command"] != "npx" or len(args) < 4 or args[:3] != NPM_ARGS:
        return None
    package = args[3]
    entrypoint = NODE_MCP_ENTRIES.get(package)
    if not entrypoint or (package == PINOC_PACKAGE and not is_pinoc(config)):
        return None
    for directory in (ROOT / "node", ROOT / "desktop/.stage/node", ROOT / "desktop"):
        entry = directory / entrypoint
        if entry.is_file():
            node = directory / node_name
            command = str(node) if node.is_file() else shutil.which(node_name, path=env.get("PATH"))
            if command:
                extra = ["--import", (Path(__file__).with_name("pinoc-browser.mjs").as_uri())] if package == PINOC_PACKAGE else []
                return command, [*extra, str(entry), *args[4:]]
    return None


def mcp_for_blender() -> Path | None:
    """返回随包 mcp-for-blender 的启动器；当前构建未携带该组件时返回 None。"""
    override = os.environ.get("RUOJING_MCP_BLENDER", "").strip()
    candidates: list[Path] = []
    if override:
        path = Path(override)
        candidates.append(path / "mcp_server.py" if path.is_dir() else path)
    candidates.append(ROOT / "mcp-for-blender" / "mcp_server.py")
    candidates.append(ROOT / "integrations" / "mcp-for-blender" / "mcp_server.py")
    return next((path for path in candidates if path.is_file()), None)
