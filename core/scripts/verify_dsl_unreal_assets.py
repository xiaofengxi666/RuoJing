"""Verify textured materials and named skeletal animation in the installed UE.

Run from core/: python -B scripts/verify_dsl_unreal_assets.py --output <new directory>
--editor <UnrealEditor-Cmd.exe>. Uses an isolated synthetic glTF, no model services.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import uuid
import zipfile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process
from ruojing.engines.dsl import DslEngine
from verify_dsl_delivery import fixtures


def animated_fixture(game):
    fixtures(game)
    image = Image.new("RGB", (16, 16))
    for y in range(16):
        for x in range(16):
            image.putpixel((x, y), [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)][(y // 8) * 2 + x // 8])
    image.save(game / "assets/checker.png")
    binary = bytearray()
    views, accessors = [], []

    def accessor(values, kind, width, component=5126, bounds=None):
        while len(binary) % 4:
            binary.append(0)
        data = struct.pack("<" + ("f" if component == 5126 else "H") * len(values), *values)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
        binary.extend(data)
        accessors.append({"bufferView": len(views) - 1, "componentType": component, "type": kind, "count": len(values) // width, **(bounds or {})})
        return len(accessors) - 1

    position = accessor([-0.5, 0, 0, 0.5, 0, 0, 0, 1, 0], "VEC3", 3, bounds={"min": [-0.5, 0, 0], "max": [0.5, 1, 0]})
    uv = accessor([0, 0, 1, 0, 0.5, 1], "VEC2", 2)
    joints = accessor([1, 0, 0, 0] * 3, "VEC4", 4, 5123)
    weights = accessor([1, 0, 0, 0] * 3, "VEC4", 4)
    indices = accessor([0, 1, 2], "SCALAR", 1, 5123)
    matrices = accessor([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] * 2, "MAT4", 16)
    times = accessor([0, 0.5, 1], "SCALAR", 1, bounds={"min": [0], "max": [1]})
    walk = accessor([0, 0, 0, 0.3, 0, 0, 0, 0, 0], "VEC3", 3)
    idle = accessor([0, 0, 0, 0, 0.02, 0, 0, 0, 0], "VEC3", 3)
    model = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 2]}],
             "nodes": [{"name": "root", "children": [1]}, {"name": "hips"}, {"name": "Hero", "mesh": 0, "skin": 0}],
             "skins": [{"joints": [0, 1], "skeleton": 0, "inverseBindMatrices": matrices}],
             "meshes": [{"name": "Hero", "primitives": [{"attributes": {"POSITION": position, "TEXCOORD_0": uv, "JOINTS_0": joints, "WEIGHTS_0": weights}, "indices": indices, "material": 0}]}],
             "animations": [{"name": name, "samplers": [{"input": times, "output": output, "interpolation": "LINEAR"}],
                             "channels": [{"sampler": 0, "target": {"node": 1, "path": "translation"}}]} for name, output in [("idle", idle), ("walk", walk)]],
             "buffers": [{"uri": "triangle.bin", "byteLength": len(binary)}], "bufferViews": views, "accessors": accessors,
             "images": [{"uri": "../checker.png"}], "textures": [{"source": 0}],
             "materials": [{"name": "HeroMaterial", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}]}
    (game / "assets/models/triangle.bin").write_bytes(binary)
    (game / "assets/models/hero-v2.gltf").write_text(json.dumps(model), encoding="utf-8")
    native = game / "native/unreal"
    native.mkdir(parents=True)
    native.joinpath("verifyAssets.cpp").write_text(Path(__file__).with_name("fixtures").joinpath("dsl_unreal_assets.cpp").read_text("utf-8"), encoding="utf-8")
    (game / "main.rj").write_text('''game AssetProof 3d
material Checker { color #fff texture "assets/checker.png" metallic 0.25 roughness 0.65 emission 1 opacity 0.75 }
audio hit "assets/hit.wav"
extern fn verifyAssets(): bool
state proof: bool = false
entity Hero { mesh model { path "assets/models/hero-v2.gltf" } on start { playModel(self, "walk", true, 1) } }
entity Floor { mesh plane { width 4 height 4 material Checker } }
entity Probe { on update { if !proof { proof = verifyAssets() } } }
spawn Hero at (4,0,0)
spawn Floor at (0,0,0)
spawn Probe at (0,0,0)
camera fixed { at (0,5,0) look (0,0,0) fov 45 }
''', encoding="utf-8")


async def verify_dreamshader(editor, project, source, output):
    evidence = Path(tempfile.mkdtemp(prefix="dreamshader-", dir=output))
    request = uuid.uuid4().hex
    for command, flags in (("check", [f"-DiagnosticsOut={evidence / 'check.json'}"]),
                           ("compile", ["-Force", f"-AssetWritesManifest={evidence / 'writes.json'}", f"-AssetWritesRunId={request}"])):
        code, log = await run_process([editor, str(project), "-run=DreamShader", command, f"-Source={source}", *flags,
                                       "-unattended", "-nullrhi", "-nosplash", f"-abslog={evidence / (command + '.log')}"], timeout=240)
        if code != 0:
            raise ValueError(f"DreamShader {command} failed ({code}); see {evidence}: {log[-800:]}")
    checked = json.loads((evidence / "check.json").read_text("utf-8"))
    written = json.loads((evidence / "writes.json").read_text("utf-8"))
    package = project.parent / "Content/RuoJing/DreamShader" / (source.stem + ".uasset")
    assert checked["schema"] == "dreamshader-diagnostics" and len(checked["files"]) == 1
    assert Path(checked["files"][0]["path"]).resolve() == source and checked["files"][0]["diagnostics"] == [], checked
    assert written["schema"] == "dreamshader-saved-assets" and written["runId"] == request
    assert any(Path(item["path"]).resolve() == package and item["md5"].lower() == hashlib.md5(package.read_bytes()).hexdigest()
               for item in written["files"]), written
    return {"source": source.name, "materialized": package.name, "evidence": evidence.name}


async def verify(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    game = args.reuse_fixture.resolve() if isinstance(args.reuse_fixture, Path) else output / "game"
    if args.reuse_fixture and not (game / "native/unreal/verifyAssets.cpp").is_file():
        raise ValueError("--reuse-fixture requires an existing synthetic AssetProof fixture")
    if game.exists():
        if not args.reuse_fixture:
            raise ValueError("Use a new output directory, or --reuse-fixture to recheck the existing synthetic game")
        prior = output / "report.json"
        if prior.exists():
            backup = output / ("report-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
            backup.write_bytes(prior.read_bytes())
        (game / "native/unreal/verifyAssets.cpp").write_text(Path(__file__).with_name("fixtures").joinpath("dsl_unreal_assets.cpp").read_text("utf-8"), encoding="utf-8")
    else:
        game.mkdir()
        animated_fixture(game)
    engine = DslEngine({"engines.unreal_path": args.editor})
    report = {"passed": False}
    try:
        if args.dreamshader:
            code, _, log = await engine._rjc(game, ["build", str(game), "--target", "unreal", "--ue-materials", "dreamshader"])
            assert code == 0, log
        result = await engine.export(game, "unreal")
        report["export"] = result.public()
        (output / "export.log").write_text(result.log, encoding="utf-8")
        assert result.ok, result.log
        project = game / "export/unreal/AssetProof.uproject"
        asset_report = project.parent / "Saved/RuoJing/asset-import.json"
        first = json.loads(asset_report.read_text("utf-8"))
        model = next(a for a in first["assets"] if a["source"].endswith(".gltf"))
        assert len(model["clips"]) == 2
        assert len(first["materials"]) == 1
        assert first["materials"][0]["status"] in ({"created", "unchanged"} if args.reuse_fixture else {"created"})
        report["import"] = first
        repeated = await engine._import_unreal_assets(project.parent)
        assert repeated.ok, repeated.log
        again = json.loads(asset_report.read_text("utf-8"))
        assert all(a["status"] == "unchanged" for a in [*again["assets"], *again["materials"]])
        report["repeat"] = again
        with zipfile.ZipFile(game / "build/unreal.zip") as zipped:
            report["zip"] = zipped.namelist()
            material_files = [p for p in report["zip"] if p.startswith("Content/RuoJing/Materials/") and p.endswith(".uasset")]
            assert len(material_files) == 1
        expected_parent = first["materials"][0]["object_path"]
        if args.dreamshader:
            sources = result.details.get("dreamshader", {}).get("sources", [])
            assert len(sources) == 1 and sources[0] in report["zip"], "Enable DreamShader in the fixture project before re-exporting"
            report["dreamshader"] = await verify_dreamshader(engine._unreal.executable(), project, project.parent / sources[0], output)
            expected_parent = expected_parent.replace("/Materials/", "/DreamShader/")
        # Require this run to produce its own observations and GPU image.
        proof_dir = project.parent / "Saved/RuoJing"
        for name in ("runtime-assets.json", "texture-proof.png"):
            (proof_dir / name).unlink(missing_ok=True)
        log_path = output / "runtime.log"
        log_path.unlink(missing_ok=True)
        code, log = await run_process([engine._unreal.executable(), str(project), "/Engine/Maps/Entry", "-game", "-unattended", "-RenderOffscreen",
                                       "-nosound", "-nosplash", "-rj-smoke", "-rj-asset-proof", "-ResX=512", "-ResY=512", f"-abslog={log_path}"], timeout=240)
        (output / "runtime-stdout.log").write_text(log, encoding="utf-8")
        runtime = log_path.read_text("utf-8", errors="replace")
        errors = [line for line in runtime.splitlines() if re.search(r": (?:Error|Fatal):|Ensure condition failed|Assertion failed|\[rj\] 未找到|\[rj\] 缺少", line)]
        report["runtime"] = {"exit_code": code, "errors": errors, "booted": "[rj] boot ok:" in runtime, "ticked": "[rj] smoke ok:" in runtime}
        assert code == 0 and not errors and report["runtime"]["booted"] and report["runtime"]["ticked"], report["runtime"]
        proof = json.loads((proof_dir / "runtime-assets.json").read_text("utf-8"))
        report["proof"] = proof
        assert proof["material_parent"] == expected_parent, proof
        assert all(proof[k] for k in ["texture_bound", "parameters_match", "animation_time_advanced", "bone_pose_changed"]), proof
        image = Image.open(proof_dir / "texture-proof.png").convert("RGB")
        image.save(output / "texture-proof.png")
        counts = {"red": 0, "green": 0, "blue": 0, "yellow": 0}
        for r, g, b in image.get_flattened_data():
            counts["red"] += r > 80 and r > g * 1.5 and r > b * 1.5
            counts["green"] += g > 80 and g > r * 1.5 and g > b * 1.5
            counts["blue"] += b > 80 and b > r * 1.5 and b > g * 1.5
            counts["yellow"] += r > 80 and g > 80 and b < min(r, g) * 0.6
        report["render"] = {"size": list(image.size), "color_pixels": counts}
        assert all(n > image.width * image.height * 0.02 for n in counts.values()), report["render"]
        report["passed"] = True
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": report["passed"], "error": report.get("error"), "report": str(output / "report.json")}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--editor", required=True)
    parser.add_argument("--dreamshader", action="store_true", help="Require the installed DreamShader commandlet and prove its material is bound at runtime")
    parser.add_argument("--reuse-fixture", nargs="?", const=True, type=Path, metavar="GAME", help="Reuse the synthetic fixture at GAME (default: OUTPUT/game) and refresh its native probe")
    raise SystemExit(asyncio.run(verify(parser.parse_args())))
