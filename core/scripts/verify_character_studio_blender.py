"""Opt-in real Blender file round trip in a new isolated project; no GUI or paid providers."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", required=True, type=Path)
    args = parser.parse_args()
    blender = args.blender.resolve(strict=True)
    root = Path(__file__).resolve().parents[2]
    output = root / ".validation" / f"character-studio-blender-{time.time_ns()}"
    output.mkdir(parents=True)
    token = "isolated-character-studio-smoke-0123456789"
    os.environ.update(RUOJING_HOME=str(output / "data"), RUOJING_AUTH_TOKEN=token,
                      RUOJING_CREATOR_HOSTS="127.0.0.1,localhost,::1,testserver")
    os.environ.pop("RUOJING_ORDERS_DIR", None)
    sys.path.insert(0, str(root / "core"))
    from fastapi.testclient import TestClient
    from ruojing.app import app
    from ruojing.character_stages import STAGES

    def run_blender(name, script):
        source = output / f"{name}.py"
        source.write_text(script, encoding="utf-8")
        result = subprocess.run([str(blender), "--background", "--factory-startup", "--disable-autoexec",
                                 "--python-exit-code", "1", "--python", str(source)],
                                capture_output=True, timeout=90,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        (output / f"{name}.log").write_bytes(result.stdout + result.stderr)
        assert result.returncode == 0, f"Blender failed; inspect {output / (name + '.log')}"

    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        def call(method, route, body=None):
            response = client.request(method, route, json=body)
            assert response.is_success, f"{route}: {response.text}"
            return response.json()

        pid = call("POST", "/api/projects", dict(name="Isolated real Blender round trip", engine="web", dimension="3d"))["id"]
        canvas = call("PUT", f"/api/projects/{pid}/canvas", dict(doc=dict(nodes=[dict(
            id="studio", type="model3d", name="Synthetic cube workflow", x=0, y=0, data={})], edges=[])))
        storage = app.state.services.storage
        game = storage.game_dir(pid)
        source_blend, source_glb = game / "source.blend", game / "source.glb"
        run_blender("create", f"""import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
bpy.context.object.name = 'IsolatedStudioCube'
bpy.ops.wm.save_as_mainfile(filepath={str(source_blend)!r}, compress=False)
bpy.ops.export_scene.gltf(filepath={str(source_glb)!r}, export_format='GLB')
""")
        original = hashlib.sha256(source_blend.read_bytes()).hexdigest()
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")

        def asset(kind, content):
            path = storage.new_asset_path(pid, kind, ".png" if kind == "image" else ".glb", "isolated_studio_smoke")
            path.write_bytes(content)
            return storage.add_asset(pid, kind, path, name="Synthetic isolated smoke fixture", source="isolated_smoke")["id"]

        endpoint = f"/api/projects/{pid}/canvas/studio/character-workflow"
        call("POST", endpoint, dict(request_id="create", expected_canvas_revision=canvas["revision"],
             reference_asset_id=asset("image", png), brief="Synthetic cube; file handling only", candidate_count=1))

        def change(action, stage, **fields):
            state = call("GET", endpoint)["workflow"]
            return call("POST", endpoint + "/" + action, dict(request_id=f"smoke-{time.time_ns()}",
                expected_revision=state["revision"], version_id=state["active_version_id"], stage=stage, **fields))["workflow"]

        for index in range(3):
            spec = STAGES[index]
            outputs = [dict(slot=s["id"], asset_id=asset(s["kind"], png if s["kind"] == "image" else source_glb.read_bytes())) for s in spec["slots"]]
            state = change("external", spec["id"], result=dict(outputs=outputs, summary="Synthetic cube fixture; no character quality assessment",
                           working_file="source.blend" if index == 2 else ""))
            if index < 2:
                change("approve", spec["id"], attempt_id=state["versions"][0]["stages"][index]["attempts"][-1]["id"],
                       checks=spec["checks"], selections={o["slot"]: o["asset_id"] for o in outputs} if index == 1 else {})

        state = change("edit-copy", "materials")
        edit = state["versions"][0]["stages"][2]["edits"][-1]
        edited_glb = game / "edited.glb"
        run_blender("edit", f"""import bpy
bpy.ops.wm.open_mainfile(filepath={edit['absolute_path']!r})
bpy.data.objects['IsolatedStudioCube'].scale.z = 1.4
bpy.ops.wm.save_as_mainfile(filepath={edit['absolute_path']!r}, compress=False)
bpy.ops.export_scene.gltf(filepath={str(edited_glb)!r}, export_format='GLB')
""")
        state = change("external", "materials", edit_id=edit["id"], result=dict(
            outputs=[dict(slot="model", asset_id=asset("model", edited_glb.read_bytes()))],
            summary="Real headless Blender modified the isolated cube scale", working_file=edit["working_file"]))
        phase = state["versions"][0]["stages"][2]
        assert phase["attempts"][-1]["source"] == "blender" and phase["approval"] is None
        state = change("approve", "materials", attempt_id=phase["attempts"][-1]["id"], checks=STAGES[2]["checks"], notes="Synthetic file round trip confirmed")
        original_version = state["active_version_id"]
        frozen_id = state["versions"][0]["stages"][2]["approval"]["working_asset_id"]
        frozen = storage.asset_path(pid, storage.get_asset(pid, frozen_id))
        change("fork", "materials")
        state = change("edit-copy", "materials")
        branch_copy = Path(state["versions"][-1]["stages"][2]["edits"][-1]["absolute_path"])
        assert branch_copy.read_bytes() == frozen.read_bytes()
        state = call("POST", endpoint + "/restore", dict(request_id="restore", expected_revision=state["revision"],
                     version_id=original_version, stage="materials"))["workflow"]
        assert len(state["versions"]) == 2 and state["active_version_id"] == original_version
        assert hashlib.sha256(source_blend.read_bytes()).hexdigest() == original
        assert call("GET", f"/api/projects/{pid}/canvas")["doc"]["nodes"][0]["data"]["asset_id"] is None
        details = output / "blender.json"
        run_blender("reopen", f"""import bpy, json
bpy.ops.wm.open_mainfile(filepath={str(frozen)!r})
obj = bpy.data.objects['IsolatedStudioCube']
assert abs(obj.scale.z - 1.4) < 0.0001
with open({str(details)!r}, 'w', encoding='utf-8') as target:
    json.dump(dict(version=bpy.app.version_string, object=obj.name, scale=list(obj.scale)), target)
""")
        report = dict(passed=True, real_blender=json.loads(details.read_text()), synthetic_model=True,
                      real_paid_provider_calls=0, original_preserved=True, frozen_reopened=True,
                      branch_copy_preserved=True, restored_versions=2, canvas_unchanged=True, output=str(output))
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
