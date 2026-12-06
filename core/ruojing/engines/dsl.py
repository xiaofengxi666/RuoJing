"""RuoJing game DSL: compact .rj source compiled ahead of time into engine projects.

The agent writes a small .rj file instead of raw engine code; `rjc` (the TypeScript
compiler in dsl/) type-checks it, normalizes a deterministic IR, and emits
export/web/{index.html,src/main.js,src/rj.js}. Validation is compiler diagnostics
plus the shared Web static checks; `run` compiles then reuses the Web browser smoke
test, and `export` packages the generated Web project. Hand-edits under export/ are
rejected in storage so the experts fix the .rj source rather than generated output.

`export(target="godot")` compiles the same source to a Godot 4 project without any
model call. When Godot is installed it is imported, run headless, and its logic
trace is compared frame by frame with the Web build under one scripted input.

`export(target="cocos")` emits a Cocos Creator 3.8+ project (TS components, code-built
scene, deterministic .meta). With Creator installed it also builds web-desktop;
`core/scripts/verify_dsl_cocos.mjs` additionally boots that build in headless Edge
and compares the 500-frame logic trace with Web. `export(target="unreal")` emits a
UE5 C++ project (RJValue dynamic values, AABB physics, code-built scene) and, when
UE is installed, compiles it with Build.bat. Both report details.verification as
build_passed or generated_unverified."""
import json
import hashlib
import shutil
import uuid
import re
import tempfile
import zipfile
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path

from ..config import find_executable
from ..preview import ordinary_file
from ..storage import write_archive
from ..web_artifact import DSL_WEB as OUT_DIR, public_web_files, staged_web_files
from .base import BuildResult, Engine, error_lines, run_process, write_if_missing, merge_diagnostics, format_diagnostic as _diag_line
from .capabilities import DSL_TARGETS
from .cocos import CocosEngine
from .godot import BENIGN, GodotEngine
from .unreal import UnrealEngine
from .web import WebEngine, three_runtime_paths, vendor_three

ROOT = Path(__file__).resolve().parents[3]
DSL_DIR = ROOT / "dsl"

STARTER_RJ = """game {name} 2d

material PlayerMat {{ color #4f8cff }}
material CoinMat {{ color #f5c542 emission 0.4 }}
material WallMat {{ color #3a3f4b }}

state score: int = 0

sky #0b1020

entity Player {{
  mesh box {{ width 0.9 height 0.9 material PlayerMat }}
  collider box {{ width 0.9 height 0.9 }}
  prop speed: float = 7
  on update {{
    move(input.axis2("move") * speed)
    face(input.axis2("move"))
  }}
  on collide(other: Coin) {{ score += 1; destroy(other) }}
}}

entity Coin {{
  mesh sphere {{ radius 0.35 material CoinMat }}
  collider sphere {{ radius 0.35 trigger }}
}}

entity Wall {{
  mesh box {{ width 1 height 12 material WallMat }}
  collider box {{ width 1 height 12 }}
}}

spawn Player at (0, 0)
spawn Coin scatter {{ count 8 area (-12, -8, 0) to (12, 8, 0) avoid Player 2 }}
spawn Wall at (-7, 0)
spawn Wall at (7, 0)

camera fixed {{ at (0, 0, 0) look (0, 0, 0) fov 60 }}

ui {{
  text "得分: {{score}}" at topLeft size 22 color #fff
  button "重开" at topRight {{ restart() }}
}}

when score >= 8 {{ end(win, "收集完成！") }}
"""

STARTER_RJ_3D = """game {name} 3d

material PlayerMat {{ color #4f8cff }}
material CoinMat {{ color #f5c542 metallic 0.6 emission 0.4 }}
material GroundMat {{ color #3a3f4b }}
state score: int = 0
sky #0b1020

entity Player {{
  mesh capsule {{ radius 0.45 height 1.8 material PlayerMat }}
  collider capsule {{ radius 0.45 height 1.8 }}
  rigidbody {{ freezeRotation }}
  on update {{
    move(input.axis2("move") * 7)
    face(input.axis2("move"))
  }}
  on input("jump") {{ if grounded {{ impulse((0, 8, 0)) }} }}
  on collide(other: Coin) {{ score += 1; destroy(other) }}
}}

entity Coin {{
  mesh sphere {{ radius 0.35 material CoinMat }}
  collider sphere {{ radius 0.35 trigger }}
}}

entity Ground {{
  mesh plane {{ width 30 height 30 material GroundMat }}
  collider plane {{ width 30 height 30 }}
}}

spawn Player at (0, 1, 0)
spawn Coin scatter {{ count 8 area (-9, 0.6, -9) to (9, 0.6, 9) avoid Player 2 }}
spawn Ground at (0, -0.1, 0)
camera follow {{ target Player distance 9 height 7 lerp 8 }}
light sun {{ dir (-0.4, -1, -0.6) color #fff intensity 1 }}
light ambient {{ color #b3c6ff intensity 0.4 }}
ui {{
  text "得分: {{score}} / 方向键移动，空格跳跃" at topLeft size 22 color #fff
  button "重开" at topRight {{ restart() }}
}}
when score >= 8 {{ end(win, "收集完成！") }}
"""


# ---- 生成物 → 作者源码的位置映射（Source Map v3，行级段） --------------------------------------------

