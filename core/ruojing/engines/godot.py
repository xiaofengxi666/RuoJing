"""Godot 4 driven entirely from the command line: --import, a short headless run, --export-release."""
import re
import json
import tempfile
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from ..config import find_executable, source_dir
from .base import BuildResult, Engine, error_lines, run_process, write_if_missing

CANDIDATES = [
    "C:/Program Files/Godot*/Godot*_console.exe", "C:/Program Files/Godot*/Godot*.exe",
    "D:/Godot*/Godot*_console.exe", "D:/Godot*/Godot*.exe", "D:/dev/Godot*/Godot*_console.exe",
    "D:/dev/Godot*/Godot*.exe", "E:/Godot*/Godot*_console.exe", "E:/Godot*/Godot*.exe",
    "/Applications/Godot.app/Contents/MacOS/Godot",
]
PRESETS = {"web": ("Web", "Web", "build/web/index.html"), "windows": ("Windows", "Windows Desktop", "build/windows/game.exe")}
# Lines Godot prints on a clean run that look like errors but are not about the project.
BENIGN = re.compile(r"(--import|No export template found.*mono|ERROR: Condition \"!is_inside_tree\(\)\".*editor)")


def reviewed_forward_axes(assets: list[dict]) -> dict[str, str]:
    axes = {}
    for asset in assets:
        review = (asset.get("meta") or {}).get("orientation_review")
        if asset["kind"] != "model" or not isinstance(review, dict):
            continue
        digest, axis = review.get("sha256"), review.get("forward_axis")
        if isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest) and axis in ("+X", "-X", "+Z", "-Z"):
            axes.setdefault(digest, set()).add(axis)
    return {digest: next(iter(values)) for digest, values in axes.items() if len(values) == 1}


def playtest_environment(profile: str, reviewed_axes: dict[str, str] | None) -> dict[str, str]:
    catalog = Path(__file__).resolve().parents[1] / "game_assets" / "catalog.json"
    axes = dict(reviewed_axes or {})
    axes.update({item["sha256"]: item["forward_axis"] for item in json.loads(catalog.read_text("utf-8"))
                 if "forward_axis" in item})
    axis_file = Path(profile) / "model-forward-axes.json"
    axis_file.write_text(json.dumps(axes), encoding="utf-8")
    return dict(APPDATA=profile, LOCALAPPDATA=profile, HOME=profile, XDG_DATA_HOME=profile,
                XDG_CONFIG_HOME=profile, XDG_CACHE_HOME=profile, RUOJING_GODOT_FORWARD_AXES=str(axis_file),
                RUOJING_GODOT_LOGIC_FILE="")


PROJECT = """; Engine configuration file.
; 由若境生成，可直接用 Godot 4 编辑器打开。
config_version=5

[application]
config/name="{name}"
run/main_scene="res://scenes/main.tscn"
config/features=PackedStringArray("4.3", "GL Compatibility")

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/canvas_textures/default_texture_filter=0
"""

MAIN_2D = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main.gd" id="1"]

[node name="Main" type="Node2D"]
script = ExtResource("1")
"""

MAIN_3D = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main.gd" id="1"]

[node name="Main" type="Node3D"]
script = ExtResource("1")

[node name="Camera3D" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 0.906308, 0.422618, 0, -0.422618, 0.906308, 0, 3, 6)

[node name="Sun" type="DirectionalLight3D" parent="."]
transform = Transform3D(0.866025, -0.353553, 0.353553, 0, 0.707107, 0.707107, -0.5, -0.612372, 0.612372, 0, 6, 0)
shadow_enabled = true
"""

SCRIPT_2D = """extends Node2D
## 入口场景：工程师会在这里搭建游戏。

func _ready() -> void:
\tvar label := Label.new()
\tlabel.text = "{name}"
\tlabel.position = Vector2(40, 40)
\tlabel.add_theme_font_size_override("font_size", 32)
\tadd_child(label)
"""

SCRIPT_3D = """extends Node3D
## 入口场景：工程师会在这里搭建游戏。

func _ready() -> void:
\tvar ground := MeshInstance3D.new()
\tvar plane := PlaneMesh.new()
\tplane.size = Vector2(20, 20)
\tground.mesh = plane
\tadd_child(ground)
\tvar box := MeshInstance3D.new()
\tbox.mesh = BoxMesh.new()
\tbox.position = Vector3(0, 0.5, 0)
\tadd_child(box)
"""

