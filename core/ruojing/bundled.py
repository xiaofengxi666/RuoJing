"""随安装包分发的第三方组件路径。

安装版布局：``<安装目录>/mcp-for-blender/mcp_server.py``；
源码运行布局：``<仓库>/integrations/mcp-for-blender/mcp_server.py``。
"""

import os
from pathlib import Path

# core/ruojing/bundled.py -> core/ruojing -> core -> 安装目录（或仓库根目录）
ROOT = Path(__file__).resolve().parents[2]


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
