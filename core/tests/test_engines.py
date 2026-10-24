import asyncio
import shutil
import os
from pathlib import Path

import pytest

from ruojing.config import Settings
from ruojing.engines import create_engines

# Point RUOJING_GODOT_SOURCE at a local godot checkout to run the API lookup test.
GODOT_SOURCE = Path(os.environ.get("RUOJING_GODOT_SOURCE") or "/nonexistent")


@pytest.fixture
def engines(tmp_path):
    return create_engines(Settings(tmp_path / "settings.json"))


@pytest.mark.parametrize("engine_id", ["godot", "web", "cocos", "unity", "unreal"])
@pytest.mark.parametrize("dimension", ["2d", "3d"])
def test_scaffolds_write_projects(engines, tmp_path, engine_id, dimension):
    game = tmp_path / engine_id
    game.mkdir()
    engines[engine_id].scaffold(game, {"name": "Demo Game", "dimension": dimension})
    files = {p.relative_to(game).as_posix() for p in game.rglob("*") if p.is_file()}
    expected = {"godot": "project.godot", "web": "index.html", "cocos": "assets/scripts/GameRoot.ts",
                "unity": "Assets/Editor/RuoJingBuild.cs", "unreal": "DemoGame.uproject"}[engine_id]
    assert expected in files


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_web_validation_catches_syntax_and_missing_files(engines, tmp_path):
    web = engines["web"]
    web.scaffold(tmp_path, {"name": "t", "dimension": "2d"})
    assert asyncio.run(web.validate(tmp_path)).ok
    (tmp_path / "src/main.js").write_text("import { x } from './missing.js';\nfunction (\n", "utf-8")
    result = asyncio.run(web.validate(tmp_path))
    assert not result.ok
    assert "missing.js" in result.log and "语法错误" in result.log


def test_web_3d_scaffold_vendors_three_when_available(engines, tmp_path):
    from ruojing.engines.web import three_source
    engines["web"].scaffold(tmp_path, {"name": "t", "dimension": "3d"})
    html = (tmp_path / "index.html").read_text("utf-8")
    if three_source():
        assert (tmp_path / "vendor/three/three.module.js").is_file()
        assert (tmp_path / "vendor/three/addons/loaders/GLTFLoader.js").is_file()
        assert "three.js authors" in (tmp_path / "vendor/three/LICENSE").read_text("utf-8")
        assert "./vendor/three/three.module.js" in html
    else:
        assert "unpkg.com" not in html
        assert "importmap" not in html
        assert "webgl2" in (tmp_path / "src/main.js").read_text("utf-8").lower()


@pytest.mark.parametrize("layout", ["npm", "bundled"])
def test_web_3d_scaffold_resolves_complete_offline_runtime(engines, tmp_path, monkeypatch, layout):
    from ruojing.engines import web

    source = tmp_path / "source"
    for relative in web.THREE_FILES:
        target = relative.replace("examples/jsm/", "addons/").removeprefix("build/")
        file = source / (relative if layout == "npm" else target)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"// {relative}", "utf-8")
    monkeypatch.setattr(web, "THREE_SOURCES", [source])
    game = tmp_path / "game"
    engines["web"].scaffold(game, {"name": "Offline", "dimension": "3d"})
    assert web.three_source() == source
    for src, target in web._three_files(source):
        assert (game / "vendor/three" / target).read_bytes() == src.read_bytes()
    assert "./vendor/three/three.module.js" in (game / "index.html").read_text("utf-8")
    assert "from 'three'" in (game / "src/main.js").read_text("utf-8")


def test_web_3d_runtime_rejects_partial_bundle(tmp_path, monkeypatch):
    from ruojing.engines import web

    source = tmp_path / "partial"
    source.mkdir()
    (source / "three.module.js").write_text("import './three.core.js';", "utf-8")
    monkeypatch.setattr(web, "THREE_SOURCES", [source])
    assert web.three_source() is None
    assert not web.vendor_three(tmp_path / "game")
    assert not (tmp_path / "game/vendor").exists()


def test_web_3d_scaffold_falls_back_to_local_webgl2(engines, tmp_path, monkeypatch):
    monkeypatch.setattr("ruojing.engines.web.vendor_three", lambda _: False)
    engines["web"].scaffold(tmp_path, {"name": "Offline", "dimension": "3d"})
    html = (tmp_path / "index.html").read_text("utf-8")
    script = (tmp_path / "src/main.js").read_text("utf-8")
    assert "http://" not in html and "https://" not in html
    assert "importmap" not in html
    assert "from 'three'" not in script and 'from "three"' not in script
    assert "webgl2" in script.lower()


@pytest.mark.skipif(not (GODOT_SOURCE / "doc/classes").is_dir(), reason="godot source not present")
def test_godot_api_lookup(engines):
    assert "move_and_slide" in engines["godot"].lookup_api("CharacterBody2D")
    assert "tween_property(" in engines["godot"].lookup_api("Tween.tween_property")
    assert "CharacterBody2D" in engines["godot"].lookup_api("characterbody")


def test_missing_editors_report_unavailable_not_crash(engines, tmp_path):
    for engine_id in ("cocos", "unity", "unreal"):
        engine = engines[engine_id]
        if engine.executable():
            continue
        engine.scaffold(tmp_path / engine_id, {"name": "x", "dimension": "3d"})
        result = asyncio.run(engine.validate(tmp_path / engine_id))
        assert not result.ok
        assert "未找到" in result.log or "需要" in result.log
