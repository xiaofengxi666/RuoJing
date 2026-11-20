"""Exercise DSL delivery with real files, optionally building/importing with Unreal.

Run from core/: python -B scripts/verify_dsl_delivery.py --output <new directory>
--unreal-path <UnrealEditor-Cmd.exe> or --without-unreal. No model requests.
"""
import argparse
import asyncio
import json
import math
from pathlib import Path
import struct
import sys
import wave
import zipfile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.dsl import DslEngine


def fixtures(game):
    assets = game / "assets"
    (assets / "models").mkdir(parents=True)
    Image.new("RGB", (8, 8), (80, 160, 220)).save(assets / "checker.png")
    geometry = struct.pack("<9f3H", -0.5, 0, 0, 0.5, 0, 0, 0, 1, 0, 0, 1, 2)
    (assets / "models/triangle.bin").write_bytes(geometry)
    model = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
             "nodes": [{"mesh": 0, "name": "Hero"}], "meshes": [{"name": "Hero", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
             "buffers": [{"uri": "triangle.bin", "byteLength": len(geometry)}],
             "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 6}],
             "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [-0.5, 0, 0], "max": [0.5, 1, 0]},
                           {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"}],
             "images": [{"uri": "../checker.png"}], "textures": [{"source": 0}],
             "materials": [{"name": "HeroMaterial", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}]}
    (assets / "models/hero-v2.gltf").write_text(json.dumps(model), encoding="utf-8")
    with wave.open(str(assets / "hit.wav"), "wb") as audio:
        audio.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        audio.writeframes(b"".join(struct.pack("<h", int(2000 * math.sin(2 * math.pi * 440 * i / 22050))) for i in range(2205)))
    (game / "main.rj").write_text('''game Delivery 3d
material Ground { color #6090b0 texture "assets/checker.png" }
audio hit "assets/hit.wav"
entity Hero { mesh model { path "assets/models/hero-v2.gltf" } on start { play("hit") } }
entity Floor { mesh plane { width 8 height 8 material Ground } }
spawn Hero at (0,0,0)
spawn Floor at (0,-0.1,0)
''', encoding="utf-8")


async def verify(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    game = output / "game"
    if game.exists():
        raise ValueError("Use a new output directory to preserve earlier evidence")
    game.mkdir()
    fixtures(game)
    engine = DslEngine({"engines.unreal_path": args.unreal_path or ""})
    if args.without_unreal:
        engine._unreal.executable = lambda: None
    result = await engine.export(game, "unreal")
    report = {"passed": False, "result": result.public(), "zip": []}
    (output / "export.log").write_text(result.log, encoding="utf-8")
    try:
        if result.ok:
            archive = game / "build/unreal.zip"
            with zipfile.ZipFile(archive) as zipped:
                report["zip"] = zipped.namelist()
                manifest = json.loads(zipped.read("Tools/asset-manifest.json"))
                assert len(manifest["assets"]) == 3 and len(manifest["files"]) == 4
                assert len(manifest["materials"]) == 1
                assert all(item["path"] in report["zip"] for item in manifest["files"])
                assert "Tools/import_assets.py" in report["zip"]
                assert any(d["code"] == "RJD4004" for d in result.diagnostics)
                assert not any(p.startswith(("Binaries/", "Intermediate/")) for p in report["zip"])
                imported = result.details["asset_import"]
                if args.without_unreal:
                    assert not imported["performed"] and not imported["complete"]
                    assert result.details["verification"] == "generated_unverified"
                else:
                    assert imported["performed"] and imported["complete"]
                    assert any(p.endswith(".uasset") for p in report["zip"])
                    assert "Saved/RuoJing/asset-import.json" in report["zip"]
                    assert any(p.startswith("Content/RuoJing/Materials/") and p.endswith(".uasset") for p in report["zip"])
            if not args.without_unreal:
                repeated = await engine._import_unreal_assets(game / "export/unreal")
                report["repeat_import"] = repeated.public()
                assert repeated.ok, repeated.log
                evidence = json.loads((game / "export/unreal/Saved/RuoJing/asset-import.json").read_text("utf-8"))
                assert evidence["assets"] and all(a["status"] == "unchanged" for a in evidence["assets"])
                assert evidence["materials"] and all(m["status"] == "unchanged" for m in evidence["materials"])
                report["repeat_import"]["assets"] = evidence["assets"]
                report["repeat_import"]["materials"] = evidence["materials"]
            report["passed"] = True
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": report["passed"], "verification": result.details, "report": str(output / "report.json")}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--unreal-path")
    group.add_argument("--without-unreal", action="store_true")
    raise SystemExit(asyncio.run(verify(parser.parse_args())))
