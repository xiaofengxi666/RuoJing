"""HTML5 web mini-games: plain ES modules, Canvas 2D for 2D and three.js for 3D, no build step.

Validation is static (node --check + local reference resolution); `run` loads the page in a headless
Chromium/Edge so runtime errors reported by the injected console hook reach the QA expert."""
import re
import html
import json
import shutil
import tempfile
import uuid
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from ..config import find_executable
from ..paths import filesystem_path
from ..storage import write_archive
from .base import BuildResult, Engine, run_process, write_if_missing
from .web_dependencies import stylesheet_references
from .web_vendor import lookup_vendor
from .rule_source import RULE_MODULE, inspect_rule_source
from .web_markers import residual_warnings, unfinished_parts

ROOT = Path(__file__).resolve().parents[3]
THREE_SOURCES = [filesystem_path(Path(__file__).with_name("vendor") / "three"),
                 filesystem_path(ROOT / "web" / "node_modules" / "three")]
# LICENSE 随游戏一起复制：扩展文件没有版权头，MIT 要求随副本保留许可声明（游戏可能被售卖分发）。
THREE_FILES = ["build/three.module.js", "build/three.core.js", "examples/jsm/loaders/GLTFLoader.js",
               "examples/jsm/utils/BufferGeometryUtils.js", "examples/jsm/controls/OrbitControls.js",
               # 后处理链：EffectComposer 依赖 ShaderPass/MaskPass，UnrealBloomPass 依赖 CopyShader
               # 与 LuminosityHighPassShader，OutputPass/FXAAPass/FilmPass 依赖各自的 Shader。
               "examples/jsm/postprocessing/EffectComposer.js", "examples/jsm/postprocessing/RenderPass.js",
               "examples/jsm/postprocessing/ShaderPass.js", "examples/jsm/postprocessing/Pass.js",
               "examples/jsm/postprocessing/MaskPass.js", "examples/jsm/postprocessing/UnrealBloomPass.js",
               "examples/jsm/postprocessing/OutputPass.js", "examples/jsm/postprocessing/FXAAPass.js",
               "examples/jsm/postprocessing/FilmPass.js", "examples/jsm/shaders/CopyShader.js",
               "examples/jsm/shaders/LuminosityHighPassShader.js", "examples/jsm/shaders/OutputShader.js",
               "examples/jsm/shaders/FXAAShader.js", "examples/jsm/shaders/VignetteShader.js",
               "examples/jsm/shaders/FilmShader.js",
               # 技能包 three.js 正文推荐的两项：带骨骼模型多实例克隆，无 HDR 文件时的 PBR 环境光。
               "examples/jsm/utils/SkeletonUtils.js", "examples/jsm/environments/RoomEnvironment.js", "LICENSE"]
MEADOW_MODULES = ("ruojing-meadow.js", "ruojing-meadow-flora.js", "ruojing-spellfx.js")
VENDOR_DIR = Path(__file__).with_name("vendor")
PRODUCTION_KIT = ("ruojing-production.js", "ruojing-bootstrap.js", "ruojing-coplay.js", "ruojing-juice.js", "ruojing-synth.js",
                  "ruojing-ui.js", "ruojing-ui.css")
