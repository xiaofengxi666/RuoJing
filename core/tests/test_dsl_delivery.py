"""Cross-layer delivery contracts: tool schemas, diagnostics and import evidence."""
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from ruojing.engines.base import BuildResult
from ruojing.engines.capabilities import BUILD_CAPABILITIES, DSL_TARGETS
from ruojing.engines.dsl import DslEngine
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services
from ruojing.tools.builtin import ExportArgs, engine_export
from test_api import client

ROOT = Path(__file__).resolve().parents[2]
WARNING = {"code": "RJD4004", "severity": "warning", "message": "贴图按纯色显示", "file": "main.rj", "line": 2, "col": 1,
           "hint": "请检查材质"}


@pytest.mark.parametrize("target", DSL_TARGETS)
def test_every_dsl_export_is_available_to_agent_and_http_and_keeps_warnings(tmp_path, monkeypatch, target):
    assert ExportArgs(target=target).target == target

    async def export(self, game_dir, target=None):
        details = {"verification": "generated_unverified"}
        if target == "web":
            out = game_dir / "export/web"
            out.mkdir(parents=True, exist_ok=True)
            (out / "index.html").write_text("<title>Fixture</title>", encoding="utf-8")
            details["web_files"] = ["index.html"]
        return BuildResult(True, "export", "source exported", target=target, diagnostics=[WARNING],
                           details=details)

    monkeypatch.setattr(DslEngine, "export", export)
    with client(tmp_path, monkeypatch) as http:
        engines = {e["id"]: e for e in http.get("/api/engines").json()}
        assert engines["dsl"]["export_targets"] == BUILD_CAPABILITIES["exports"]["dsl"]
        project = http.post("/api/projects", json={"name": "Delivery", "engine": "dsl", "dimension": "2d"}).json()
        response = http.post(f"/api/projects/{project['id']}/build", json={"action": "export", "target": target})
        assert response.status_code == 200, response.text
        assert response.json()["diagnostics"] == [WARNING]
        assert response.json()["details"]["verification"] == "generated_unverified"
        ctx = ToolContext(services=http.app.state.services, project_id=project["id"], role="dsl_engineer", state={})
        from ruojing.runtime.permissions import evaluate
        ctx.approval_target = evaluate(ctx, "engine_export", {"target": target}).target
        output = asyncio.run(engine_export(ctx, ExportArgs(target=target)))
        result = json.loads(output.text)
        assert result["diagnostics"] == [WARNING]
        assert "RJD4004" in result["summary"] and "已生成，未验证" in result["summary"]
        assert ctx.state["engine_checks"]["export"]["diagnostics"] == [WARNING]


def test_compiler_warning_survives_validation_and_browser_smoke(tmp_path, monkeypatch):
    async def run():
        svc = Services.create(tmp_path)
        try:
            project = svc.storage.create_project("Delivery", "dsl", "2d")
            svc.ensure_scaffold(project["id"])
            engine = svc.engine_for(project)

            async def rjc(game_dir, args):
                outputs = []
                if args[0] == "build":
                    out = Path(args[-1])
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "index.html").write_text("<title>Fixture</title>", encoding="utf-8")
                    outputs.append("index.html")
                return 0, {"ok": True, "dimension": "2d", "outputs": outputs, "diagnostics": [WARNING]}, ""

            async def static(*args, **kwargs):
                return BuildResult(True, "validate", "static passed")

            async def smoke(*args, **kwargs):
                return BuildResult(True, "run", "runtime passed", details={"verification": "runtime_observed"})

            monkeypatch.setattr(engine, "_rjc", rjc)
            monkeypatch.setattr(engine._web, "validate", static)
            monkeypatch.setattr(svc, "_browser_smoke", smoke)
            checked = await engine.validate(svc.storage.game_dir(project["id"]))
            assert checked.diagnostics == [WARNING]
            result = await svc._build(project["id"], "run")
            assert result["ok"] and result["diagnostics"] == [WARNING]
            assert result["details"]["verification"] == "runtime_observed"
        finally:
            await asyncio.to_thread(svc.preview.close)
    asyncio.run(run())


