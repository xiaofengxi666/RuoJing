"""Executed by Blender's --python in a new GUI; arguments after -- are JSON data."""
import json
from pathlib import Path
import sys
import time
import traceback


def main():
    config = json.loads(sys.argv[sys.argv.index("--") + 1])
    status = Path(config["status"])

    def report(**value):
        pending = status.with_suffix(".tmp")
        pending.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        pending.replace(status)

    try:
        import bpy
        import addon_utils

        if bpy.app.background:
            raise RuntimeError("实时通道需要 Blender GUI，不能使用后台模式")
        addon = Path(config["addon"])
        sys.path.insert(0, str(addon.parent))
        # Enable only for this session; never save preferences or replace installed files.
        module = addon_utils.enable(addon.stem, default_set=False, persistent=True)
        if module is None:
            raise RuntimeError("无法加载 DSH Blender Bridge，请查看日志（包括 requests 等依赖是否缺失）")
        deadline = time.monotonic() + 75

        def connect():
            try:
                if bpy.context.scene is None or not bpy.context.window_manager.windows:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待 Blender 窗口和场景超时")
                    return 0.25
                for scene in bpy.data.scenes:
                    scene.dshbb_port = config["port"]
                    scene.dshbb_auto_start_server = True
                server = getattr(bpy.types, "dshbb_server", None)
                if not server or not server.running:
                    # The same operator as the N-panel's Connect button.
                    bpy.ops.dshbb.start_server()
                server = getattr(bpy.types, "dshbb_server", None)
                if not server or not server.running or server.port != config["port"]:
                    raise RuntimeError(f"Bridge 无法监听本机端口 {config['port']}，请检查端口占用")
                report(ok=True, port=config["port"])
            except Exception as error:
                traceback.print_exc()
                report(ok=False, error=str(error))
            return None

        # Set the requested port before the addon's own deferred auto-start timer fires.
        for scene in bpy.data.scenes:
            scene.dshbb_port = config["port"]
        bpy.app.timers.register(connect, first_interval=0.1)
    except Exception as error:
        traceback.print_exc()
        report(ok=False, error=str(error))


if __name__ == "__main__":
    main()