BROWSERS = ["C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
            "C:/Program Files/Google/Chrome/Application/chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
IMPORT = re.compile(r"""(?:import|export)\s[^'"]*?from\s*["']([^"']+)["']|import\s*\(\s*["']([^"']+)["']\s*\)|import\s+["']([^"']+)["']""")

INDEX_2D = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
  <title>{name}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <canvas id="game"></canvas>
  <script type="module" src="src/main.js"></script>
</body>
</html>
"""

INDEX_3D = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
  <title>{name}</title>
  <link rel="stylesheet" href="style.css">
  <script type="importmap">
  {{ "imports": {{ "three": "{three}", "three/addons/": "{addons}" }} }}
  </script>
</head>
<body>
  <script type="module" src="src/main.js"></script>
</body>
</html>
"""

STYLE = """html, body { margin: 0; height: 100%; background: #10131a; overflow: hidden; touch-action: none; }
canvas { display: block; width: 100vw; height: 100vh; }
"""

MAIN_2D = """// {name} — Canvas 2D 小游戏入口。
import {{ bindMovementKeyboard }} from '../vendor/ruojing-movement.js';

const canvas = document.getElementById('game');
const ctx = canvas.getContext('2d');
let pointer = null;
let paused = false;
let last = performance.now();
function resume() {{
  if (paused) last = performance.now();
  paused = false;
}}
const movement = bindMovementKeyboard({{
  onPress: resume,
  onSuspend() {{ pointer = null; paused = true; }},
}});
const player = {{ x: innerWidth / 2, y: innerHeight / 2, speed: 260 }};
const clamp = (value, size) => size < 36 ? size / 2 : Math.max(18, Math.min(size - 18, value));
function point(e) {{
  const rect = canvas.getBoundingClientRect();
  return {{ x: e.clientX - rect.left, y: e.clientY - rect.top, id: e.pointerId }};
}}
canvas.addEventListener('pointerdown', (e) => {{
  if (pointer) return;
  resume();
  pointer = point(e);
  canvas.setPointerCapture(e.pointerId);
}});
canvas.addEventListener('pointermove', (e) => {{ if (pointer?.id === e.pointerId) pointer = point(e); }});
for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) {{
  canvas.addEventListener(event, (e) => {{ if (pointer?.id === e.pointerId) pointer = null; }});
}}

function resize() {{
  const ratio = Math.min(devicePixelRatio || 1, 2);
  canvas.width = Math.round(innerWidth * ratio);
  canvas.height = Math.round(innerHeight * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  player.x = clamp(player.x, innerWidth);
  player.y = clamp(player.y, innerHeight);
}}
addEventListener('resize', resize);
resize();

function frame(now) {{
  const dt = Math.max(0, Math.min((now - last) / 1000, 0.05));
  last = now;
  if (!paused) {{
    let dx = movement.x;
    let dy = movement.y;
    if (pointer) {{ dx = pointer.x - player.x; dy = pointer.y - player.y; }}
    const distance = Math.hypot(dx, dy);
    if (distance > 0) {{
      const step = pointer ? Math.min(player.speed * dt, distance) : player.speed * dt;
      player.x = clamp(player.x + dx / distance * step, innerWidth);
      player.y = clamp(player.y + dy / distance * step, innerHeight);
    }}
  }}
  ctx.fillStyle = '#10131a';
  ctx.fillRect(0, 0, innerWidth, innerHeight);
  ctx.fillStyle = '#5ad1ff';
  ctx.beginPath();
  ctx.arc(player.x, player.y, 18, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#e6e9ef';
  ctx.font = '20px sans-serif';
  ctx.fillText({name_literal}, 24, 36);
  ctx.font = '13px sans-serif';
  ctx.fillStyle = '#a6b4c8';
  ctx.fillText(paused ? '已暂停 · 按方向键或触碰画面继续' : '方向键 / WASD 移动 · 触碰画面移动', 24, 62);
  ctx.fillText('基础交互示例 · 提交创意后由专家制作完整游戏', 24, innerHeight - 24);
  requestAnimationFrame(frame);
}}
requestAnimationFrame(frame);
"""

MAIN_3D = """// {name} — three.js 3D 小游戏入口。
import * as THREE from 'three';

const renderer = new THREE.WebGLRenderer({{ antialias: true }});
renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.shadowMap.enabled = true;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color('#10131a');
const camera = new THREE.PerspectiveCamera(60, innerWidth / innerHeight, 0.1, 200);
camera.position.set(0, 4, 8);
camera.lookAt(0, 0, 0);

scene.add(new THREE.HemisphereLight('#ffffff', '#334', 1.2));
const sun = new THREE.DirectionalLight('#ffffff', 2);
sun.position.set(5, 10, 4);
sun.castShadow = true;
scene.add(sun);

const ground = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), new THREE.MeshStandardMaterial({{ color: '#2a3140' }}));
ground.rotation.x = -Math.PI / 2;
ground.receiveShadow = true;
scene.add(ground);

const box = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({{ color: '#5ad1ff' }}));
box.position.y = 0.5;
box.castShadow = true;
scene.add(box);

addEventListener('resize', () => {{
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
}});

const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {{
  box.rotation.y += clock.getDelta();
  renderer.render(scene, camera);
}});
"""

# Keep the generated 3D starter runnable in an offline install when no local
# three.js package is available. The fallback deliberately has no imports so
# validation and preview do not depend on a network or a hidden CDN.
MAIN_WEBGL2 = """// __GAME_NAME__ — 原生 WebGL2 3D 小游戏入口。
const canvas = document.createElement('canvas');
canvas.id = 'game';
document.body.appendChild(canvas);
const gl = canvas.getContext('webgl2', {{ antialias: true }});
if (!gl) {{
  document.body.textContent = '当前浏览器不支持 WebGL2';
  throw new Error('WebGL2 is unavailable');
}}

const vertexSource = `#version 300 es
in vec2 position;
uniform float time;
void main() {{
  float c = cos(time), s = sin(time);
  vec2 p = vec2(position.x * c - position.y * s, position.x * s + position.y * c);
  gl_Position = vec4(p, 0.0, 1.0);
}}`;
const fragmentSource = `#version 300 es
precision highp float;
uniform float time;
out vec4 color;
void main() {{
  color = vec4(0.18 + 0.12 * sin(time), 0.62, 0.92, 1.0);
}}`;
function compile(type, source) {{
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
  return shader;
}}
const program = gl.createProgram();
gl.attachShader(program, compile(gl.VERTEX_SHADER, vertexSource));
gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fragmentSource));
gl.linkProgram(program);
if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
const buffer = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-0.6, -0.45, 0.6, -0.45, 0.0, 0.65]), gl.STATIC_DRAW);
const position = gl.getAttribLocation(program, 'position');
const time = gl.getUniformLocation(program, 'time');
function resize() {{
  const ratio = Math.min(devicePixelRatio || 1, 2);
  canvas.width = Math.round(innerWidth * ratio);
  canvas.height = Math.round(innerHeight * ratio);
  canvas.style.width = '100vw';
  canvas.style.height = '100vh';
}}
addEventListener('resize', resize);
resize();
window.__ruojingInspect = () => ({{ phase: 'playing', score: 0 }});
function frame(now) {{
  resize();
  gl.viewport(0, 0, canvas.width, canvas.height);
  gl.clearColor(0.06, 0.075, 0.1, 1.0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
  gl.uniform1f(time, now / 1000);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  requestAnimationFrame(frame);
}}
requestAnimationFrame(frame);
"""


def missing_production_modules(store, pid: str) -> list[tuple[str, bytes, None]]:
    """Keep an existing bootstrap at the project's own version."""
    existing = set(store.list_game_files(pid))
    missing = [name for name in PRODUCTION_KIT if "vendor/" + name not in existing]
    bootstrap = "vendor/ruojing-bootstrap.js"
    if "ruojing-coplay.js" in missing and bootstrap in existing:
        # Older bootstraps do not use this module. Adding an unused file here
        # would change the revision before the first playtest of a repair.
        source = store.read_game_file(pid, bootstrap)
        if not any("./ruojing-coplay.js" in group for group in IMPORT.findall(source)):
            missing.remove("ruojing-coplay.js")
    return [("vendor/" + name, (VENDOR_DIR / name).read_bytes(), None) for name in missing]


def three_runtime_paths():
    return [relative.replace("examples/jsm/", "addons/").removeprefix("build/") for relative in THREE_FILES]


def _three_files(source: Path) -> list[tuple[Path, str]]:
    """Resolve both the npm layout and the flattened, bundled runtime."""
    packaged = (source / "build/three.module.js").is_file()
    return [(source / (relative if packaged else target), target)
            for relative, target in zip(THREE_FILES, three_runtime_paths())]


def three_source() -> Path | None:
    # A partial install must not generate a page with broken local imports.
    return next((p for p in THREE_SOURCES if all(src.is_file() for src, _ in _three_files(p))), None)


def vendor_three(game_dir: Path) -> bool:
    source = three_source()
    if source is None:
        return False
    for src, relative in _three_files(source):
        dst = game_dir / "vendor/three" / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    write_if_missing(game_dir / "vendor/ruojing-models.js",
                     (Path(__file__).with_name("vendor") / "ruojing-models.js").read_text("utf-8"))
    return True


class WebEngine(Engine):
    id = "web"
    name = "网页小游戏 (HTML5)"
    guide_file = "web.md"

    def lookup_api(self, query: str) -> str:
        if query.strip().casefold() == "drawsprite":
            return (Path(__file__).with_name("guides") / "web-draw-sprite.md").read_text("utf-8")
        return lookup_vendor(query) or "可查 drawSprite、vendor、内置模块文件名或导出名，如 createJuice。"

    def node(self) -> str | None:
        return find_executable(self.settings.get("engines.node_path", ""), "NODE", ["node"])

    def browser(self) -> str | None:
        return find_executable(self.settings.get("engines.browser_path", ""), "RUOJING_BROWSER",
                               ["msedge", "chrome", "chromium", "google-chrome"], BROWSERS)

    def availability(self) -> tuple[bool, str]:
        parts = ["浏览器内即可试玩"]
        parts.append(f"语法检查：{'node' if self.node() else '不可用（未找到 node）'}")
        parts.append(f"无头冒烟测试：{'可用' if self.browser() else '不可用（未找到 Edge/Chrome）'}")
        return True, "；".join(parts)

    def scaffold(self, game_dir: Path, project: dict) -> None:
        name = project["name"].replace("\r", " ").replace("\n", " ").replace("\u2028", " ").replace("\u2029", " ")
        if not (game_dir / "index.html").exists():
            for module in PRODUCTION_KIT:
                write_if_missing(game_dir / "vendor" / module, (VENDOR_DIR / module).read_text("utf-8"))
        write_if_missing(game_dir / "vendor/ruojing-movement.js",
                         (Path(__file__).with_name("vendor") / "ruojing-movement.js").read_text("utf-8"))
        if project.get("dimension") == "3d":
            local = vendor_three(game_dir)
            if local:
                if project.get("quality") == "ultra" and not (game_dir / "index.html").exists() and not (game_dir / "src/main.js").exists():
                    for module in MEADOW_MODULES:
                        write_if_missing(game_dir / "vendor" / module, (VENDOR_DIR / module).read_text("utf-8"))
                write_if_missing(game_dir / "vendor/ruojing-rig.js",
                                 (Path(__file__).with_name("vendor") / "ruojing-rig.js").read_text("utf-8"))
                write_if_missing(game_dir / "index.html", INDEX_3D.format(
                    name=html.escape(name), three="./vendor/three/three.module.js",
                    addons="./vendor/three/addons/"))
                write_if_missing(game_dir / "src/main.js", MAIN_3D.format(name=name))
            else:
                write_if_missing(game_dir / "index.html", INDEX_2D.format(name=html.escape(name)))
                write_if_missing(game_dir / "src/main.js", MAIN_WEBGL2.format().replace("__GAME_NAME__", name))
        else:
            write_if_missing(game_dir / "index.html", INDEX_2D.format(name=html.escape(name)))
            write_if_missing(game_dir / "src/main.js", MAIN_2D.format(name=name, name_literal=json.dumps(name)))
        write_if_missing(game_dir / "style.css", STYLE)
        (game_dir / "assets").mkdir(exist_ok=True)

    def preview_path(self, game_dir: Path) -> str | None:
        return "index.html" if (game_dir / "index.html").is_file() else None

    async def validate(self, game_dir: Path) -> BuildResult:
        problems = unfinished_parts(game_dir)
        index = game_dir / "index.html"
        if not index.is_file():
            return BuildResult(False, "validate", "缺少 index.html")
        document = _WebDocument()
        document.feed(index.read_text("utf-8", errors="replace"))
        problems += _missing_references(game_dir, index, document.references)
        for source, module in document.scripts:
            if module:
                specifiers = [next(s for s in groups if s) for groups in IMPORT.findall(source)]
                problems += _missing_references(game_dir, index, [s for s in specifiers if s.startswith(".")])
        scripts = [p for p in game_dir.rglob("*") if p.suffix in {".js", ".mjs"} and "vendor" not in p.parts
                   and "build" not in p.relative_to(game_dir).parts]
        for script in scripts:
            text = script.read_text("utf-8", errors="replace")
            relative = script.relative_to(game_dir).as_posix()
            if relative in {RULE_MODULE, f"trial/{RULE_MODULE}"}:
                _, errors = inspect_rule_source(text, relative)
                problems += errors
            specifiers = [next(s for s in groups if s) for groups in IMPORT.findall(text)]
            problems += _missing_references(game_dir, script, [s for s in specifiers if s.startswith(".")])
        node = self.node()
        checked = 0
        for stylesheet in game_dir.rglob("*.css"):
            if any(part in {"vendor", "build", "node_modules"} for part in stylesheet.relative_to(game_dir).parts):
                continue
            css = stylesheet.read_text("utf-8", errors="replace")
            problems += _missing_references(game_dir, stylesheet, stylesheet_references(css))
        if node:
            sources = [(script.relative_to(game_dir).as_posix(), script.read_bytes(), True) for script in scripts]
            sources += [(f"index.html 内联脚本 {i + 1}", source.encode("utf-8"), module)
                        for i, (source, module) in enumerate(document.scripts)]
            for relative, source, module in sources:
                # Browsers load these as ES modules; plain `node --check` silently passes broken ESM .js files.
                code, log = await run_process([node, "--input-type=" + ("module" if module else "commonjs"), "--check"],
                                              timeout=30, input=source)
                checked += 1
                if code != 0:
                    log = log.replace("[stdin]", relative).split("\n    at ")[0]
                    problems.append(f"{relative} 语法错误：\n{log.strip()[-1500:]}")
        log = "\n".join(problems) if problems else f"静态检查通过：{len(scripts) + len(document.scripts)} 个脚本" + (
            f"，{checked} 个已做语法检查" if checked else "；未找到 Node，未执行脚本语法检查")
        return BuildResult(not problems, "validate", "\n".join([log, *residual_warnings(game_dir)]))

    async def smoke(self, url: str, seconds: float = 6, ready_marker: str | None = None) -> BuildResult:
        """Require current-page execution and, for compiled runtimes, an explicit initialized marker."""
        browser = self.browser()
        if not browser:
            return BuildResult(False, "run", "未找到 Edge/Chrome，无法进行无头冒烟测试（可在设置中配置 browser_path）",
                               error_code="BROWSER_MISSING")
        token = uuid.uuid4().hex
        parts = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                 if key != "__ruojing_smoke"]
        query.append(("__ruojing_smoke", token))
        probe_url = urlunsplit(parts._replace(query=urlencode(query)))
        # 优先用 CDP 按真实时间等页面加载完成。--dump-dom + --virtual-time-budget 会让页面
        # 在预算内尽量快进：3D 页面（软件渲染）要渲染的帧数远超 6 秒真实负载，进程可能
        # 一直不退出，最终被外层超时终止，表现为“浏览器运行失败（退出码 -1）/进程超时”。
        from ..playtesting import probe_document
        details = ""
        document = _SmokeDocument()
        try:
            document_html, notes = await probe_document(browser, probe_url, seconds)
            details = notes[-3000:]
            document.feed(document_html)
        except (ValueError, OSError, TimeoutError) as error:
            # CDP 探测不可用时退回 --dump-dom（会快进虚拟时间，慢但可用）。
            args = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                    "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required",
                    "--enable-logging=stderr", "--v=0", f"--virtual-time-budget={int(seconds * 1000)}", "--dump-dom", probe_url]
            # A fresh profile prevents an existing desktop browser from swallowing
            # this headless invocation and returning without rendering our page.
            with tempfile.TemporaryDirectory(prefix="ruojing-smoke-", ignore_cleanup_errors=True) as profile:
                args.insert(1, f"--user-data-dir={profile}")
                code, log = await run_process(args, timeout=seconds + 60)
            console = [line for line in log.splitlines() if "CONSOLE" in line or "Uncaught" in line]
            details = "\n".join(console[-80:]) or f"CDP 探测失败（{error}），已退回 --dump-dom"
            if code != 0:
                return BuildResult(False, "run", f"浏览器运行失败（退出码 {code}）。\n" + (details or log[-3000:]))
            if not log.strip():
                return BuildResult(False, "run", "浏览器没有返回页面内容。\n" + details)
            document = _SmokeDocument()
            document.feed(log)
        attrs = document.attributes
        if attrs.get("data-ruojing-smoke") != token or attrs.get("data-ruojing-smoke-url") != probe_url:
            return BuildResult(False, "run", "未取得当前页面的加载和脚本执行凭据；请检查预览地址是否可达、页面是否完成加载。\n" + details)
        if ready_marker and attrs.get(f"data-{ready_marker}") != "true":
            return BuildResult(False, "run", f"页面已加载，但未取得 {ready_marker} 初始化完成凭据；不能认定编译后核心已在浏览器运行。\n" + details)
        errors = attrs.get("data-ruojing-smoke-errors")
        if errors != "0":
            return BuildResult(False, "run", f"页面运行检查失败（运行时错误数：{errors or '未知'}）。\n" + details)
        return BuildResult(True, "run", "已确认目标页面加载完成并执行了 JavaScript，冒烟期间未记录运行时错误。\n" + details)

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        if problems := unfinished_parts(game_dir):
            return BuildResult(False, "export", "Web 发布包未导出：\n" + "\n".join(problems))
        out = game_dir / "build" / "web.zip"
        out.parent.mkdir(parents=True, exist_ok=True)
        count = write_archive(game_dir, out)
        log = "\n".join([f"已打包 {count} 个文件，可直接部署到任意静态服务器", *residual_warnings(game_dir)])
        return BuildResult(True, "export", log, ["build/web.zip"])