EXPORT_PRESETS = """[preset.0]

name="Web"
platform="Web"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter="*.json"
exclude_filter="build/*,*.md"
export_path="build/web/index.html"

[preset.0.options]

variant/extensions_support=false
variant/thread_support=false
vram_texture_compression/for_desktop=true
vram_texture_compression/for_mobile=false
html/export_icon=true
html/canvas_resize_policy=2
html/focus_canvas_on_start=true

[preset.1]

name="Windows"
platform="Windows Desktop"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter="*.json"
exclude_filter="build/*,*.md"
export_path="build/windows/game.exe"

[preset.1.options]

binary_format/embed_pck=true
binary_format/architecture="x86_64"
"""


class GodotEngine(Engine):
    id = "godot"
    name = "Godot 4"
    guide_file = "godot.md"

    def executable(self) -> str | None:
        return find_executable(self.settings.get("engines.godot_path", ""), "GODOT",
                               ["godot", "godot4", "Godot", "godot.exe"], CANDIDATES)

    def availability(self) -> tuple[bool, str]:
        exe = self.executable()
        if exe:
            return True, exe
        return False, "未找到 Godot 4 可执行文件：请下载官方编辑器（godotengine.org）或编译 godot-master，并在设置中填写路径"

    def scaffold(self, game_dir: Path, project: dict) -> None:
        name = json.dumps(project["name"], ensure_ascii=False)[1:-1]
        three_d = project.get("dimension") == "3d"
        write_if_missing(game_dir / "project.godot", PROJECT.format(name=name))
        write_if_missing(game_dir / "scenes/main.tscn", MAIN_3D if three_d else MAIN_2D)
        write_if_missing(game_dir / "scripts/main.gd", (SCRIPT_3D if three_d else SCRIPT_2D).format(name=name))
        write_if_missing(game_dir / "export_presets.cfg", EXPORT_PRESETS)
        write_if_missing(game_dir / ".gitignore", ".godot/\nbuild/\n")
        (game_dir / "assets").mkdir(exist_ok=True)

    def asset_reference(self, relative: str) -> str:
        return "res://" + relative

    def browser(self) -> str | None:
        from .web import WebEngine
        return WebEngine(self.settings).browser()

    def preview_path(self, game_dir: Path) -> str | None:
        return "build/web/index.html" if (game_dir / "build/web/index.html").is_file() else None

    def _require(self) -> str:
        exe = self.executable()
        if not exe:
            raise RuntimeError(self.availability()[1])
        return exe

    async def _import(self, exe: str, game_dir: Path, *, env: dict | None = None) -> tuple[int, str]:
        code, log = await run_process([exe, "--headless", "--path", str(game_dir), "--import"], timeout=300, env=env)
        if "Unknown option" in log or "--import" in log and code != 0:
            # Godot < 4.2 has no --import: open the editor once headless to build the import cache.
            code, log = await run_process([exe, "--headless", "--editor", "--quit", "--path", str(game_dir)], timeout=300, env=env)
        return code, log

    async def validate(self, game_dir: Path, **options) -> BuildResult:
        return await self.validate_playable(game_dir, **options)

    async def validate_playable(self, game_dir: Path, *, reviewed_axes: dict[str, str] | None = None,
                                logic_file: Path | None = None) -> BuildResult:
        """Validate the staged project with a fresh player profile and its optional input scenario."""
        if not (game_dir / "project.godot").is_file():
            return BuildResult(False, "validate", "缺少 project.godot")
        exe = self._require()
        scenario = game_dir / "ruojing-playtest.json"
        if scenario.is_symlink() or (scenario.exists() and not scenario.is_file()):
            return BuildResult(False, "validate", "ruojing-playtest.json 须为普通文件")
        interactive = scenario.is_file()
        with tempfile.TemporaryDirectory(prefix="ruojing-godot-") as profile:
            env = playtest_environment(profile, reviewed_axes)
            import_code, import_log = await self._import(exe, game_dir, env=env)
            errors = [line for line in error_lines(import_log) if not BENIGN.search(line)]
            if import_code != 0 or errors:
                return BuildResult(False, "validate", "Godot 导入失败。\n" + "\n".join(errors) + "\n" + import_log[-5000:])
            command = [exe, "--headless", "--path", str(game_dir)]
            if interactive:
                if logic_file is not None:
                    env["RUOJING_GODOT_LOGIC_FILE"] = str(logic_file)
                runner = Path(__file__).with_name("scripts") / "godot_playtest.gd"
                command.extend(["--fixed-fps", "60", "--script", str(runner), "--quit-after", "20000"])
            else:
                command.extend(["--quit-after", "12"])
            code, log = await run_process(command, env=env, timeout=90)
        errors = [line for line in error_lines(log) if not BENIGN.search(line)]
        ok = code == 0 and not errors and (not interactive or "RUOJING_PLAYTEST_PASSED" in log.splitlines())
        scope = "主场景与输入状态断言" if interactive else "主场景启动"
        return BuildResult(ok, "validate", f"{scope}检查{'通过' if ok else '失败'}。\n" + "\n".join(errors) + "\n" + log[-5000:],
                           details={"godot_playable": "interaction" if interactive else "startup", **playtest_details(log)})

    async def run(self, game_dir: Path, seconds: float = 8, action: str = "run") -> BuildResult:
        exe = self._require()
        if not (game_dir / "project.godot").is_file():
            return BuildResult(False, action, "缺少 project.godot")
        _, import_log = await self._import(exe, game_dir)
        frames = max(3, int(seconds * 60))
        code, run_log = await run_process([exe, "--headless", "--path", str(game_dir), "--quit-after", str(frames)],
                                          timeout=seconds + 120)
        errors = [line for line in error_lines(import_log + "\n" + run_log) if not BENIGN.search(line)]
        log = _summarize(errors, import_log, run_log)
        return BuildResult(code == 0 and not errors, action, log)

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        exe = self._require()
        preset, platform, output = PRESETS.get(target or "web", PRESETS["web"])
        presets = game_dir / "export_presets.cfg"
        if not presets.is_file() or f'name="{preset}"' not in presets.read_text("utf-8"):
            presets.write_text(EXPORT_PRESETS, "utf-8")
        # Clear stale export files for this target before exporting so a failed or
        # partial export can never leave an older build/web/index.html behind.
        _clean_stale_export(game_dir, output)
        (game_dir / output).parent.mkdir(parents=True, exist_ok=True)
        await self._import(exe, game_dir)
        code, log = await run_process([exe, "--headless", "--path", str(game_dir), "--export-release", preset, output],
                                      timeout=900)
        ok = code == 0 and (game_dir / output).is_file()
        if not ok:
            _clean_stale_export(game_dir, output)
        if not ok and "template" in log.lower():
            log += "\n提示：缺少导出模板。请在 Godot 编辑器 → 编辑器 → 管理导出模板 中下载与编辑器版本一致的模板。"
        return BuildResult(ok, "export", log[-8000:], [output] if ok else [])

    async def capture_frames(self, game_dir: Path, output_dir: Path, *, allow_window: bool = False,
                             reviewed_axes: dict[str, str] | None = None, record: bool = False) -> BuildResult:
        """Run ruojing-playtest.json and capture viewport PNGs when a renderer is available.

        Never fabricates frames: headless mode honestly reports capture_unavailable so callers
        can fall back to exported Web playtest (`build/web/index.html`) or desktop rendering.
        """
        if not (game_dir / "project.godot").is_file():
            return BuildResult(False, "capture", "缺少 project.godot", details={"available": False, "captures": []})
        scenario = game_dir / "ruojing-playtest.json"
        if not scenario.is_file() or scenario.is_symlink():
            return BuildResult(
                False, "capture",
                "缺少 ruojing-playtest.json，无法执行 Godot 场景截帧；也可导出 build/web/index.html 后用 play_game 截帧。",
                details={"available": False, "captures": [], "limitation": "missing_playtest_scenario"},
            )
        exe = self._require()
        output_dir.mkdir(parents=True, exist_ok=True)
        recording_dir = Path(tempfile.mkdtemp(prefix="sequence-", dir=output_dir)).resolve() if record and allow_window else None
        runner = Path(__file__).with_name("scripts") / "godot_playtest.gd"
        with tempfile.TemporaryDirectory(prefix="ruojing-godot-cap-") as profile:
            env = playtest_environment(profile, reviewed_axes)
            env["RUOJING_GODOT_CAPTURE_DIR"] = str(output_dir)
            env["RUOJING_GODOT_RECORD_DIR"] = str(recording_dir) if recording_dir else ""
            import_code, import_log = await self._import(exe, game_dir, env=env)
            errors = [line for line in error_lines(import_log) if not BENIGN.search(line)]
            if import_code != 0 or errors:
                return BuildResult(
                    False, "capture",
                    "Godot 导入失败。\n" + "\n".join(errors) + "\n" + import_log[-4000:],
                    details={"available": False, "captures": [], "limitation": "import_failed"},
                )
            command = [exe]
            if not allow_window:
                command.append("--headless")
            command.extend(["--path", str(game_dir), "--fixed-fps", "60", "--script", str(runner), "--quit-after", "20000"])
            code, log = await run_process(command, env=env, timeout=120)
        errors = [line for line in error_lines(log) if not BENIGN.search(line)]
        passed = code == 0 and not errors and "RUOJING_PLAYTEST_PASSED" in log.splitlines()
        unavailable_reason = ""
        captures: list[dict] = []
        for line in log.splitlines():
            if line.startswith("RUOJING_GODOT_CAPTURE_UNAVAILABLE:"):
                unavailable_reason = line.split(":", 1)[1].strip() or "renderer_unavailable"
            elif line.startswith("RUOJING_GODOT_CAPTURES="):
                try:
                    raw = json.loads(line.split("=", 1)[1])
                except json.JSONDecodeError:
                    raw = []
                if isinstance(raw, list):
                    for item in raw:
                        if not isinstance(item, dict) or not isinstance(item.get("file"), str):
                            continue
                        if not re.fullmatch(r"step-[0-9]{2}(?:-initial)?\.png", item["file"]):
                            continue
                        path = output_dir / item["file"]
                        if path.is_file() and path.stat().st_size > 0:
                            captures.append({
                                "file": item["file"],
                                "label": str(item.get("label") or ""),
                                "step_index": item.get("step_index"),
                            })
        recording = {}
        if recording_dir:
            from .godot_recording import read_recording, encode_recording
            try:
                sequence = read_recording(recording_dir)
                recording["recording"] = sequence
            except (ValueError, OSError, KeyError, TypeError) as error:
                passed = False
                log += f"\nGodot 连续帧采集失败：{error}"
            else:
                from ..trailer import media_tools
                ffmpeg, ffprobe = media_tools(self.settings)
                if ffmpeg and ffprobe:
                    try:
                        sequence["video_file"] = await encode_recording(recording_dir, sequence, ffmpeg, ffprobe)
                    except (ValueError, OSError, KeyError, TypeError) as error:
                        sequence["video_error"] = str(error)
        if captures or recording:
            return BuildResult(
                passed, "capture",
                f"Godot 视口截帧完成：已保存 {len(captures)} 张 PNG。\n" + log[-5000:],
                artifacts=[c["file"] for c in captures],
                details={"available": True, "captures": captures, **recording, **playtest_details(log)},
            )
        limitation = unavailable_reason or ("headless_no_renderer" if not allow_window else "no_frames_captured")
        note = ("当前 Godot 运行在无头模式（无渲染视口），未能抓取真实画面；可传 allow_window=True 或导出 build/web/index.html 后通过 play_game 进行视觉验收。"
                if "headless" in limitation else f"Godot 未能抓取渲染画面（{limitation}）。")
        return BuildResult(
            False, "capture",
            note + ("\n" + "\n".join(errors) if errors else ""),
            details={"available": False, "captures": [], "limitation": limitation, "playtest_passed": passed,
                     **playtest_details(log)},
        )

    def lookup_api(self, query: str) -> str:
        source = source_dir(self.settings, "engines.godot_source", "RUOJING_GODOT_SOURCE")
        index = _doc_index(str(source)) if source else {}
        if not index:
            where = f"（{source}/doc/classes）" if source else ""
            return f"未找到 Godot 文档源{where}。可在 设置 → 引擎 → Godot 源码目录 中配置 godot 源码路径。"
        name = query.strip().split(".")[0]
        member = query.strip().split(".")[1] if "." in query else ""
        match = next((path for cls, path in index.items() if cls.lower() == name.lower()), None)
        if match:
            return _describe_class(match, member)
        lowered = query.lower()
        similar = [cls for cls in index if lowered in cls.lower()][:30]
        hits = []
        for cls, path in index.items():
            text = path.read_text("utf-8", errors="ignore")
            if f'name="{query}"' in text:
                hits.append(cls)
            if len(hits) >= 15:
                break
        lines = []
        if similar:
            lines.append("名称相近的类：" + ", ".join(similar))
        if hits:
            lines.append(f"包含成员 {query} 的类：" + ", ".join(hits) + "（用 类名.成员 查询详情）")
        return "\n".join(lines) or f"没有找到与 {query} 相关的 Godot API。"


