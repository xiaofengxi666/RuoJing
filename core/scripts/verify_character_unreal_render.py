"""Capture a real UE turntable and a lights-off control from a workflow delivery ZIP."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process


def verify(editor, delivery, output):
    output.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(delivery) as archive:
        model = archive.read("character.glb")
        expected = json.loads(archive.read("character.json"))["sha256"]["model"]
    assert hashlib.sha256(model).hexdigest() == expected
    (output / "character.glb").write_bytes(model)
    project = output / "RenderCheck.uproject"
    project.write_text(json.dumps(dict(FileVersion=3, Plugins=[dict(Name=name, Enabled=True) for name in ("PythonScriptPlugin", "EditorScriptingUtilities")])), "utf-8")
    script = Path(__file__).with_name("fixtures") / "character_render_ue.py"
    command = [str(editor), str(project), "-run=pythonscript", f"-script={script.resolve()}", "-AllowCommandletRendering", "-RenderOffscreen",
               "-sm6", "-unattended", "-nosplash", "-nosound", "-NoSourceControl", f"-abslog={output / 'editor.log'}"]
    code, log = asyncio.run(run_process(command, timeout=600))
    (output / "stdout.log").write_text(log, encoding="utf-8")
    if code != 0:
        raise RuntimeError(f"Unreal Editor exited with {code}; see {output / 'editor.log'}")
    report = json.loads((output / "capture.json").read_text("utf-8"))
    assert report["source_sha256"] == expected
    pictures = []
    for name in ("control.png", "turn_0001.png", "turn_0002.png", "turn_0010.png"):
        with Image.open(output / name) as frame:
            assert frame.mode == "RGBA" and frame.size == (report["size"], report["size"])
            alpha = frame.getchannel("A")
            assert alpha.getextrema() == (0, 255) and alpha.getbbox(), name
            pictures.append(frame.copy())
    control, lit, middle, last = pictures
    assert control.getchannel("A").tobytes() == lit.getchannel("A").tobytes(), "control must use the same silhouette"
    difference = ImageChops.difference(control.convert("RGB"), lit.convert("RGB")).convert("L")
    report["light_changed_pixels"] = sum(difference.histogram()[8:])
    assert report["light_changed_pixels"] > lit.width * lit.height * .02, "directional light did not visibly affect the subject"
    for before, after in ((lit, middle), (middle, last)):
        assert ImageChops.difference(before, after).getchannel("A").getbbox(), "camera angles must depict distinct silhouettes"
    (output / "proof.json").write_text(json.dumps(report, indent=2), "utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path, required=True)
    parser.add_argument("--delivery", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New isolated evidence directory")
    args = parser.parse_args()
    verify(args.editor.resolve(), args.delivery.resolve(), args.output.resolve())