class _WebDocument(HTMLParser):
    """Ignore commented markup and data scripts; collect actual browser script bodies."""

    def __init__(self):
        super().__init__()
        self.references: list[str] = []
        self.scripts: list[tuple[str, bool]] = []
        self._script: list[str] | None = None
        self._module = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.references.extend(value for key, value in attrs.items() if key in {"src", "href"} and value)
        if tag == "script" and not attrs.get("src"):
            kind = (attrs.get("type") or "").lower().strip()
            if kind in {"", "module", "text/javascript", "application/javascript"}:
                self._script = []
                self._module = kind == "module"

    def handle_data(self, data):
        if self._script is not None:
            self._script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            self.scripts.append(("".join(self._script), self._module))
            self._script = None


class _SmokeDocument(HTMLParser):
    """Read real DOM attributes, never marker strings embedded in the injected script's source."""

    def __init__(self):
        super().__init__()
        self.attributes: dict[str, str | None] = {}

    def handle_starttag(self, tag, attrs):
        if tag == "html" and not self.attributes:
            self.attributes = dict(attrs)


def _missing_references(game_dir: Path, owner: Path, references: list[str]) -> list[str]:
    missing = []
    for ref in references:
        ref = ref.strip()
        parts = urlsplit(ref)
        if parts.scheme or parts.netloc or not parts.path:
            continue
        path = unquote(parts.path)
        target = (game_dir / path.lstrip("/")) if path.startswith("/") else (owner.parent / path)
        if not target.resolve().is_relative_to(game_dir.resolve()) or not target.is_file():
            missing.append(f"{owner.relative_to(game_dir).as_posix()} 引用的文件不存在：{ref}")
    return missing
