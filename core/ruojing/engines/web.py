"""HTML5 web mini-games: plain ES modules, Canvas 2D for 2D and three.js for 3D, no build step.

Validation is static (node --check + local reference resolution); `run` loads the page in a headless
Chromium/Edge so runtime errors reported by the injected console hook reach the QA expert."""
import re
import shutil
import uuid
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..config import find_executable
from .base import BuildResult, Engine, run_process, write_if_missing

ROOT = Path(__file__).resolve().parents[3]
THREE_SOURCES = [Path(__file__).with_name("vendor") / "three", ROOT / "web" / "node_modules" / "three"]
THREE_FILES = ["build/three.module.js", "build/three.core.js", "examples/jsm/loaders/GLTFLoader.js",
               "examples/jsm/utils/BufferGeometryUtils.js", "examples/jsm/controls/OrbitControls.js"]
BROWSERS = ["C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
            "C:/Program Files/Google/Chrome/Application/chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
REFERENCE = re.compile(r"""(?:src|href)\s*=\s*["']([^"'#?]+)["']""", re.I)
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
const canvas = document.getElementById('game');
const ctx = canvas.getContext('2d');
const keys = new Set();
addEventListener('keydown', (e) => keys.add(e.code));
addEventListener('keyup', (e) => keys.delete(e.code));

function resize() {{
  canvas.width = innerWidth * devicePixelRatio;
  canvas.height = innerHeight * devicePixelRatio;
  ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
}}
addEventListener('resize', resize);
resize();

const player = {{ x: innerWidth / 2, y: innerHeight / 2, speed: 260 }};
let last = performance.now();

function frame(now) {{
  const dt = Math.min((now - last) / 1000, 0.05);
  last = now;
  if (keys.has('ArrowLeft') || keys.has('KeyA')) player.x -= player.speed * dt;
  if (keys.has('ArrowRight') || keys.has('KeyD')) player.x += player.speed * dt;
  if (keys.has('ArrowUp') || keys.has('KeyW')) player.y -= player.speed * dt;
  if (keys.has('ArrowDown') || keys.has('KeyS')) player.y += player.speed * dt;
  ctx.fillStyle = '#10131a';
  ctx.fillRect(0, 0, innerWidth, innerHeight);
  ctx.fillStyle = '#5ad1ff';
  ctx.beginPath();
  ctx.arc(player.x, player.y, 18, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#e6e9ef';
  ctx.font = '20px sans-serif';
  ctx.fillText('{name}', 24, 36);
  requestAnimationFrame(frame);
}}
requestAnimationFrame(frame);
"""

MAIN_3D = """// {name} — three.js 3D 小游戏入口。
import * as THREE from 'three';

const renderer = new THREE.WebGLRenderer({{ antialias: true }});
renderer.setPixelRatio(devicePixelRatio);
renderer.setSize(innerWidth, innerHeight);
renderer.shadowMap.enabled = true;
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


def three_source() -> Path | None:
    return next((p for p in THREE_SOURCES if (p / "build/three.module.js").is_file()), None)


def vendor_three(game_dir: Path) -> bool:
    source = three_source()
    if source is None:
        return False
    for relative in THREE_FILES:
        src = source / relative
        if src.is_file():
            dst = game_dir / "vendor/three" / relative.replace("examples/jsm/", "addons/").replace("build/", "")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    return True


class WebEngine(Engine):
    id = "web"
    name = "网页小游戏 (HTML5)"
    guide_file = "web.md"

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
        name = project["name"].replace("<", "").replace(">", "")
        if project.get("dimension") == "3d":
            local = vendor_three(game_dir)
            three = "./vendor/three/three.module.js" if local else "https://unpkg.com/three@0.180.0/build/three.module.js"
            addons = "./vendor/three/addons/" if local else "https://unpkg.com/three@0.180.0/examples/jsm/"
            write_if_missing(game_dir / "index.html", INDEX_3D.format(name=name, three=three, addons=addons))
            write_if_missing(game_dir / "src/main.js", MAIN_3D.format(name=name))
        else:
            write_if_missing(game_dir / "index.html", INDEX_2D.format(name=name))
            write_if_missing(game_dir / "src/main.js", MAIN_2D.format(name=name))
        write_if_missing(game_dir / "style.css", STYLE)
        (game_dir / "assets").mkdir(exist_ok=True)

    def preview_path(self, game_dir: Path) -> str | None:
        return "index.html" if (game_dir / "index.html").is_file() else None

    async def validate(self, game_dir: Path) -> BuildResult:
        problems: list[str] = []
        index = game_dir / "index.html"
        if not index.is_file():
            return BuildResult(False, "validate", "缺少 index.html")
        html = index.read_text("utf-8", errors="replace")
        problems += _missing_references(game_dir, index, REFERENCE.findall(html))
        scripts = [p for p in game_dir.rglob("*") if p.suffix in {".js", ".mjs"} and "vendor" not in p.parts
                   and "build" not in p.relative_to(game_dir).parts]
        for script in scripts:
            text = script.read_text("utf-8", errors="replace")
            specifiers = [next(s for s in groups if s) for groups in IMPORT.findall(text)]
            problems += _missing_references(game_dir, script, [s for s in specifiers if s.startswith(".")])
        node = self.node()
        checked = 0
        if node:
            for script in scripts:
                # Browsers load these as ES modules; plain `node --check` silently passes broken ESM .js files.
                relative = script.relative_to(game_dir).as_posix()
                code, log = await run_process([node, "--input-type=module", "--check"], timeout=30,
                                              input=script.read_bytes())
                checked += 1
                if code != 0:
                    log = log.replace("[stdin]", relative).split("\n    at ")[0]
                    problems.append(f"{relative} 语法错误：\n{log.strip()[-1500:]}")
        log = "\n".join(problems) if problems else f"静态检查通过：{len(scripts)} 个脚本" + (f"，{checked} 个已做语法检查" if checked else "")
        return BuildResult(not problems, "validate", log)

    async def smoke(self, url: str, seconds: float = 6) -> BuildResult:
        """Require the preview hook to prove this specific page loaded and executed JavaScript."""
        browser = self.browser()
        if not browser:
            return BuildResult(False, "run", "未找到 Edge/Chrome，无法进行无头冒烟测试（可在设置中配置 browser_path）")
        token = uuid.uuid4().hex
        parts = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                 if key != "__ruojing_smoke"]
        query.append(("__ruojing_smoke", token))
        probe_url = urlunsplit(parts._replace(query=urlencode(query)))
        args = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required",
                "--enable-logging=stderr", "--v=0", f"--virtual-time-budget={int(seconds * 1000)}", "--dump-dom", probe_url]
        code, log = await run_process(args, timeout=seconds + 60)
        console = [line for line in log.splitlines() if "CONSOLE" in line or "Uncaught" in line]
        details = "\n".join(console[-80:])
        if code != 0:
            return BuildResult(False, "run", f"浏览器运行失败（退出码 {code}）。\n" + (details or log[-3000:]))
        document = _SmokeDocument()
        document.feed(log)
        attrs = document.attributes
        if attrs.get("data-ruojing-smoke") != token or attrs.get("data-ruojing-smoke-url") != probe_url:
            return BuildResult(False, "run", "未取得当前页面的加载和脚本执行凭据；请检查预览地址是否可达、页面是否完成加载。\n" + details)
        errors = attrs.get("data-ruojing-smoke-errors")
        if errors != "0":
            return BuildResult(False, "run", f"页面运行检查失败（运行时错误数：{errors or '未知'}）。\n" + details)
        return BuildResult(True, "run", "已确认目标页面加载完成并执行了 JavaScript，冒烟期间未记录运行时错误。\n" + details)

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        out = game_dir / "build" / "web.zip"
        out.parent.mkdir(parents=True, exist_ok=True)
        files = [p for p in game_dir.rglob("*") if p.is_file() and "build" not in p.relative_to(game_dir).parts]
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(game_dir).as_posix())
        return BuildResult(True, "export", f"已打包 {len(files)} 个文件，可直接部署到任意静态服务器", ["build/web.zip"])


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
        if re.match(r"^(https?:|data:|blob:|mailto:|//)", ref) or not ref.strip():
            continue
        target = (game_dir / ref.lstrip("/")) if ref.startswith("/") else (owner.parent / ref)
        if not target.resolve().exists():
            missing.append(f"{owner.relative_to(game_dir).as_posix()} 引用的文件不存在：{ref}")
    return missing