@pytest.mark.parametrize("failure", [None, "stale", "hash", "missing", "exit", "reference", "malformed", "material_missing", "material_reference"])
def test_unreal_import_requires_fresh_matching_evidence(tmp_path, monkeypatch, failure):
    engine = DslEngine({})
    manifest = {"schema": 1, "target": "unreal", "assets": [{"source": "Content/Imported/hit.wav", "object_path": "/Game/Imported/hit.hit"}]}
    manifest["materials"] = [{"name": "Ground", "object_path": "/Game/RuoJing/Materials/M_Ground.M_Ground"}]
    (tmp_path / "Tools").mkdir()
    raw = json.dumps(manifest).encode()
    (tmp_path / "Tools/asset-manifest.json").write_bytes(raw)
    (tmp_path / "Delivery.uproject").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(engine._unreal, "executable", lambda: "UnrealEditor-Cmd.exe")

    async def process(args, **kwargs):
        assert "-run=pythonscript" in args
        if failure != "missing":
            report = {"schema": 1, "ok": True, "errors": [],
                      "request_id": "old" if failure == "stale" else kwargs["env"]["RJC_ASSET_IMPORT_REQUEST"],
                      "manifest_sha256": "old" if failure == "hash" else hashlib.sha256(raw).hexdigest(),
                      "assets": [{**manifest["assets"][0], "status": "imported"}],
                      "materials": [{**manifest["materials"][0], "status": "created"}]}
            if failure == "reference":
                report["assets"][0]["object_path"] = "/Game/Other.Other"
            if failure == "malformed":
                report["assets"] = [None]
            if failure == "material_missing":
                report["materials"] = []
            if failure == "material_reference":
                report["materials"][0]["object_path"] = "/Game/Other.Other"
            report_path = tmp_path / "Saved/RuoJing/asset-import.json"
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report), encoding="utf-8")
        return (1 if failure == "exit" else 0), "import output"

    monkeypatch.setattr("ruojing.engines.dsl.run_process", process)
    result = asyncio.run(engine._import_unreal_assets(tmp_path))
    assert result.ok == (failure is None)
    assert result.details["asset_import"]["complete"] == (failure is None)
    if failure:
        assert result.error_code == "DSL_UE_ASSET_IMPORT_FAILED"


@pytest.fixture(scope="module")
def import_script():
    node = shutil.which("node")
    if not node:
        pytest.skip("requires Node for the shipped import script")
    script = (ROOT / "dsl/src/unreal-import.ts").as_uri()
    result = subprocess.run([node, "--input-type=module", "-e",
                             f"import {{UNREAL_IMPORT_SCRIPT}} from {json.dumps(script)}; process.stdout.write(UNREAL_IMPORT_SCRIPT)"],
                            capture_output=True, encoding="utf-8", check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    compile(result.stdout, "import_assets.py", "exec")
    return result.stdout


@pytest.mark.parametrize("failure", [None, "tampered", "foreign", "no_output", "dependency_changed", "save_failed"])
def test_shipped_importer_validates_sources_imports_and_reuses_its_own_assets(tmp_path, monkeypatch, import_script, failure):
    source = tmp_path / "Content/Imported/hit.wav"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"sound")
    manifest = {"schema": 1, "target": "unreal",
                "files": [{"path": "Content/Imported/hit.wav", "size": 5, "sha256": hashlib.sha256(b"sound").hexdigest()}],
                "assets": [{"source": "Content/Imported/hit.wav", "kind": "audio", "name": "hit", "object_path": "/Game/Imported/hit.hit", "clips": []}]}
    dependency = source.with_name("shared.bin")
    dependency.write_bytes(b"first")
    manifest["files"].append({"path": "Content/Imported/shared.bin", "size": 5, "sha256": hashlib.sha256(b"first").hexdigest()})
    manifest["assets"][0]["dependencies"] = ["Content/Imported/shared.bin"]
    (tmp_path / "Tools").mkdir()
    manifest_path = tmp_path / "Tools/asset-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    if failure == "tampered":
        source.write_bytes(b"changed")

    class Sound:
        pass

    class Task:
        def __init__(self):
            self.props = {}
        def set_editor_property(self, name, value):
            self.props[name] = value
        def get_editor_property(self, name):
            return self.props[name]

    objects = {"/Game/Imported/hit.hit": Sound()} if failure == "foreign" else {}
    calls = []

    def do_import(tasks):
        calls.extend(tasks)
        assert tasks[0].props["replace_existing"] is False
        tasks[0].props["imported_object_paths"] = [] if failure == "no_output" else ["/Game/Imported/hit.hit"]
        if failure != "no_output":
            objects["/Game/Imported/hit.hit"] = Sound()

    library = types.SimpleNamespace(load_asset=objects.get, does_asset_exist=lambda p: p in objects,
                                    save_loaded_asset=lambda _: failure != "save_failed")
    fake = types.SimpleNamespace(Paths=types.SimpleNamespace(project_dir=lambda: str(tmp_path)),
                                 AssetImportTask=Task, EditorAssetLibrary=library,
                                 AssetToolsHelpers=types.SimpleNamespace(get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=do_import)),
                                 StaticMesh=type("StaticMesh", (), {}), SkeletalMesh=type("SkeletalMesh", (), {}),
                                 Texture=type("Texture", (), {}), AnimSequence=type("AnimSequence", (), {}), SoundWave=Sound, log=lambda _: None)
    monkeypatch.setitem(sys.modules, "unreal", fake)
    namespace = {"__name__": "test_importer"}
    exec(import_script, namespace)
    if failure == "dependency_changed":
        namespace["run"]()
        dependency.write_bytes(b"other")
        manifest["files"][1]["sha256"] = hashlib.sha256(b"other").hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(RuntimeError, match="Destination already exists"):
            namespace["run"]()
        assert len(calls) == 1
        report = json.loads((tmp_path / "Saved/RuoJing/asset-import.json").read_text("utf-8"))
        assert not report["ok"] and report["assets"][0]["status"] == "failed"
    elif failure:
        with pytest.raises(RuntimeError):
            namespace["run"]()
        report = json.loads((tmp_path / "Saved/RuoJing/asset-import.json").read_text("utf-8"))
        assert not report["ok"] and report["errors"]
        if failure in {"tampered", "foreign"}:
            assert not calls
    else:
        first = namespace["run"]()
        second = namespace["run"]()
        assert first["ok"] and second["ok"] and len(calls) == 1
        assert first["assets"][0]["status"] == "imported"
        assert second["assets"][0]["status"] == "unchanged"


