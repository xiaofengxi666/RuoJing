"""若境随安装包分发的 mcp-for-blender 启动器。

上游项目：mcp-for-blender 2.2.2（MIT，见同目录 LICENSE）。
内置 Python 带 ``python._pth``，不会读取 PYTHONPATH，因此这里把包目录显式加入
sys.path 后再进入上游的 server.main()。

Blender 端需要启用随包的插件：blender_mcp/bundled/addon.py。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from blender_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()