_B64V = {c: i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")}

# 栈/日志里出现的生成文件位置：预览 URL（http://127.0.0.1:PORT/p/key/export/web/src/main.js?v=1:12:34）、
# Windows 绝对路径 E:\\x\\export\\web\\src\\main.js:12、file:///E:/x/export/web/src/main.js:12:3、src/main.js:12、
# res://scripts/main.gd:56、scripts/main.gd:56
_GEN_LOC = re.compile(
    r"(?P<path>(?:[a-zA-Z][\w+.-]*://[^\s()'\"\[\]<>]*?)?(?:[A-Za-z]:)?[\w./\\-]*?"
    r"(?:export[\\/]web[\\/])?src[\\/]main\.js(?:\?[^\s:,'()\[\]\"]*)?"
    r"|(?:[a-zA-Z][\w+.-]*://[^\s()'\"\[\]<>]*?)?(?:[A-Za-z]:)?[\w./\\-]*?scripts[\\/]main\.gd"
    r"|res://scripts/main\.gd"
    r"|(?:[a-zA-Z][\w+.-]*://[^\s()'\"\[\]<>]*?)?(?:[A-Za-z]:)?[\w./\\-]*?scripts[\\/]main\.ts"
    r"|(?:[a-zA-Z][\w+.-]*://[^\s()'\"\[\]<>]*?)?(?:[A-Za-z]:)?[\w./\\-]*?RjGame(?:Data)?\.cpp)"
    r"(?::(?P<line>\d+)(?::(?P<col>\d+))?|\((?P<msvc_line>\d+)(?:,\s*(?P<msvc_col>\d+))?\))")


def _vlq_decode(text: str) -> list[int]:
    values, shift, acc = [], 0, 0
    for ch in text:
        digit = _B64V[ch]
        acc |= (digit & 31) << shift
        if digit & 32:
            shift += 5
            continue
        values.append(-(acc >> 1) if acc & 1 else acc >> 1)
        acc = shift = 0
    return values


def _parse_source_map(data: dict, game_dir: Path, map_dir: Path) -> dict[int, list[tuple[int, str, int, int]]]:
    """生成行(1基) -> [(生成列0基, 源相对路径, 源行0基, 源列0基)]"""
    root = map_dir / data.get("sourceRoot", "")
    base = game_dir.resolve()
    sources = []
    for s in data.get("sources", []):
        try:
            sources.append((root / s).resolve().relative_to(base).as_posix())
        except ValueError:
            sources.append(s)
    lines: dict[int, list[tuple[int, str, int, int]]] = {}
    src_i = src_l = src_c = 0
    for n, line in enumerate(data.get("mappings", "").split(";")):
        gen_c = 0
        for seg in line.split(","):
            if not seg:
                continue
            v = _vlq_decode(seg)
            gen_c += v[0]
            if len(v) < 4:
                continue
            src_i += v[1]
            src_l += v[2]
            src_c += v[3]
            lines.setdefault(n + 1, []).append(
                (gen_c, sources[src_i] if 0 <= src_i < len(sources) else "", src_l, src_c))
    return lines


def _pack_source_tree(out: Path, destination: Path, includes: list) -> int:
    """只打源码工程（Source/Config/assets 等指定项），不带 Binaries/library/temp 等引擎缓存。"""
    count = 0
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in includes:
            path = out / item if isinstance(item, str) else Path(item)
            if path.is_file():
                archive.write(path, path.relative_to(out).as_posix())
                count += 1
            elif path.is_dir():
                for file in sorted(path.rglob("*")):
                    if file.is_file() and not file.is_symlink():
                        archive.write(file, file.relative_to(out).as_posix())
                        count += 1
    return count


def _clean_stale_dir(parent: Path, name: str) -> bool:
    """Remove a stale build/export subdirectory strictly inside parent, skipping symlinks."""
    if not parent.exists() or parent.is_symlink():
        return False
    target = parent / name
    if not target.exists() or target.is_symlink() or not target.is_dir():
        return False
    try:
        target.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    shutil.rmtree(target, ignore_errors=True)
    return not target.exists()


def _clean_stale_file(parent: Path, name: str) -> bool:
    """Remove a stale packaged artifact strictly inside parent, skipping symlinks."""
    if not parent.exists() or parent.is_symlink():
        return False
    target = parent / name
    if not target.exists() or target.is_symlink() or not target.is_file():
        return False
    try:
        target.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    try:
        target.unlink()
    except OSError:
        return False
    return True


def _is_refused_overwrite(diags: list[dict], result: dict, raw: str) -> bool:
    if any(isinstance(d, dict) and d.get("code") == "RJD4002" for d in diags):
        return True
    detail = str(result.get("error") or "") if isinstance(result, dict) else ""
    return "RJD4002" in detail or "RJD4002" in raw


class DslEngine(Engine):
    id = "dsl"
    name = "若境 DSL（编译到 Web / Godot / Cocos / UE）"
    guide_file = "dsl.md"
    asset_root = "assets"
    browser_smoke = True  # services._build 在 run() 成功后追加浏览器冒烟

    def __init__(self, settings):
        super().__init__(settings)
        self._web = WebEngine(settings)
        self._godot = GodotEngine(settings)
        self._cocos = CocosEngine(settings)
        self._unreal = UnrealEngine(settings)
        # str(路径) -> ((mtime_ns, size), 解析结果)；生成物重写后自动失效
        self._map_cache: dict[str, tuple] = {}
        self._bot_checks: OrderedDict[Path, tuple[str, BuildResult]] = OrderedDict()

    def _source_map(self, map_path: Path, game_dir: Path) -> dict[int, list[tuple[int, str, int, int]]]:
        try:
            st = map_path.stat()
        except OSError:
            return {}
        key = (st.st_mtime_ns, st.st_size)
        hit = self._map_cache.get(str(map_path))
        if hit and hit[0] == key:
            return hit[1]
        try:
            parsed = _parse_source_map(json.loads(map_path.read_text("utf-8")), game_dir, map_path.parent)
        except (OSError, json.JSONDecodeError, KeyError):
            parsed = {}
        self._map_cache[str(map_path)] = (key, parsed)
        return parsed

    def map_locations(self, game_dir: Path, text: str) -> str:
        """把生成的游戏逻辑与数据文件位置改回 .rj 源位置；未映射处保持原样。"""

        def repl(m: re.Match) -> str:
            name = m.group("path").replace("\\", "/").lower()
            if name.endswith("main.gd"):
                map_path = game_dir / "export" / "godot" / "scripts" / "main.gd.map"
            elif name.endswith("main.ts"):
                map_path = game_dir / "export" / "cocos" / "assets" / "scripts" / "main.ts.map"
            elif name.endswith(("rjgame.cpp", "rjgamedata.cpp")):
                filename = "RjGameData.cpp.map" if name.endswith("rjgamedata.cpp") else "RjGame.cpp.map"
                maps = sorted((game_dir / "export" / "unreal" / "Source").glob(f"*/{filename}"))
                map_path = maps[0] if maps else game_dir / "export" / "unreal" / "Source" / filename
            else:
                map_path = game_dir / OUT_DIR / "src" / "main.js.map"
            lines = self._source_map(map_path, game_dir)
            segs = lines.get(int(m.group("line") or m.group("msvc_line")))
            if not segs:
                return m.group(0)
            column = m.group("col") or m.group("msvc_col")
            col = int(column) - 1 if column else 0
            below = [s for s in segs if s[0] <= col]
            _, source, line, scol = (max(below, key=lambda s: s[0]) if below else segs[0])
            return f"{source}:{line + 1}:{scol + 1}"
        return _GEN_LOC.sub(repl, text)

    def node(self) -> str | None:
        return find_executable(self.settings.get("engines.node_path", ""), "NODE", ["node"])

    def compiler_cmd(self) -> list[str] | None:
        """打包/开发两用：优先 dist 单文件（任意 Node），退回 src（需 Node ≥22.18 直接跑 TS）。"""
        node = self.node()
        if not node:
            return None
        dist = DSL_DIR / "dist" / "rjc.mjs"
        if dist.is_file():
            return [node, str(dist)]
        src = DSL_DIR / "src" / "cli.ts"
        if src.is_file():
            return [node, str(src)]
        return None

    def browser(self) -> str | None:
        return self._web.browser()

    def availability(self) -> tuple[bool, str]:
        if not self.node():
            return False, "未找到 Node（engines.node_path / NODE / PATH）"
        if not self.compiler_cmd():
            return False, f"未找到 DSL 编译器（{DSL_DIR}）"
        godot = "导出后自动运行并比对逻辑轨迹" if self._godot.executable() else "未找到 Godot，导出时只生成不验证"
        cocos = "导出时构建 web-desktop" if self._cocos.executable() else "未找到 Cocos Creator，导出时只生成不验证"
        ue = "导出时用 Build.bat 编译" if self._unreal._batch_file("Build") else "未找到 UE5，导出时只生成不验证"
        return True, ("编译到 Web，预览即编译产物；浏览器冒烟" + ("可用" if self._web.browser() else "不可用")
                      + f"；Godot 4：{godot}；Cocos：{cocos}；UE：{ue}")

    def scaffold(self, game_dir: Path, project: dict) -> None:
        name = json.dumps(project["name"], ensure_ascii=False)
        if not list(game_dir.glob("*.rj.ts")):
            template = STARTER_RJ_3D if project.get("dimension") == "3d" else STARTER_RJ
            write_if_missing(game_dir / "main.rj", template.format(name=name))
        (game_dir / "assets").mkdir(exist_ok=True)

    def preview_path(self, game_dir: Path) -> str | None:
        return (OUT_DIR / "index.html").as_posix() if (game_dir / OUT_DIR / "index.html").is_file() else None

    async def _rjc(self, game_dir: Path, args: list[str]) -> tuple[int, dict, str]:
        cmd = self.compiler_cmd()
        if cmd is None:
            return -1, {"error_code": "DSL_COMPILER_MISSING"}, "未找到 Node 或 DSL 编译器，无法运行 rjc"
        compiler = Path(cmd[-1])
        checks_evidence = args[0] == "bots" and "--reuse-key" in args and compiler.name == "rjc.mjs"
        try:
            before = compiler.stat() if checks_evidence else None
            code, log = await run_process([*cmd, *args], cwd=game_dir, timeout=60 if args[0] == "check" else 120)
            if before is not None:
                # rjc hashes the bundle on disk after Node loads it. A rebuild can change those bytes.
                after = compiler.stat()
                if any(getattr(before, field) != getattr(after, field) for field in ("st_ino", "st_mtime_ns", "st_size")):
                    return -1, {"error_code": "DSL_COMPILER_CHANGED"}, "无头试玩期间编译器已重建，请重新检查"
        except (FileNotFoundError, PermissionError) as error:
            return -1, {"error_code": "DSL_COMPILER_UNAVAILABLE"}, str(error)
        if code == -1:
            return code, {"error_code": "DSL_COMPILER_TIMEOUT"}, log
        try:
            result = json.loads(log)
        except json.JSONDecodeError:
            return code, {}, log[-3000:]
        if not isinstance(result, dict):
            return code, {}, "rjc 未返回 JSON 对象"
        if args[0] in {"check", "build", "bots"}:
            without_diags = (result.get("ok") is False and result.get("error")
                             or args[0] == "bots" and result.get("skipped"))
            diags = result.get("diagnostics", [] if without_diags else None)
            if (type(result.get("ok")) is not bool or not isinstance(diags, list)
                    or any(not isinstance(diag, dict) or diag.get("severity") not in ("error", "warning")
                           or not isinstance(diag.get("message"), str) or not isinstance(diag.get("code"), str)
                           or not re.fullmatch(r"RJD[0-9]{4}", diag["code"]) for diag in diags)):
                return code, {}, "rjc 返回的状态或诊断格式无效"
            if result["ok"] != (code == 0) or (result["ok"] and (result.get("error") or any(diag["severity"] == "error" for diag in diags))):
                return code, {}, "rjc 退出状态与诊断矛盾"
        return code, result, log

    async def _compile(self, game_dir: Path, action: str, target: str = "web") -> tuple[BuildResult, Path]:
        out = game_dir / "export" / target
        code, result, raw = await self._rjc(game_dir, ["build", str(game_dir), "--target", target, "--out", str(out)])
        diags = result.get("diagnostics", []) if isinstance(result, dict) else []
        if isinstance(result, dict) and result.get("ok") and code == 0:
            vendored = target != "web" or result.get("dimension") == "2d" or vendor_three(out)
            files = result.get("outputs", [])
            log = f"编译通过：{len(files)} 个生成文件 → export/{target}" + ("" if vendored else "（未找到 three.js 本地资产）")
            sources = [name for name in files if re.fullmatch(r"DShader/RuoJing/DreamShader/M_[A-Za-z0-9_]+\.dss", name)] if target == "unreal" else []
            details = {"dreamshader": {"sources": sources, "verification": "generated_unverified"}} if sources else {}
            if target == "web":
                if not vendored:
                    _clean_stale_dir(game_dir / "export", target)
                    return BuildResult(False, action, log, target=target, diagnostics=diags, error_code="WEB_RUNTIME_MISSING"), out
                vendor_files = ([*("vendor/three/" + name for name in three_runtime_paths()), "vendor/ruojing-models.js"]
                                if result.get("dimension") == "3d" else [])
                try:
                    details["web_files"] = public_web_files([*files, *vendor_files])
                except ValueError as error:
                    _clean_stale_dir(game_dir / "export", target)
                    return BuildResult(False, action, str(error), target=target, diagnostics=diags, error_code="DSL_WEB_BUILD_UNCONFIRMED"), out
            return BuildResult(True, action, log, target=target, usage={"files": len(files)}, diagnostics=diags, details=details), out
        # Clean stale compiled output on failure so previews/tests cannot run an older build,
        # while preserving hand-edited outputs when rjc specifically refused overwrite (RJD4002).
        if not _is_refused_overwrite(diags, result if isinstance(result, dict) else {}, raw):
            _clean_stale_dir(game_dir / "export", target)
        if diags:
            log = "编译失败：\n" + "\n".join(_diag_line(d) for d in diags[:40])
        else:
            # 通用 CLI / 进程故障兜底；RJD 写出冲突也进入结构化 diagnostics。
            detail = result.get("error") if isinstance(result, dict) else None
            log = f"rjc 运行失败（退出码 {code}）：\n{detail or raw[-2000:]}"
        return BuildResult(False, action, self.map_locations(game_dir, log), target=target,
                           error_code=result.get("error_code") or "DSL_COMPILE_FAILED", diagnostics=diags), out

    async def check(self, game_dir: Path) -> BuildResult:
        sources = [*game_dir.glob("*.rj"), *game_dir.glob("*.rj.ts")]
        if not sources:
            return BuildResult(False, "check", "缺少 .rj 源文件（先写 main.rj）", error_code="DSL_SOURCE_MISSING")
        code, result, raw = await self._rjc(game_dir, ["check", str(game_dir)])
        diags = result.get("diagnostics", [])
        if code == 0 and result.get("ok"):
            return BuildResult(True, "check", f"rjc 检查通过：{len(sources)} 个源文件，0 错误", diagnostics=diags)
        return BuildResult(False, "check", str(result.get("error") or ("DSL 诊断" if diags else raw[-2000:])),
                           error_code=result.get("error_code") or "DSL_CHECK_FAILED", diagnostics=diags)

    async def validate(self, game_dir: Path) -> BuildResult:
        checked = await self.check(game_dir)
        log = "\n".join([checked.log, *(_diag_line(diag) for diag in checked.diagnostics[:40])])
        if not checked.ok:
            _clean_stale_dir(game_dir / "export", "web")
            return BuildResult(False, "validate", log, error_code=checked.error_code, diagnostics=checked.diagnostics)
        built, out = await self._compile(game_dir, "validate")
        if not built.ok:
            built.diagnostics = merge_diagnostics(checked.diagnostics, built.diagnostics)
            return built
        with staged_web_files(out, built.details["web_files"]) as playable:
            web = await self._web.validate(playable)
        if not web.ok:
            _clean_stale_dir(game_dir / "export", "web")
        web.log = self.map_locations(game_dir, web.log)
        log += f"\n生成物静态检查：{'通过' if web.ok else '失败'}：{web.log[-1200:]}"
        return BuildResult(web.ok, "validate", log, target="web", error_code=web.error_code,
                           diagnostics=merge_diagnostics(checked.diagnostics, built.diagnostics, web.diagnostics), details=built.details)

    async def run(self, game_dir: Path, seconds: float = 8) -> BuildResult:
        result, _out = await self._compile(game_dir, "run")
        if result.ok:
            result.log += "\n等待浏览器冒烟确认（export/web/index.html）"
        return result

    async def smoke(self, url: str, seconds: float = 8, ready_marker: str | None = None) -> BuildResult:
        # 要求页面完成 DSL 运行时初始化，而不是只加载到 HTML 骨架。
        return await self._web.smoke(url, seconds, ready_marker or "dsl-ready")

    async def bots(self, game_dir: Path, *, seeds: int | None = None, first_seed=1, seconds=None,
                   reward_state=None, strategy="seek", persona: dict[str, int | float | bool] | None = None) -> BuildResult:
        """rjc bots 无头试玩：Node 里批量跑生成的游戏逻辑，报告 RJD5xxx 运行期问题。

        不开浏览器、不调用模型。含 extern 或依赖模型播放的工程由编译器跳过，记为通过。"""
        args = ["bots", str(game_dir)]
        preflight = seeds is None and reward_state is None and persona is None and seconds is None and first_seed == 1
        cached = self._bot_checks.get(game_dir) if preflight else None
        if preflight:
            args.extend(["--reuse-key", cached[0] if cached else "fresh"])
        if seeds is not None:
            args.extend(["--runs", str(seeds)])
        if reward_state is not None:
            args.extend(["--reward-state", reward_state, "--strategy", strategy])
        if seconds is not None:
            args.extend(["--seconds", str(seconds)])
        if first_seed != 1 or reward_state is not None:
            args.extend(["--seed", str(first_seed)])
        if persona is not None:
            args.extend(["--persona", json.dumps(persona, separators=(",", ":"))])
        _, result, raw = await self._rjc(game_dir, args)
        if cached and result.get("ok") is True and result.get("reusedKey") == cached[0]:
            if self._bot_checks.get(game_dir) is cached:
                self._bot_checks.move_to_end(game_dir)
            reused = deepcopy(cached[1])
            reused.details["bots"]["reused"] = True
            reused.log = "DSL 源码和无头试玩环境指纹一致，复用预检。\n" + reused.log
            return reused
        diags = result.get("diagnostics", [])
        if "ok" not in result or result.get("error"):
            detail = str(result.get("error") or raw[-2000:])
            return BuildResult(False, "bots", self.map_locations(game_dir, detail),
                               error_code=result.get("error_code") or "DSL_BOTS_FAILED")
        if result["ok"] and result.get("skipped") in ("extern", "model_playback") and not diags:
            return BuildResult(True, "bots", f"无头试玩跳过：{result.get('reason', result['skipped'])}",
                               details={"bots": {"skipped": result["skipped"]}}, usage={"processes": 1})
        if not result["ok"] and diags and all(not d["code"].startswith("RJD5") for d in diags):
            return BuildResult(False, "bots", "\n".join(_diag_line(d) for d in diags[:20]), diagnostics=diags,
                               error_code="DSL_COMPILE_FAILED", usage={"processes": 1})
        strategies = result.get("strategies")
        names = ("idle", "random", "seek")
        if (not isinstance(strategies, dict) or set(strategies) != set(names) or type(result.get("truncated")) is not bool
                or any(not isinstance(s, dict) or type(s.get("runs")) is not int or type(s.get("win")) is not int
                       or not 0 <= s["win"] <= s["runs"] for s in strategies.values())
                or not result["ok"] and not any(d["severity"] == "error" for d in diags)):
            return BuildResult(False, "bots", "rjc bots 的对局统计或诊断无效", error_code="DSL_BOTS_FAILED")
        games = sum(s["runs"] for s in strategies.values())
        wins = {name: f"{s['win']}/{s['runs']}" for name, s in strategies.items()}
        summary = {"games": games, "wins": wins, "truncated": result["truncated"]}
        errors = sum(d["severity"] == "error" for d in diags)
        log = (f"无头试玩 {games} 局（不操作 / 随机 / 寻找目标三种策略，胜局 {wins['idle']} / "
               f"{wins['random']} / {wins['seek']}）：" + (f"{errors} 个运行期错误" if errors else "未发现运行期错误")
               + (f"，{len(diags) - errors} 条警告" if len(diags) > errors else "") + ("；已到时间上限，部分对局未跑" if summary["truncated"] else ""))
        if diags:
            log += "\n" + "\n".join(_diag_line(d) for d in diags[:20])
        details = {"bots": summary}
        reproduction = result.get("reproduction")
        if not result["ok"] and isinstance(reproduction, dict):
            details["reproduction"] = reproduction
        if seeds is not None:
            details["balance"] = {key: result.get(key) for key in
                                  ("strategies", "states", "entityProperties", "endings", "settledSeconds", "truncated")}
        if reward_state is not None:
            details["episodes"] = result.get("episodes")
        checked = BuildResult(result["ok"], "bots", log, error_code=None if result["ok"] else "DSL_BOTS_FAILED",
                              diagnostics=diags, details=details, usage={"processes": 1})
        evidence = result.get("evidence")
        if (preflight and not summary["truncated"] and isinstance(evidence, dict)
                and isinstance(evidence.get("key"), str) and re.fullmatch(r"[0-9a-f]{64}", evidence["key"])
                and isinstance(evidence.get("files"), dict) and evidence["files"]):
            summary["evidence"] = evidence
            self._bot_checks[game_dir] = (evidence["key"], deepcopy(checked))
            self._bot_checks.move_to_end(game_dir)
            if len(self._bot_checks) > 32:
                self._bot_checks.popitem(last=False)
        return checked

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        if target == "godot":
            return await self._export_godot(game_dir)
        if target == "cocos":
            return await self._export_cocos(game_dir)
        if target == "unreal":
            return await self._export_unreal(game_dir)
        if target is not None and target not in DSL_TARGETS:
            return BuildResult(False, "export",
                               f"目标 {target} 的代码生成后端尚未实现（当前支持：{'、'.join(DSL_TARGETS)}）。",
                               error_code="UNSUPPORTED_OPERATION")
        result, out = await self._compile(game_dir, "export")
        if not result.ok:
            _clean_stale_file(game_dir / "build", "web.zip")
            return result
        zip_path = game_dir / "build" / "web.zip"
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        files = result.details["web_files"]
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in files:
                archive.write(ordinary_file(out, name), name)
        count = len(files)
        result.log += f"\n已打包编译产物 {count} 个文件 → build/web.zip，可直接部署到任意静态服务器"
        result.artifacts = ["build/web.zip"]
        result.details["verification"] = "source_exported"
        return result

    async def _export_cocos(self, game_dir: Path) -> BuildResult:
        """编译出 Cocos Creator 3.8+ 工程；本机有 Creator 时构建 web-desktop（不调用模型）。

        details.verification：build_passed（Creator 构建通过）/ generated_unverified（未安装 Creator）。
        浏览器试玩与 Web 轨迹比对由 core/scripts/verify_dsl_cocos.mjs 单独验收。"""
        result, out = await self._compile(game_dir, "export", "cocos")
        result.target = "cocos"
        if not result.ok:
            _clean_stale_file(game_dir / "build", "cocos.zip")
            return result
        log = [result.log]
        usage = dict(result.usage)
        if not self._cocos.executable():
            verification = "generated_unverified"
            log.append("已生成，未验证：未找到 Cocos Creator 3.8+（设置 → 引擎 → Cocos Creator 路径），没有执行构建。")
        else:
            built = await self._cocos._build(out, "web-desktop", "export")
            usage["processes"] = 1
            if not built.ok:
                _clean_stale_file(game_dir / "build", "cocos.zip")
                return BuildResult(False, "export", "\n".join(log) + "\nCocos Creator 构建失败：\n" + self.map_locations(game_dir, built.log)[-3000:],
                                   target="cocos", error_code="DSL_COCOS_BUILD_FAILED", usage=usage,
                                   diagnostics=merge_diagnostics(result.diagnostics, built.diagnostics))
            verification = "build_passed"
            log.append("Cocos Creator 构建通过（web-desktop）。")
        zip_path = game_dir / "build" / "cocos.zip"
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        count = _pack_source_tree(out, zip_path, ["assets", "package.json", "tsconfig.json", ".gitignore", "README.md"])
        log.append(f"已打包 Cocos 工程 {count} 个文件 → build/cocos.zip，解压后用 Cocos Creator 3.8+ 打开；"
                   "若已构建，web-desktop 产物在 export/cocos/build/web-desktop")
        return BuildResult(True, "export", "\n".join(log), ["build/cocos.zip"], target="cocos", usage=usage,
                           details={"verification": verification}, diagnostics=result.diagnostics)

    async def _export_unreal(self, game_dir: Path) -> BuildResult:
        """编译出 UE5 C++ 工程；本机有 UE 时用 Build.bat 编译（Development Editor，不调用模型）。

        details.verification：build_passed（编译通过）/ generated_unverified（未安装 UE）。
        此接口只验证编译；实际启动由 verify_dsl_unreal.py 单独验收。"""
        result, out = await self._compile(game_dir, "export", "unreal")
        result.target = "unreal"
        if not result.ok:
            _clean_stale_file(game_dir / "build", "unreal.zip")
            return result
        log = [result.log]
        usage = dict(result.usage)
        build = self._unreal._batch_file("Build")
        if not build:
            verification = "generated_unverified"
            log.append("已生成，未验证：未找到 Unreal Engine 5（设置 → 引擎 → UE 路径），没有执行 Build.bat 编译。")
        else:
            name = self._unreal._name(out)
            code, build_log = await run_process([str(build), f"{name}Editor", "Win64", "Development",
                                                 f"-Project={out / (name + '.uproject')}", "-WaitMutex"], timeout=3600)
            usage["processes"] = 1
            if code != 0:
                _clean_stale_file(game_dir / "build", "unreal.zip")
                errors = error_lines(build_log)
                detail = ("\n".join(errors) or build_log[-3000:])
                return BuildResult(False, "export",
                                   "\n".join(log) + "\nUE Build.bat 编译失败：\n" + self.map_locations(game_dir, detail)[-4000:],
                                   target="unreal", error_code="DSL_UE_BUILD_FAILED", usage=usage, diagnostics=result.diagnostics)
            verification = "build_passed"
            log.append(f"UE Build.bat 编译通过（{name}Editor Win64 Development）。")
        imported = await self._import_unreal_assets(out)
        log.append(imported.log)
        usage["processes"] = usage.get("processes", 0) + imported.usage.get("processes", 0)
        if not imported.ok:
            _clean_stale_file(game_dir / "build", "unreal.zip")
            return BuildResult(False, "export", "\n".join(log), target="unreal", usage=usage,
                               error_code=imported.error_code, diagnostics=result.diagnostics, details=imported.details)
        zip_path = game_dir / "build" / "unreal.zip"
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        material_specs = json.loads((out / "Tools/asset-manifest.json").read_text("utf-8")).get("materials", [])
        material_files = [out / "Content/RuoJing/Materials" / (m["object_path"].rsplit("/", 1)[-1].split(".")[0] + ".uasset")
                          for m in material_specs]
        sources = result.details.get("dreamshader", {}).get("sources", [])
        if sources:
            log.append(f"已生成 {len(sources)} 个 DreamShader .dss 源文件；此次导出未运行插件编译，原生材质仍可用。")
        count = _pack_source_tree(out, zip_path, ["Source", "Config", "Content/Imported", *material_files, *sources, "Tools", ".gitignore", "README.md",
                                                "Saved/RuoJing/asset-import.json", *out.glob("*.uproject")])
        log.append(f"已打包 UE 工程 {count} 个文件 → build/unreal.zip，解压后用 UE5 打开 .uproject；"
                   "原始资产、依赖清单和 Tools/import_assets.py 随包交付，资产导入结果以上述报告为准。")
        return BuildResult(True, "export", "\n".join(log), ["build/unreal.zip"], target="unreal", usage=usage,
                           details={"verification": verification, **imported.details, **result.details}, diagnostics=result.diagnostics)

    async def _import_unreal_assets(self, out: Path) -> BuildResult:
        manifest_path = out / "Tools/asset-manifest.json"
        try:
            raw = manifest_path.read_bytes()
            manifest = json.loads(raw)
            if not isinstance(manifest, dict) or manifest.get("schema") != 1 or manifest.get("target") != "unreal":
                raise ValueError("资产清单版本或目标不匹配")
            assets = manifest["assets"]
            materials = manifest.get("materials", [])
            if not isinstance(assets, list) or not all(isinstance(a, dict) and isinstance(a.get("source"), str)
                                                      and isinstance(a.get("object_path"), str) for a in assets):
                raise ValueError("资产清单缺少 assets 列表")
            if not isinstance(materials, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str)
                                                         and isinstance(m.get("object_path"), str) for m in materials):
                raise ValueError("资产清单缺少 materials 列表")
        except (OSError, ValueError, KeyError) as error:
            return BuildResult(False, "export", f"无法读取 UE 资产清单，请重新构建 DSL 编译器后导出：{error}",
                               error_code="DSL_UE_ASSET_MANIFEST_FAILED")
        required = len(assets) + len(materials)
        state = {"required": required, "performed": False, "complete": required == 0,
                 "report": "Saved/RuoJing/asset-import.json"}
        if not required:
            return BuildResult(True, "export", "资产清单已生成，本工程没有需要导入的资产。", details={"asset_import": state})
        editor = self._unreal.executable()
        if not editor:
            return BuildResult(True, "export", f"{required} 项资产或材质待导入：未找到 UE，解压后按 README 运行 Tools/import_assets.py。",
                               details={"asset_import": state})
        report_path = out / state["report"]
        # Keep prior provenance for repeat imports, but require a fresh answer to this request.
        request_id = uuid.uuid4().hex
        project = next(out.glob("*.uproject"))
        code, log = await run_process([editor, str(project), "-run=pythonscript", f"-script={out / 'Tools/import_assets.py'}",
                                       "-unattended", "-nullrhi", "-nosplash", "-nosound"], cwd=out, timeout=600,
                                      env={"RJC_ASSET_IMPORT_REQUEST": request_id})
        state["performed"] = True
        state["complete"] = False
        error = "UE 未生成本次资产导入报告，请检查 Python Editor Script Plugin 和 Editor Scripting Utilities 是否启用。"
        try:
            report = json.loads(report_path.read_text("utf-8"))
            if not isinstance(report, dict):
                raise ValueError("Invalid import report")
            entries = report.get("assets", [])
            expected = {asset["source"]: asset for asset in assets}
            valid = (isinstance(entries, list) and all(isinstance(a, dict) and isinstance(a.get("source"), str) for a in entries)
                     and report.get("schema") == 1 and report.get("request_id") == request_id
                     and report.get("manifest_sha256") == hashlib.sha256(raw).hexdigest()
                     and len(entries) == len(assets) and len({a.get("source") for a in entries}) == len(expected)
                     and all(a.get("source") in expected and a.get("object_path") == expected[a["source"]]["object_path"]
                             and a.get("status") in {"imported", "unchanged"} for a in entries))
            material_entries = report.get("materials", [])
            expected_materials = {m["name"]: m for m in materials}
            valid = (valid and isinstance(material_entries, list)
                     and all(isinstance(m, dict) and isinstance(m.get("name"), str) for m in material_entries)
                     and len(material_entries) == len(materials)
                     and len({m["name"] for m in material_entries}) == len(expected_materials)
                     and all(m["name"] in expected_materials and m.get("object_path") == expected_materials[m["name"]]["object_path"]
                             and m.get("status") in {"created", "unchanged"} for m in material_entries))
            state["complete"] = code == 0 and report.get("ok") is True and not report.get("errors") and valid
            error = "；".join(str(e) for e in report.get("errors", [])) or "导入报告与本次资产清单不匹配，或 UE 进程失败。"
        except (OSError, ValueError, TypeError, KeyError):
            pass
        if not state["complete"]:
            return BuildResult(False, "export", "UE 资产导入失败：" + error + "\n" + log[-2000:],
                               error_code="DSL_UE_ASSET_IMPORT_FAILED", usage={"processes": 1}, details={"asset_import": state})
        return BuildResult(True, "export", f"UE 资产导入与引用检查通过：{len(assets)} 项资产、{len(materials)} 项材质，报告 {state['report']}。",
                           usage={"processes": 1}, details={"asset_import": state})

    async def _export_godot(self, game_dir: Path) -> BuildResult:
        """编译出 Godot 4 工程；本机有 Godot 时导入、无头运行，并与 Web 产物比对逻辑轨迹。

        整个过程不调用模型。验证程度写在 details.verification：
        trace_matched（轨迹一致）/ runtime_observed（仅运行通过）/ generated_unverified（未找到 Godot）。"""
        result, out = await self._compile(game_dir, "export", "godot")
        result.target = "godot"
        if not result.ok:
            _clean_stale_file(game_dir / "build", "godot.zip")
            return result
        log = [result.log]
        usage = dict(result.usage)
        exe = self._godot.executable()
        if not exe:
            verification = "generated_unverified"
            log.append("已生成，未验证：未找到 Godot 4 可执行文件（设置 → 引擎 → Godot 路径），没有导入、运行或比对轨迹。")
        else:
            run = await self._godot.run(out, seconds=1, action="export")
            usage["processes"] = 2
            if not run.ok:
                _clean_stale_file(game_dir / "build", "godot.zip")
                return BuildResult(False, "export", "\n".join(log) + "\nGodot 导入或无头运行报错：\n" + self.map_locations(game_dir, run.log)[-4000:],
                                   target="godot", error_code="DSL_GODOT_RUN_FAILED", usage=usage,
                                   diagnostics=merge_diagnostics(result.diagnostics, run.diagnostics))
            log.append("Godot 导入与无头运行未报告错误。")
            trace = await self._compare_trace(game_dir, out, exe)
            usage["processes"] += trace.usage.get("processes", 0)
            if "frames" in trace.usage:
                usage["frames"] = trace.usage["frames"]
            log.append(trace.log)
            if not trace.ok:
                _clean_stale_file(game_dir / "build", "godot.zip")
                return BuildResult(False, "export", "\n".join(log), target="godot", error_code=trace.error_code,
                                   usage=usage, details=trace.details,
                                   diagnostics=merge_diagnostics(result.diagnostics, trace.diagnostics))
            verification = trace.details["verification"]
        zip_path = game_dir / "build" / "godot.zip"
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        count = write_archive(out, zip_path)
        log.append(f"已打包 Godot 工程 {count} 个文件 → build/godot.zip，解压后用 Godot 4 打开 project.godot")
        return BuildResult(True, "export", "\n".join(log), ["build/godot.zip"], target="godot", usage=usage,
                           details={"verification": verification}, diagnostics=result.diagnostics)

    async def _compare_trace(self, game_dir: Path, out: Path, exe: str) -> BuildResult:
        """同一串脚本化输入分别驱动 Web 逻辑（Node 内执行生成物）与 Godot，逐帧比较状态。"""
        with tempfile.TemporaryDirectory(prefix="rj-trace-") as folder:
            web, godot, script = (Path(folder) / name for name in ("web.json", "godot.json", "script.json"))
            code, result, raw = await self._rjc(game_dir, ["trace", str(game_dir), "--out", str(web), "--script-out", str(script)])
            reason = {"extern": "工程含 extern fn，手写的原生实现不在一致性保证内",
                      "model_playback": "modelPlaying 依赖模型实际加载和播放，Web 逻辑替身不提供此状态"}
            skipped = result.get("skipped") if isinstance(result, dict) else None
            if isinstance(skipped, str) and skipped in reason:
                return BuildResult(True, "export", reason[skipped] + "：未比对逻辑轨迹。",
                                   usage={"processes": 1}, details={"verification": "runtime_observed"})
            if code != 0 or not (isinstance(result, dict) and result.get("ok")):
                detail = (result.get("error") if isinstance(result, dict) else None) or raw[-2000:]
                return BuildResult(False, "export", f"Web 逻辑轨迹生成失败：\n{detail}", error_code="DSL_TRACE_FAILED",
                                   usage={"processes": 1})
            code, run_log = await run_process(
                [exe, "--headless", "--path", str(out), "--", f"--rj-trace={script.as_posix()}", f"--rj-out={godot.as_posix()}"],
                timeout=180)
            errors = [line for line in error_lines(run_log) if not BENIGN.search(line)]
            if code != 0 or errors or not godot.is_file():
                return BuildResult(False, "export", "Godot 逻辑轨迹生成失败：\n" + ("\n".join(errors) or run_log[-2000:]),
                                   error_code="DSL_TRACE_FAILED", usage={"processes": 2})
            code, result, raw = await self._rjc(game_dir, ["compare", str(web), str(godot)])
        if not isinstance(result, dict) or "frames" not in result:
            return BuildResult(False, "export", f"轨迹比对失败（退出码 {code}）：\n{raw[-2000:]}", error_code="DSL_TRACE_FAILED",
                               usage={"processes": 3})
        usage = {"processes": 3, "frames": result["frames"]}
        if result.get("ok"):
            return BuildResult(True, "export",
                               f"逻辑轨迹一致：同一输入脚本下 {result['frames']} 帧的状态、实体与结算逐帧相同"
                               f"（数值最大差 {result.get('maxDelta', 0):.3g}）。只比较逻辑，不含画面与手感。",
                               usage=usage, details={"verification": "trace_matched"})
        miss = result.get("mismatch") or {}
        return BuildResult(False, "export",
                           f"逻辑轨迹不一致：第 {miss.get('frame')} 帧 {miss.get('path')}，Web={json.dumps(miss.get('a'), ensure_ascii=False)}，"
                           f"Godot={json.dumps(miss.get('b'), ensure_ascii=False)}。这是编译器后端的差异，不是 .rj 源码错误；"
                           "Web 产物不受影响，Godot 工程保留在 export/godot 但未打包。",
                           error_code="DSL_TRACE_MISMATCH", usage=usage, details={"verification": "unverified", "mismatch": miss})