@pytest.mark.parametrize("failure", [None, "compile", "connection", "texture", "save", "foreign", "changed", "roundtrip"])
def test_shipped_material_builder_checks_compilation_bindings_and_preserves_existing_assets(tmp_path, monkeypatch, import_script, failure):
    source = tmp_path / "Content/Imported/checker.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    path = "/Game/RuoJing/Materials/M_Checker.M_Checker"
    texture_path = "/Game/Imported/checker.checker"
    spec = dict(name="Checker", object_path=path, color="#fff", emissive_color="#4080ff", metallic=0.25,
                roughness=0.65, emission=1, opacity=0.75, texture=texture_path, dependencies=["Content/Imported/checker.png"])
    manifest = dict(schema=1, target="unreal", assets=[], materials=[spec],
                    files=[dict(path="Content/Imported/checker.png", size=5, sha256=hashlib.sha256(b"image").hexdigest())])
    (tmp_path / "Tools").mkdir()
    manifest_path = tmp_path / "Tools/asset-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    class Material:
        def __init__(self):
            self.nodes = []
        def set_editor_property(self, *args):
            pass
    class Texture:
        def get_path_name(self):
            return texture_path
    class Node:
        def __init__(self):
            self.props = {}
        def set_editor_property(self, key, value):
            self.props[key] = value
    objects = {texture_path: Texture()}
    if failure == "foreign":
        objects[path] = Material()
    created, outputs = [], []
    def create_asset(name, package, cls, factory):
        material = Material()
        objects[package + "/" + name + "." + name] = material
        created.append(material)
        return material
    def create_expression(material, cls):
        node = Node()
        material.nodes.append(node)
        return node
    def connect_property(node, pin, prop):
        outputs.append(prop)
        return failure != "connection"
    def parameter(material, name):
        return next(n.props for n in material.nodes if n.props.get("parameter_name") == name)
    editing = types.SimpleNamespace(create_material_expression=create_expression, connect_material_property=connect_property,
        connect_material_expressions=lambda *args: True,
        recompile_material=lambda material: ["Shader compilation failed"] if failure == "compile" else [],
        get_material_default_scalar_parameter_value=lambda material, name: parameter(material, name)["default_value"],
        get_material_default_texture_parameter_value=lambda material, name: None if failure == "texture" else parameter(material, name)["texture"])
    fake = types.SimpleNamespace(Paths=types.SimpleNamespace(project_dir=lambda: str(tmp_path)),
        EditorAssetLibrary=types.SimpleNamespace(load_asset=objects.get, does_asset_exist=lambda p: p in objects,
                                                 save_loaded_asset=lambda _: failure != "save"),
        AssetToolsHelpers=types.SimpleNamespace(get_asset_tools=lambda: types.SimpleNamespace(create_asset=create_asset)),
        Material=Material, MaterialFactoryNew=object, Texture=Texture, Texture2D=Texture,
        StaticMesh=object, SkeletalMesh=object, SoundWave=object, MaterialEditingLibrary=editing,
        LinearColor=lambda *channels: channels, BlendMode=types.SimpleNamespace(BLEND_TRANSLUCENT="translucent"),
        MaterialProperty=types.SimpleNamespace(MP_BASE_COLOR="base", MP_METALLIC="metallic", MP_ROUGHNESS="roughness", MP_EMISSIVE_COLOR="emission", MP_OPACITY="opacity"), log=lambda _: None)
    for cls in ["VectorParameter", "TextureSampleParameter2D", "ScalarParameter", "Multiply"]:
        setattr(fake, "MaterialExpression" + cls, object)
    monkeypatch.setitem(sys.modules, "unreal", fake)
    namespace = {"__name__": "test_material_builder"}
    exec(import_script, namespace)
    if failure == "roundtrip":
        assert namespace["run"]()["materials"][0]["status"] == "created"
        spec["object_path"] = "/Game/RuoJing/Materials/M_Checker_v2.M_Checker_v2"
        spec["roughness"] = 0.5
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        assert namespace["run"]()["materials"][0]["status"] == "created"
        spec["object_path"], spec["roughness"] = path, 0.65
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        result = namespace["run"]()
        assert result["materials"][0]["status"] == "unchanged"
        assert len(created) == 2 and len(result["material_history"]) == 2
        return
    if failure == "changed":
        assert namespace["run"]()["ok"]
        spec["roughness"] = 0.5
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    if failure:
        with pytest.raises(RuntimeError):
            namespace["run"]()
        report = json.loads((tmp_path / "Saved/RuoJing/asset-import.json").read_text("utf-8"))
        assert report["errors"] and report["materials"][0]["status"] == "failed"
        assert len(created) == (0 if failure == "foreign" else 1)
    else:
        assert namespace["run"]()["materials"][0]["status"] == "created"
        assert namespace["run"]()["materials"][0]["status"] == "unchanged"
        assert len(created) == 1
        assert set(outputs) == {"base", "metallic", "roughness", "emission", "opacity"}


