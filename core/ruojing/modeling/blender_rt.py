"""Blender GUI 实时通道：对接项目内置 dsh-blender-plugin 的独立后端
（runtime/server.mjs，BSD-3-Clause）。

只通过其 HTTP 接口调用。后端由项目内置运行时提供，Blender GUI 与 addon
可由 blender_gui 启动并自动连接：
Blender GUI + DSH Blender Bridge addon（TCP 9876）← server.mjs（HTTP 9877）← 本客户端。
端口沿用插件自己的 DSH_BLENDER_HTTP_PORT，两边配置同源。

与 blender.py 的区别：blender.py 起 headless 进程、只接受 JSON 参数；这里会把代码送进用户正在
运行的 Blender 执行（blender_rt_do），属于用户主动开启的高权限通道。
"""
import asyncio
import json
import os
from urllib.parse import unquote

import httpx

DEFAULT_PORT = 9877
# server.mjs 按 plugin-pid-<pid> 探活回收租约：若境退出后，残留的写租约会被自动释放。
HOLDER = f"plugin-pid-{os.getpid()}"
SETUP_HINT = ("请在「我的扩展 → 内置扩展 → Blender 实时通道」点击「启动并连接 Blender」。"
              "桌面应用会自动启动后端；开发环境可运行 integrations/dsh-blender-plugin/start-server.mjs。"
              "若未找到 Blender，请在设置中填写路径。详见 docs/dsh-blender-setup.md")


class BlenderRTError(RuntimeError):
    pass


class BlenderBackendUnavailable(BlenderRTError):
    """No HTTP connection: an explicit start action may bootstrap the backend."""


def backend_url() -> str:
    port = os.environ.get("DSH_BLENDER_HTTP_PORT", "").strip() or DEFAULT_PORT
    return f"http://127.0.0.1:{port}"


