"""Cocos Creator projects. The engine repo (cocos4) has no editor, asset importer or builder, so building
needs an installed Cocos Creator; the engine source still serves as the API reference."""
import json
import re
import shutil
import uuid
from functools import lru_cache
from pathlib import Path

from ..config import find_executable, source_dir
from .base import BuildResult, Engine, error_lines, run_process, write_if_missing

CANDIDATES = ["C:/ProgramData/cocos/editors/Creator/*/CocosCreator.exe",
              "C:/CocosDashboard/resources/.editors/Creator/*/CocosCreator.exe",
              "/Applications/Cocos/Creator/*/CocosCreator.app/Contents/MacOS/CocosCreator"]

GAME_ROOT = """import { _decorator, Component, director, Director, Node, Scene } from 'cc';
const { ccclass } = _decorator;

/** 若境入口组件：场景加载后自动挂到场景根节点，游戏逻辑从这里开始用代码搭建。 */
@ccclass('GameRoot')
export class GameRoot extends Component {
    start() {
        console.log(%s);
    }

    update(dt: number) {}
}

director.on(Director.EVENT_AFTER_SCENE_LAUNCH, (scene: Scene) => {
    if (!scene.getComponentInChildren(GameRoot)) {
        const node = new Node('GameRoot');
        scene.addChild(node);
        node.addComponent(GameRoot);
    }
});
"""


def _meta(importer: str, version: str, **extra) -> str:
    return json.dumps({"ver": version, "importer": importer, "imported": True, "uuid": str(uuid.uuid4()),
                       "files": [], "subMetas": {}, "userData": extra}, indent=2)


def _creator_hint(path: Path) -> Path | None:
    if path.name.lower() == "cocosdashboard.exe":
        path = path.parent
    if not path.is_dir():
        return path
    editor = path / "CocosCreator.exe"
    if editor.is_file():
        return editor
    return next((exe for exe in sorted(path.glob("resources/.editors/Creator/*/CocosCreator.exe"), reverse=True)
                 if exe.is_file()), None)