@pytest.mark.parametrize("name,failure", [("idle", None), ("hero_idle", None), ("heroidle", None), ("heroidle", "skeleton"), ("heroidle", "ambiguous")])
def test_shipped_importer_maps_named_skeletal_clips_and_checks_skeletons(tmp_path, monkeypatch, import_script, name, failure):
    source = tmp_path / "Content/Imported/hero.glb"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"model")
    manifest = dict(schema=1, target="unreal", materials=[],
        files=[dict(path="Content/Imported/hero.glb", size=5, sha256=hashlib.sha256(b"model").hexdigest())],
        assets=[dict(source="Content/Imported/hero.glb", kind="model", name="hero", object_path="/Game/Imported/hero.hero", clips=["idle"])])
    (tmp_path / "Tools").mkdir()
    (tmp_path / "Tools/asset-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    skeleton = object()
    class Mesh:
        def get_editor_property(self, key):
            return skeleton
    class Sequence:
        def __init__(self, label):
            self.name = label
        def get_name(self):
            return self.name
        def get_editor_property(self, key):
            return object() if failure == "skeleton" else skeleton
    class Task:
        def set_editor_property(self, *args):
            pass
        def get_editor_property(self, key):
            return list(objects)
    objects = {}
    def do_import(tasks):
        objects["/Game/Imported/hero.hero"] = Mesh()
        objects["/Game/Imported/model/" + name + "." + name] = Sequence(name)
        if failure == "ambiguous":
            objects["/Game/Imported/another/idle.idle"] = Sequence("idle")
    def lookup(path):
        return objects.get(path) or objects.get(path + "." + path.rsplit("/", 1)[-1])
    def duplicate(source, destination):
        obj = objects[source]
        objects[destination + "." + destination.rsplit("/", 1)[-1]] = obj
        return obj
    fake = types.SimpleNamespace(Paths=types.SimpleNamespace(project_dir=lambda: str(tmp_path)), AssetImportTask=Task,
        EditorAssetLibrary=types.SimpleNamespace(load_asset=lookup, does_asset_exist=lambda p: lookup(p) is not None,
                                                 duplicate_asset=duplicate, save_loaded_asset=lambda _: True),
        AssetToolsHelpers=types.SimpleNamespace(get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=do_import)),
        StaticMesh=type("Static", (), {}), SkeletalMesh=Mesh, AnimSequence=Sequence, Texture=object, SoundWave=object, log=lambda _: None)
    monkeypatch.setitem(sys.modules, "unreal", fake)
    namespace = {"__name__": "test_clip_mapping"}
    exec(import_script, namespace)
    if failure:
        with pytest.raises(RuntimeError):
            namespace["run"]()
    else:
        first = namespace["run"]()
        assert first["ok"] and first["assets"][0]["clips"] == ["/Game/Imported/hero_idle"]
        assert namespace["run"]()["assets"][0]["status"] == "unchanged"