class BlenderRT:
    def __init__(self, base_url: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = (base_url or backend_url()).rstrip("/")
        self._transport = transport  # 测试注入

    async def _request(self, method: str, path: str, *, timeout: float = 60, **kwargs) -> httpx.Response:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=self._transport,
                                         trust_env=False) as client:
                return await client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise BlenderRTError(f"Blender 实时通道响应超时（{path}）") from None
        except httpx.ConnectError as error:
            raise BlenderBackendUnavailable(f"无法连接 Blender 实时通道后端 {self.base_url}：{error}。{SETUP_HINT}") from None
        except httpx.HTTPError as error:
            raise BlenderRTError(f"无法连接 Blender 实时通道后端 {self.base_url}：{error}。{SETUP_HINT}") from None

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        try:
            data = response.json()
        except ValueError:
            raise BlenderRTError(f"后端返回了非 JSON 内容（HTTP {response.status_code}）") from None
        if response.status_code == 409:
            raise BlenderRTError(f"Blender 写通道被其他会话占用（{data.get('holder')}），请稍后再试")
        return data

    async def diagnostics(self, *, timeout: float = 30) -> dict:
        response = await self._request("GET", "/doctor", timeout=timeout)
        data = self._json(response)
        if response.status_code != 200 or not isinstance(data, dict):
            raise BlenderRTError("Blender 后端诊断接口不可用，请重启桌面应用")
        return data

    async def doctor(self) -> dict:
        """addon 未连接或主线程被占用时抛错，错误里带后端给出的修法。"""
        data = await self.diagnostics()
        addon = data.get("addon") or {}
        if not data.get("ok") or addon.get("kind") != "ok":
            detail = addon.get("summary") or data.get("error") or addon.get("kind") or "未知状态"
            fix = addon.get("fix") or SETUP_HINT
            raise BlenderRTError(f"Blender 未就绪：{detail}。处理：{fix}")
        return addon

    async def image(self, *, size: int = 560, view: dict | None = None) -> bytes:
        """不给 view 时截当前视口；给 view（from/look_at/lens/ortho/…）时从临时视角出图，不改场景。"""
        if view:
            response = await self._request("POST", "/view", json={**view, "max_size": size}, timeout=120)
        else:
            response = await self._request("GET", "/frame.png", params={"size": size}, timeout=60)
        if response.headers.get("content-type", "").startswith("image/png"):
            return response.content
        data = self._json(response)
        raise BlenderRTError(f"截图失败：{data.get('error') or response.status_code}")

    async def capture_evidence(self, *, size: int = 768, view: dict | None = None) -> tuple[bytes, dict]:
        """Get image and observed view metadata from the same capture, avoiding a latest-frame race."""
        response = await self._request("POST", "/view", json={**view, "max_size": size}, timeout=120) if view else await self._request(
            "GET", "/frame.png", params={"size": size, "evidence": "1"}, timeout=120)
        if response.status_code != 200 or not response.headers.get("content-type", "").startswith("image/png"):
            data = self._json(response)
            raise BlenderRTError(f"截图失败：{data.get('error') or response.status_code}")
        try:
            meta = json.loads(unquote(response.headers.get("x-dsh-evidence", "{}")))
            if not isinstance(meta, dict):
                raise ValueError()
        except (ValueError, TypeError):
            meta = {}
        return response.content, meta or {"available": False, "reason": "实时后端未返回实际相机参数，请更新后端"}

    async def wait_until_idle(self, *, timeout_s: float = 5) -> None:
        """Use the backend's in-flight counter before recovering an uncertain edit.

        This endpoint reads existing state; it neither runs Blender code nor
        captures an image or registers a host UI watcher. A screenshot alone
        does not settle a timed-out write.
        """
        deadline = asyncio.get_running_loop().time() + timeout_s
        while (remaining := deadline - asyncio.get_running_loop().time()) > 0:
            response = await self._request("GET", "/health", timeout=min(2, remaining))
            data = self._json(response)
            if response.status_code != 200 or not isinstance(data, dict) or type(data.get("blender_quiet")) is not bool:
                raise BlenderRTError("实时后端不能确认在途操作状态，请更新后端后再恢复场景观察。")
            if data.get("ok") is True and data["blender_quiet"] is True:
                return
            await asyncio.sleep(min(0.1, max(0, deadline - asyncio.get_running_loop().time())))
        raise BlenderRTError("Blender 仍有在途操作或尚未稳定；请等待完成后重新观察，暂不导出。")

    async def scene_state(self) -> dict:
        """Current scene identity and GUI event version; never inferred from /health."""
        response = await self._request("GET", "/scene/state", timeout=7)
        data = self._json(response)
        state = data.get("state") if isinstance(data, dict) else None
        if (response.status_code != 200 or not isinstance(data, dict) or data.get("ok") is not True or not isinstance(state, dict)
                or type(state.get("schema")) is not int or state["schema"] != 1 or state.get("scope") != "local_gui_events"
                or any(not isinstance(state.get(key), str) or not state[key] for key in ("session", "scene", "mode"))
                or any(type(state.get(key)) is not int or state[key] < 0 for key in ("revision", "file_generation"))):
            raise BlenderRTError("无法确认当前场景版本，请更新实时后端和 Blender Bridge 插件并重新连接。")
        return state

    async def act(self, code: str, *, timeout_s: float = 120) -> dict:
        """在 Blender 主线程执行代码；执行异常以 error/traceback 字段返回，由调用方决定如何呈现。"""
        response = await self._request("POST", "/act", timeout=timeout_s + 15,
                                       json={"code": code, "timeoutMs": int(timeout_s * 1000), "holder": HOLDER})
        data = self._json(response)
        if not data.get("ok") and not data.get("executed") and data.get("errorKind") != "execution":
            raise BlenderRTError(f"代码未能送达 Blender：{data.get('error') or '未知错误'}")
        return data

    async def plan(self, op: str, args: dict | None = None, *, timeout_s: float = 300) -> object:
        response = await self._request("POST", "/plan", timeout=timeout_s,
                                       json={"op": op, "args": args or {}, "holder": HOLDER})
        data = self._json(response)
        if not data.get("ok"):
            raise BlenderRTError(f"操作 {op} 失败：{data.get('error') or '未知错误'}")
        return data.get("result")

    async def export_glb(self, path: str, *, selection_only: bool = False) -> None:
        """把当前场景导出为 glb。路径经 json.dumps 变成合法的 Python 字符串字面量，不做文本拼接。"""
        code = ("import bpy\n"
                f"bpy.ops.export_scene.gltf(filepath={json.dumps(path)}, export_format='GLB', "
                f"use_selection={bool(selection_only)!r}, export_apply=True)\n")
        result = await self.act(code, timeout_s=300)
        if result.get("error"):
            raise BlenderRTError(f"导出 glb 失败：{result['error']}\n{(result.get('traceback') or '')[-1500:]}")