def model_observations(log: str) -> list[dict]:
    rows = []
    for line in log.splitlines():
        if not line.startswith("RUOJING_MODEL_PROBE="):
            continue
        try:
            row = json.loads(line.partition("=")[2])
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("target"), str) and type(row.get("ok")) is bool:
            rows.append(row)
    return rows


def route_check(log: str) -> dict | None:
    checks = []
    for line in log.splitlines():
        if not line.startswith("RUOJING_ROUTE_CHECK="):
            continue
        try:
            row = json.loads(line.partition("=")[2])
        except ValueError:
            continue
        if (isinstance(row, dict) and type(row.get("total")) is int and type(row.get("passed")) is int
                and 0 <= row["passed"] <= row["total"] <= 64):
            checks.append(row)
    return checks[-1] if checks else None


def playtest_details(log: str) -> dict:
    details = {"model_observations": model_observations(log)}
    if checks := route_check(log):
        details["route_check"] = checks
    return details


def _clean_stale_export(game_dir: Path, output: str) -> int:
    """Remove stale Godot export artifacts for `output` (e.g. build/web/index.*), keeping unrelated user files."""
    build_root = game_dir / "build"
    if not build_root.exists() or build_root.is_symlink():
        return 0
    target = game_dir / output
    folder = target.parent
    if not folder.exists() or folder.is_symlink() or not folder.is_dir():
        return 0
    try:
        folder.resolve().relative_to(build_root.resolve())
    except ValueError:
        return 0
    stem_prefix = target.stem + "."
    removed = 0
    for child in list(folder.iterdir()):
        if child.is_symlink() or not child.is_file():
            continue
        if child.name == target.name or child.name.startswith(stem_prefix):
            try:
                child.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def _summarize(errors: list[str], import_log: str, run_log: str) -> str:
    if errors:
        return "发现错误：\n" + "\n".join(errors) + "\n\n运行输出（末尾）：\n" + run_log[-3000:]
    return "导入与运行均未报告错误。\n" + run_log[-2000:]


