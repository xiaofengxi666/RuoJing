"""Paired, offline Godot adapter benchmark. Run with --factory PATH --out NEW_DIRECTORY."""
import argparse
import asyncio
import hashlib
import json
import os
import secrets
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from ruojing.engines.base import error_lines
from ruojing.engines.godot import BENIGN, GodotEngine
from ruojing.modeling.gltf import read_glb, rig_report, write_glb
from ruojing.modeling.validation import audit_glb

TEMPLATE = "tpl_00000000a31e"
STARTER = CORE / "ruojing" / "game_starters" / TEMPLATE
ORACLE = Path(__file__).with_name("tide_beacon_oracle.gd")
CASES = {"mage": ["mage"], "recover": ["frozen-mage", "mage"], "knight": ["knight"],
         "exhaust": ["frozen-mage", "frozen-knight"]}
CHECKS = {"spawn", "gate_locked", "walk_pose", "walk_facing", "pickup_one", "pickup_two", "pickup_three",
          "beacon", "restart", "feedback"}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen(source):
    doc, binary = read_glb(source.read_bytes())
    buf = bytearray(binary)
    walk = next(anim for anim in doc["animations"] if anim["name"] == "Walking_A")
    for sampler in walk["samplers"]:
        acc = doc["accessors"][sampler["output"]]
        view = doc["bufferViews"][acc["bufferView"]]
        assert acc["componentType"] == 5126 and sampler.get("interpolation", "LINEAR") == "LINEAR"
        width = {"VEC3": 12, "VEC4": 16}[acc["type"]]
        offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride", width)
        first = buf[offset:offset + width]
        for i in range(1, acc["count"]):
            pos = offset + i * stride
            buf[pos:pos + width] = first
        for key in ("min", "max"):
            acc.pop(key, None)
    return write_glb(doc, bytes(buf))