class CocosEngine(Engine):
    id = "cocos"
    name = "Cocos Creator"
    guide_file = "cocos.md"

    def executable(self) -> str | None:
        return find_executable(self.settings.get("engines.cocos_creator_path", ""), "COCOS_CREATOR",
                               ["CocosCreator"], CANDIDATES, resolve_hint=_creator_hint)

    def availability(self) -> tuple[bool, str]:
        exe = self.executable()
        if exe:
            return True, exe
        return False, "需要安装 Cocos Creator 3.8+（cocos4 引擎仓库不含编辑器与构建器），可生成工程但无法构建"

    def scaffold(self, game_dir: Path, project: dict) -> None:
        slug = re.sub(r"[^a-z0-9-]", "-", project["name"].lower()).strip("-") or "ruojing-game"
        write_if_missing(game_dir / "package.json", json.dumps(
            {"name": slug, "uuid": str(uuid.uuid4()), "version": "3.8.6", "creator": {"version": "3.8.6"},
             "type": project.get("dimension", "2d")}, indent=2))
        write_if_missing(game_dir / "tsconfig.json", json.dumps(
            {"extends": "./temp/tsconfig.cocos.json", "compilerOptions": {"strict": False}}, indent=2))
        write_if_missing(game_dir / "assets/scripts/GameRoot.ts", GAME_ROOT.replace("%s", json.dumps(f"[若境] {project['name']} 启动")))
        write_if_missing(game_dir / "assets/scripts/GameRoot.ts.meta", _meta("typescript", "4.0.24"))
        source = source_dir(self.settings, "engines.cocos_source", "RUOJING_COCOS_SOURCE")
        template = (source / "editor/assets/default_file_content/scene" / f"{project.get('dimension', '2d')}.scene"
                    if source else None)
        scene = game_dir / "assets/scenes/main.scene"
        if template and template.is_file() and not scene.exists():
            scene.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(template, scene)
            scene.with_suffix(".scene.meta").write_text(_meta("scene", "1.1.50"), "utf-8")
        write_if_missing(game_dir / ".gitignore", "library/\ntemp/\nlocal/\nbuild/\nprofiles/\n")

    def preview_path(self, game_dir: Path) -> str | None:
        for name in ("web-mobile", "web-desktop"):
            if (game_dir / "build" / name / "index.html").is_file():
                return f"build/{name}/index.html"
        return None

    async def _build(self, game_dir: Path, platform: str, action: str) -> BuildResult:
        exe = self.executable()
        if not exe:
            return BuildResult(False, action, self.availability()[1])
        code, log = await run_process([exe, "--project", str(game_dir), "--build",
                                       f"platform={platform};debug={'true' if action != 'export' else 'false'}"],
                                      # Creator 是 Electron 应用：宿主环境若带 ELECTRON_RUN_AS_NODE，它会退化成
                                      # Node 进程并拒绝 --project 参数，必须显式移除该变量
                                      env={"ELECTRON_RUN_AS_NODE": None}, timeout=1200)
        # Creator exits 36 when the build succeeded with warnings.
        output = game_dir / "build" / platform
        ok = code in (0, 36) and output.is_dir()
        if code in (0, 36) and platform in {"web-desktop", "web-mobile"} and not (output / "index.html").is_file():
            ok = False
            log += f"\nCocos Creator 未生成网页入口：build/{platform}/index.html"
        errors = error_lines(log)
        return BuildResult(ok, action, ("\n".join(errors) + "\n\n" if errors else "") + log[-4000:],
                           [f"build/{platform}"] if ok else [])

    async def validate(self, game_dir: Path) -> BuildResult:
        return await self._build(game_dir, "web-desktop", "validate")

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        platform = {"web": "web-mobile", "windows": "windows", "android": "android"}.get(target or "web", target)
        return await self._build(game_dir, platform, "export")

    def lookup_api(self, query: str) -> str:
        source = source_dir(self.settings, "engines.cocos_source", "RUOJING_COCOS_SOURCE")
        files = _ts_files(str(source)) if source else []
        if not files:
            return "未找到 Cocos 引擎源码。可在 设置 → 引擎 → Cocos 源码目录 中配置。"
        name = query.strip().split(".")[0]
        pattern = re.compile(rf"export\s+(?:abstract\s+)?(?:class|interface|enum|function|const)\s+{re.escape(name)}\b")
        for path in files:
            text = path.read_text("utf-8", errors="ignore")
            found = pattern.search(text)
            if found:
                return _outline(path, text, found.start())
        return f"Cocos 引擎源码中没有导出名为 {name} 的类/函数。"


@lru_cache(maxsize=2)
def _ts_files(source: str) -> list[Path]:
    root = Path(source) / "cocos"
    return sorted(p for p in root.rglob("*.ts") if not p.name.endswith(".d.ts")) if root.is_dir() else []


def _outline(path: Path, text: str, start: int, limit: int = 7000) -> str:
    """The declaration plus its public members (doc comments kept, bodies dropped)."""
    doc = text.rfind("/**", 0, start)
    body = text[doc if doc >= 0 and start - doc < 3000 else start:]
    lines, depth = [], 0
    for line in body.splitlines():
        stripped = line.strip()
        if depth <= 1 and (stripped.startswith(("/**", "*", "public", "get ", "set ", "static", "export", "@"))
                           or re.match(r"^[a-zA-Z_]\w*\s*[(:<?]", stripped)) and not stripped.startswith(("private", "protected")):
            lines.append(line.rstrip())
        depth += line.count("{") - line.count("}")
        if depth <= 0 and len(lines) > 1 and "}" in line:
            break
        if sum(len(l) for l in lines) > limit:
            lines.append("…（已截断）")
            break
    return f"// {path.as_posix()}\n" + "\n".join(lines)