@lru_cache(maxsize=4)
def _doc_index(source: str) -> dict[str, Path]:
    root = Path(source)
    if not (root / "doc/classes").is_dir():
        return {}
    paths = list((root / "doc/classes").glob("*.xml")) + list(root.glob("modules/*/doc_classes/*.xml"))
    return {path.stem: path for path in paths}


def _describe_class(path: Path, member: str = "", limit: int = 9000) -> str:
    root = ET.parse(path).getroot()
    clean = lambda text: re.sub(r"\s+", " ", (text or "").strip())
    lines = [f"class {root.get('name')} extends {root.get('inherits', '-')}", clean(root.findtext("brief_description"))]
    if not member:
        description = clean(root.findtext("description"))
        lines.append(description[:1200])

    def signature(node) -> str:
        params = ", ".join(f"{p.get('name')}: {p.get('type')}" + (f" = {p.get('default')}" if p.get("default") else "")
                           for p in node.findall("param"))
        ret = node.find("return")
        return f"{node.get('name')}({params}) -> {ret.get('type') if ret is not None else 'void'}"

    sections = [("methods/method", "方法", signature),
                ("members/member", "属性", lambda n: f"{n.get('name')}: {n.get('type')} = {n.get('default', '')}"),
                ("signals/signal", "信号", signature),
                ("constants/constant", "常量", lambda n: f"{n.get('name')} = {n.get('value')}" + (f" ({n.get('enum')})" if n.get("enum") else ""))]
    for xpath, title, render in sections:
        nodes = root.findall(xpath)
        if member:
            nodes = [n for n in nodes if n.get("name") == member]
            for node in nodes:
                lines += [f"[{title}] {render(node)}", clean(node.findtext("description") or node.text)[:1500]]
            continue
        if nodes:
            lines.append(f"\n{title}：")
            lines += ["  " + render(n) for n in nodes]
    if member and len(lines) == 2:
        lines.append(f"类中没有名为 {member} 的成员")
    text = "\n".join(line for line in lines if line)
    return text[:limit] + ("\n…（已截断，可用 类名.成员 查询单个成员）" if len(text) > limit else "")