def judge(exe, game, output, deadline):
    # Independent import cache and player profile on every replay, also after a refusal.
    copy = output / "game"
    shutil.copytree(game, copy, ignore=shutil.ignore_patterns(".godot", ".a3game", "*.import", "*.uid", "build"))
    env = dict(os.environ)
    for key in ("APPDATA", "LOCALAPPDATA", "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        env[key] = str(output / "profile")
    logs = []
    for flags in (["--import"], ["--fixed-fps", "60", "--script", str(ORACLE), "--quit-after", "2000"]):
        proc = subprocess.run([exe, "--headless", "--path", str(copy), *flags], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=max(.1, deadline - time.monotonic()))
        logs.append(proc.stdout + proc.stderr)
        (output / "engine.log").write_text("\n".join(logs), encoding="utf-8")
        if proc.returncode or any(not BENIGN.search(line) for line in error_lines(logs[-1])):
            break
    else:
        for line in logs[-1].splitlines():
            if line.startswith("TIDE_SCORE="):
                score = json.loads(line.split("=", 1)[1])
                if (set(score["checks"]) == CHECKS and score["avatar"] == "res://assets/scout.glb"
                        and score["sha256"] == sha(copy / "assets/scout.glb")):
                    return score
    return {"checks": dict.fromkeys(sorted(CHECKS), False), "sha256": None, "error": "see engine.log"}


def score_asset(path):
    audit = audit_glb(path)
    rig = rig_report(path.read_bytes())
    walk = next((clip for clip in rig["clips"] if clip["name"] == "Walking_A"), {})
    return dict(ok=not audit["errors"] and audit["checks"]["external_assets"]["status"] == "passed"
                and rig["skinned"] and walk.get("duration", 0) > 0 and walk.get("channels", 0) > 0,
                sha256=audit["asset_sha256"], bones=rig["bones"], walk=walk, checks=audit["checks"])


def run_trial(args):
    from fastapi.testclient import TestClient
    folder = args.out / f"{args.case}-{args.arm}"
    os.environ.update(RUOJING_HOME=str(folder / "home"), RUOJING_AUTH_TOKEN=secrets.token_urlsafe(32),
                      RUOJING_CREATOR_HOSTS="127.0.0.1,localhost,::1,testserver",
                      AAAGF_OUTPUT_ROOT=str(args.out / "fixtures"), A3GAME_GODOT_DATA_ROOT=str(folder / "registry"))
    from ruojing.app import app
    sys.path.insert(0, str(args.factory))
    from engine_adapters.godot import GodotClient
    exe = GodotEngine({}).executable()
    deadline = args.start + args.seconds
    elapsed = lambda: round(time.monotonic() - args.start, 3)
    report = dict(case=args.case, arm=args.arm, first_playable_s=None, attempts=[], complete=False)
    save(folder / "trial.json", report)
    with TestClient(app, headers={"Authorization": "Bearer " + os.environ["RUOJING_AUTH_TOKEN"]}) as client:
        response = client.post(f"/api/templates/{TEMPLATE}/remix", json={"name": "Tide Beacon"})
        response.raise_for_status()
        pid = response.json()["project"]["id"]
        game = client.app.state.services.storage.game_dir(pid)
        # The fixture generator changes only animation samples, so the two derivatives
        # inherit the reviewed front axes of their corresponding library meshes.
        plan_path = game / "ruojing-playtest.json"
        plan = json.loads(plan_path.read_bytes())
        axes = plan["model_slots"]["scout"].setdefault("forward_axes", {})
        catalog = json.loads((CORE / "ruojing/game_assets/catalog.json").read_bytes())
        for item in catalog:
            if item["id"] in ("kaykit-mage", "kaykit-knight"):
                name = "frozen-" + item["id"].removeprefix("kaykit-")
                derivative = args.out / "fixtures/tide/pair/assets/3d_object" / name / "scout.glb"
                axes[sha(derivative)] = item["forward_axis"]
        save(plan_path, plan)
        report["route_sha256"] = sha(plan_path)
        slot = f"/api/projects/{pid}/godot-slots"
        adapter = GodotClient(game, exe)
        white = judge(exe, game, folder / "whitebox", deadline)
        report["whitebox"] = white
        if all(white["checks"].values()):
            report["first_playable_s"] = elapsed()
        save(folder / "trial.json", report)
        for index, name in enumerate(CASES[args.case][:2], 1):
            if not report["first_playable_s"] or time.monotonic() >= deadline:
                break
            attempt = folder / f"attempt-{index}"
            attempt.mkdir()
            source = args.out / "fixtures/tide/pair/assets/3d_object" / name / "scout.glb"
            asset = score_asset(source)
            if args.arm == "factory":
                result = adapter.assets.import_asset(dict(game_id="tide", run_id="pair", task_id=name),
                    "avatar", destination="res://assets", options={"name": "scout.glb", "replace_existing": True})
            else:
                import base64
                upload = client.post(f"/api/projects/{pid}/uploads", json={
                    "name": name + ".glb", "data": base64.b64encode(source.read_bytes()).decode()})
                upload.raise_for_status()
                result = client.post(slot, json=dict(slot="scout", asset_id=upload.json()["id"],
                                     expected_revision=client.get(slot).json()["revision"])).json()
            save(attempt / "adapter.json", result)
            score = judge(exe, game, attempt / "final", deadline)
            lost = sorted(k for k, before in white["checks"].items() if before and not score["checks"][k])
            delivered = (result.get("ok") is True and asset["ok"] and not lost and score["sha256"] == asset["sha256"]
                         and score["sha256"] != white["sha256"] and time.monotonic() <= deadline)
            report["attempts"].append(dict(candidate=name, asset=asset, adapter_ok=result.get("ok") is True,
                                            scene=score, regressed=lost, elapsed_s=elapsed(), delivered=delivered))
            report["complete"] = delivered
            save(folder / "trial.json", report)
            if delivered:
                break
    report["elapsed_s"] = elapsed()
    save(folder / "trial.json", report)


def benchmark(args):
    from ruojing.sandbox import kill_tree
    exe = GodotEngine({}).executable()
    if not exe or not (args.factory / "engine_adapters/godot/godot_client.py").is_file():
        raise SystemExit("Set GODOT and pass --factory pointing to the GameFactory-3A checkout.")
    args.out.mkdir(parents=True, exist_ok=False)
    # A running editor can change the checkout between trials. Freeze the actual
    # worker, Godot scripts, library, and template once, outside the timed trials.
    snapshot = args.out / "source/core"
    shutil.copytree(CORE / "ruojing", snapshot / "ruojing", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if (CORE / "cloud-model-packages.json").is_file():
        shutil.copy2(CORE / "cloud-model-packages.json", snapshot)
    (snapshot / "scripts").mkdir()
    worker = Path(shutil.copy2(__file__, snapshot / "scripts"))
    oracle = Path(shutil.copy2(ORACLE, snapshot / "scripts"))
    inputs = {}
    for char in ("mage", "knight"):
        library = snapshot / "ruojing/game_assets" / (char.title() + ".glb")
        for name, data in ((char, library.read_bytes()), ("frozen-" + char, frozen(library))):
            task = args.out / "fixtures/tide/pair/assets/3d_object" / name
            task.mkdir(parents=True)
            (task / "scout.glb").write_bytes(data)
            save(task / "meta.json", {"model_path": "scout.glb"})
            inputs[name] = sha(task / "scout.glb")
    rows = []
    for i, case in enumerate(CASES):
        for arm in (("factory", "ruojing") if i % 2 == 0 else ("ruojing", "factory")):
            folder = args.out / f"{case}-{arm}"
            folder.mkdir()
            start = time.monotonic()
            cmd = [sys.executable, str(worker), "--factory", str(args.factory), "--out",
                   str(args.out), "--case", case, "--arm", arm, "--seconds", str(args.seconds), "--start", str(start)]
            with (folder / "worker.log").open("w", encoding="utf-8") as log:
                child = subprocess.Popen(cmd, stdout=log, stderr=log, start_new_session=os.name != "nt")
                try:
                    child.wait(timeout=args.seconds)
                except subprocess.TimeoutExpired:
                    asyncio.run(kill_tree(child))
                    child.wait()
            path = folder / "trial.json"
            row = json.loads(path.read_bytes()) if path.is_file() else dict(case=case, arm=arm, attempts=[], first_playable_s=None)
            if child.returncode or row.get("elapsed_s", float("inf")) > args.seconds:
                row.update(complete=False, error="timeout or worker failure; see worker.log")
            rows.append(row)
            print(case, arm, row["first_playable_s"], row.get("complete"), flush=True)
    summary = {}
    for arm in ("factory", "ruojing"):
        group = [r for r in rows if r["arm"] == arm]
        times = [r["first_playable_s"] for r in group if r["first_playable_s"] is not None]
        attempts = [a for row in group for a in row["attempts"]]
        summary[arm] = dict(trials=len(group), first_playable=len(times),
            median_first_playable_s=round(statistics.median(times), 3) if times else None,
            asset_passed=sum(a["asset"]["ok"] for a in attempts), attempts=len(attempts),
            regressed_after_attempt=sum(len(a["regressed"]) for a in attempts),
            regressed_at_end=sum(len(r["attempts"][-1]["regressed"]) for r in group if r["attempts"]),
            complete=sum(bool(r.get("complete")) for r in group))
    adapter_tree = hashlib.sha256()
    for child in sorted((args.factory / "engine_adapters/godot").rglob("*")):
        if child.suffix in {".gd", ".py"}:
            adapter_tree.update(child.relative_to(args.factory).as_posix().encode() + bytes.fromhex(sha(child)))
    save(args.out / "report.json", dict(godot=subprocess.check_output([exe, "--version"], text=True).strip(),
        python=sys.version.split()[0], platform=sys.platform, seconds=args.seconds, max_attempts=2, model_tokens=0,
        template_revision=json.loads((snapshot / "ruojing/game_starters" / TEMPLATE / "template.json").read_bytes())["source"]["revision"],
        factory_adapter_sha256=adapter_tree.hexdigest(), runner_sha256=sha(worker), oracle_sha256=sha(oracle), fixtures=inputs,
        cases=CASES, summary=summary, trials=rows))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factory", required=True, type=Path)
    parser.add_argument("--out", type=Path, required=True, help="fresh evidence directory")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--arm", choices=("factory", "ruojing"), help=argparse.SUPPRESS)
    parser.add_argument("--case", choices=CASES, help=argparse.SUPPRESS)
    parser.add_argument("--start", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.out, args.factory = args.out.resolve(), args.factory.resolve()
    if args.arm:
        run_trial(args)
    else:
        benchmark(args)
