"""Reproducible UE model corpus checks; importing a model is not visual parity.

Run from core/ with --output, --editor and --fetch-khronos to prepare the pinned
Khronos catalogue plus local models. --prepare-only, --import-only and
--runtime-only allow long checks to resume without downloading or importing again.
Assets stay in the ignored evidence directory; upstream URLs and hashes are kept.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process
from ruojing.engines.dsl import DslEngine

REPO = Path(__file__).resolve().parents[2]
UPSTREAM = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/"
EXTRA_VARIANTS = {
    "Box": ["glTF", "glTF-Embedded", "glTF-Draco"],
    "BrainStem": ["glTF-Draco", "glTF-Meshopt", "glTF-Meshopt-EXT"],
    "RiggedSimple": ["glTF", "glTF-Embedded"],
    "MeshoptCubeTest": ["glTF-Meshopt"], "Duck": ["glTF-Draco"], "Fox": ["glTF"],
}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    pending.replace(path)


def load(path):
    return json.loads(path.read_text("utf-8-sig"))


def document(path):
    data = path.read_bytes()
    if data[:4] == b"glTF":
        if len(data) < 20 or struct.unpack_from("<I", data, 8)[0] != len(data):
            raise ValueError("Invalid GLB length")
        return json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]].rstrip(b"\0"))
    return json.loads(data)


def features(doc):
    return dict(meshes=len(doc.get("meshes", [])), nodes=len(doc.get("nodes", [])),
                skins=[len(s["joints"]) for s in doc.get("skins", [])],
                clips=[a.get("name") for a in doc.get("animations", [])],
                animation_paths=sorted({c["target"].get("path", "pointer") for a in doc.get("animations", []) for c in a.get("channels", [])}),
                morph_targets=sum(len(p.get("targets", [])) for m in doc.get("meshes", []) for p in m["primitives"]),
                extensions=doc.get("extensionsUsed", []), required_extensions=doc.get("extensionsRequired", []))


def dependencies(doc):
    for item in [*doc.get("buffers", []), *doc.get("images", [])]:
        uri = item.get("uri", "")
        if uri and not uri.startswith("data:"):
            parsed = urllib.parse.urlsplit(uri)
            if parsed.scheme or parsed.netloc:
                raise ValueError("Remote model dependency: " + uri)
            yield urllib.parse.unquote(parsed.path)


def fetch(url, destination, allow_network, download_address=None):
    if destination.is_file():
        return
    if not allow_network:
        raise ValueError("Not cached; use --fetch-khronos: " + url)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_suffix(destination.suffix + ".download")
    if download_address and urllib.parse.urlsplit(url).hostname == "raw.githubusercontent.com":
        import ipaddress
        address = str(ipaddress.ip_address(download_address))
        result = subprocess.run(["curl.exe" if sys.platform == "win32" else "curl", "--noproxy", "*", "--resolve", f"raw.githubusercontent.com:443:{address}",
                                 "--fail", "--location", "--silent", "--show-error", "--connect-timeout", "5", "--max-time", "180", "--retry", "3", "--retry-delay", "0",
                                 "--continue-at", "-", "--output", str(pending), url], capture_output=True, timeout=740)
        if result.returncode:
            raise ValueError(result.stderr.decode("utf-8", "replace"))
        pending.replace(destination)
        return
    # The host may inherit an unavailable loopback proxy from the desktop sandbox.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    failure = None
    for _ in range(4):
        try:
            offset = pending.stat().st_size if pending.exists() else 0
            headers = {"User-Agent": "RuoJing-model-compatibility"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            with opener.open(urllib.request.Request(url, headers=headers), timeout=12) as response:
                resume = offset > 0 and response.status == 206
                expected = int(response.headers.get("Content-Length", 0))
                received = 0
                with pending.open("ab" if resume else "wb") as stream:
                    while chunk := response.read(256 * 1024):
                        stream.write(chunk)
                        received += len(chunk)
                if expected and received != expected:
                    raise ValueError("Incomplete model download")
            pending.replace(destination)
            return
        except Exception as error:
            failure = error
    raise failure


def prepare(args, output):
    game = output / "game"
    game.mkdir(parents=True, exist_ok=True)
    pin_file = output / "upstream.json"
    if not args.local_only and not pin_file.exists():
        fetch("https://api.github.com/repos/KhronosGroup/glTF-Sample-Assets/commits/main", output / "commit.json", args.fetch_khronos)
        commit = load(output / "commit.json")
        save(pin_file, {"sha": commit["sha"], "date": commit["commit"]["committer"]["date"]})
    pin = load(pin_file) if pin_file.exists() else None
    base = UPSTREAM + pin["sha"] + "/Models/" if pin else ""
    if not args.local_only:
        fetch(base + "model-index.json", output / "model-index.json", args.fetch_khronos, args.download_address)
    catalogue = load(output / "model-index.json") if not args.local_only else []
    cases = []
    for model in catalogue:
        preferred = "glTF-Binary" if "glTF-Binary" in model["variants"] else "glTF"
        for variant in dict.fromkeys([preferred, *EXTRA_VARIANTS.get(model["name"], [])]):
            if variant in model["variants"]:
                cases.append(dict(id=f"Case{len(cases):03}", name=model["name"], variant=variant,
                                  filename=model["variants"][variant], origin="Khronos", tags=model.get("tags", [])))

    def download(case):
        folder = game / "assets" / case["id"]
        path = folder / case["filename"]
        prefix = base + urllib.parse.quote(case["name"] + "/" + case["variant"] + "/", safe="/")
        case["url"] = prefix + urllib.parse.quote(case["filename"], safe="/")
        case["license_url"] = base + urllib.parse.quote(case["name"], safe="") + "/README.md"
        try:
            fetch(case["url"], path, args.fetch_khronos, args.download_address)
            doc = document(path)
            for dep in dependencies(doc):
                target = (path.parent / dep).resolve()
                if not target.is_relative_to(folder.resolve()):
                    raise ValueError("Dependency escapes sample directory: " + dep)
                fetch(urllib.parse.urljoin(case["url"], urllib.parse.quote(dep, safe="/")), target, args.fetch_khronos, args.download_address)
            case.update(source=path.relative_to(game).as_posix(), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), features=features(doc), prepared=True)
        except Exception as error:
            case.update(prepared=False, error=f"{type(error).__name__}: {error}")
        return case

    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = [executor.submit(download, c) for c in cases]
        for index, future in enumerate(as_completed(futures), 1):
            case = future.result()
            print(f"PREPARE {index}/{len(cases)} {case['id']} {case['name']} {case['variant']} {'OK' if case['prepared'] else case['error']}", flush=True)
    paths = [REPO / "web/public/star-spirit.glb", REPO / "web/public/star-spirit-pet.glb"]
    if args.local_models:
        paths = [Path(p) for p in args.local_models.read_text("utf-8-sig").splitlines() if p.strip()]
    seen = set()
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        case = dict(id=f"Case{len(cases):03}", name=path.name, variant=path.suffix, origin="local", original=str(path), sha256=digest)
        folder = game / "assets" / case["id"]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / path.name
        shutil.copyfile(path, target)
        try:
            doc = document(target)
            for dep in dependencies(doc):
                src, dst = (path.parent / dep).resolve(), (folder / dep).resolve()
                if not src.is_relative_to(path.parent.resolve()) or not dst.is_relative_to(folder.resolve()):
                    raise ValueError("Local dependency escapes model directory")
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            case.update(source=target.relative_to(game).as_posix(), features=features(doc), prepared=True)
        except Exception as error:
            case.update(prepared=False, error=str(error))
        cases.append(case)
    corpus = dict(schema=1, upstream=pin, catalogue_models=len(catalogue), cases=cases)
    save(output / "corpus.json", corpus)
    native = game / "native/unreal"
    native.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("fixtures") / "dsl_model_compatibility.cpp", native / "verifyModelCorpus.cpp")
    lines = ["game ModelCorpus 3d", "extern fn verifyModelCorpus(): bool", "state complete: bool = false"]
    lines += [f'entity {c["id"]} {{ mesh model {{ path {json.dumps(c["source"], ensure_ascii=False)} }} }}' for c in cases if c["prepared"]]
    lines += ["entity Probe { on update { if !complete { complete = verifyModelCorpus() } } }", "spawn Probe at (0,0,0)",
              "camera fixed { at (3,2,4) look (0,0,0) fov 45 }", "light ambient { color #fff intensity 1 }", "light sun { color #fff intensity 4 dir (3,5,4) }"]
    (game / "main.rj").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(dict(prepared=sum(c["prepared"] for c in cases), total=len(cases), catalogue_models=len(catalogue))), flush=True)


async def import_cases(args, output):
    game = output / "game"
    shutil.copyfile(Path(__file__).with_name("fixtures") / "dsl_model_compatibility.cpp", game / "native/unreal/verifyModelCorpus.cpp")
    corpus = load(output / "corpus.json")
    engine = DslEngine({"engines.unreal_path": args.editor})
    result, project = await engine._compile(game, "export", "unreal")
    if not result.ok:
        raise RuntimeError(result.log)
    manifest_bytes = (project / "Tools/asset-manifest.json").read_bytes()
    full = load(project / "Tools/asset-manifest.json")
    save(output / "full-manifest.json", full)
    by_source = {a["source"]: a for a in full["assets"]}
    for case in corpus["cases"]:
        if case["prepared"]:
            case["asset"] = by_source["Content/Imported/" + case["source"][7:]]
    save(output / "corpus.json", corpus)
    await build_project(engine, project, output)
    assets = full["assets"]
    batches = {}
    for asset in assets:
        group = int(asset["source"].split("/")[2].removeprefix("Case")) // args.batch_size
        batches.setdefault(group, []).append(asset)
    for index, batch in sorted(batches.items()):
        evidence = output / "imports" / f"batch-{index:03}.json"
        folders = {a["source"].split("/")[2] for a in batch}
        manifest = dict(full, assets=batch, materials=[], files=[f for f in full["files"] if f["path"].split("/")[2] in folders])
        batch_hash = hashlib.sha256((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()).hexdigest()
        if evidence.exists() and not args.retry and load(evidence)["report"].get("manifest_sha256") == batch_hash:
            continue
        save(project / "Tools/asset-manifest.json", manifest)
        # Restore this batch's provenance for safe retries, then require a new request ID.
        report_path = project / "Saved/RuoJing/asset-import.json"
        if evidence.exists():
            old = load(evidence)
            save(evidence.with_suffix(".previous.json"), old)
            save(report_path, old["report"])
        else:
            report_path.unlink(missing_ok=True)
        try:
            result = await engine._import_unreal_assets(project)
        finally:
            (project / "Tools/asset-manifest.json").write_bytes(manifest_bytes)
        actual = load(report_path) if report_path.exists() else {}
        save(evidence, dict(result=result.public(), report=actual))
        (evidence.with_suffix(".log")).write_text(result.log, encoding="utf-8")
        editor_log = project / "Saved/Logs/ModelCorpus.log"
        if editor_log.is_file():
            shutil.copyfile(editor_log, evidence.with_suffix(".editor.log"))
        print(f"IMPORT {index + 1}/{len(batches)}: {sum(a.get('status') in ('imported', 'unchanged') for a in actual.get('assets', []))}/{len(batch)} resources; {len(actual.get('errors', []))} errors", flush=True)
    (project / "Tools/asset-manifest.json").write_bytes(manifest_bytes)


async def build_project(engine, project, output):
    build_cs = project / "Source/ModelCorpus/ModelCorpus.Build.cs"
    text = build_cs.read_text("utf-8")
    if '"Json"' not in text:
        build_cs.write_text(text.replace('"Engine",', '"Engine", "Json",'), encoding="utf-8")
    result = await engine._unreal.validate(project)
    (output / "build.log").write_text(result.log, encoding="utf-8")
    if not result.ok:
        raise RuntimeError(result.log)


def summarise(output):
    corpus = load(output / "corpus.json")
    entries = {}
    batches = []
    for path in sorted((output / "imports").glob("batch-*.json")):
        if not re.fullmatch(r"batch-\d{3}\.json", path.name):
            continue
        batch = load(path)
        batches.append(dict(file=path.relative_to(output).as_posix(), ok=batch["result"]["ok"], error=batch["result"].get("error_code")))
        for entry in batch["report"].get("assets", []):
            entries[entry["source"]] = entry
    runtime_path = output / "game/export/unreal/Saved/RuoJing/model-compat-runtime.json"
    runtime = load(runtime_path) if runtime_path.exists() else {}
    observed = {c["id"]: c for c in runtime.get("cases", [])}
    validation_path = output / "source-validation.json"
    source_validation = load(validation_path) if validation_path.exists() else {}
    validations = {c["id"]: c for c in source_validation.get("cases", [])}
    for case in corpus["cases"]:
        if case["id"] in validations:
            case["source_validation"] = validations[case["id"]]
        if not case["prepared"]:
            case["status"] = "preparation_failed"
            continue
        case["import"] = entries.get(case["asset"]["source"], {}) if "asset" in case else {}
        case["status"] = "imported" if case["import"].get("status") in ("imported", "unchanged") else "import_failed" if case["import"] else "unverified"
        if case["id"] in observed:
            case["runtime"] = observed[case["id"]]
            case["status"] = "runtime_passed" if case["runtime"].get("ok") else "runtime_failed"
        if case.get("features", {}).get("clips") and any(not name for name in case["features"]["clips"]):
            case["delivery_gaps"] = ["Unnamed animations cannot be requested by playModel and were not played"]
    counts = {s: sum(c["status"] == s for c in corpus["cases"]) for s in sorted({c["status"] for c in corpus["cases"]})}
    report = dict(schema=1, catalogue_models=corpus["catalogue_models"], upstream=corpus["upstream"], counts=counts,
                  batches=batches, runtime_complete=runtime.get("complete", False),
                  source_validator=source_validation.get("version"), cases=corpus["cases"])
    save(output / "report.json", report)
    return report


def attribute_runtime_errors(log):
    errors, global_errors, case_errors = [], [], {}
    current = None
    for line in log.splitlines():
        begin = re.search(r"\[rj\] corpus begin: (Case\d+)", line)
        if begin:
            current = begin[1]
        if re.search(r": (?:Error|Fatal):|Ensure condition failed|Assertion failed|\[rj\] 未找到|\[rj\] 缺少", line):
            errors.append(line)
            (case_errors.setdefault(current, []) if current else global_errors).append(line)
        if "[rj] corpus case:" in line:
            current = None
    return errors, global_errors, case_errors


async def runtime_cases(args, output):
    report = summarise(output)
    project = output / "game/export/unreal"
    candidates = [c for c in report["cases"] if c.get("import", {}).get("status") in ("imported", "unchanged")]
    if args.runtime_only:
        shutil.copyfile(Path(__file__).with_name("fixtures") / "dsl_model_compatibility.cpp", output / "game/native/unreal/verifyModelCorpus.cpp")
        engine = DslEngine({"engines.unreal_path": args.editor})
        compiled, _ = await engine._compile(output / "game", "export", "unreal")
        if not compiled.ok:
            raise RuntimeError(compiled.log)
        await build_project(engine, project, output)
    # Bound memory and keep one difficult model from hiding the other observations.
    all_observations = []
    for index in range(0, len(candidates), 8):
        cases = candidates[index:index + 8]
        plan = [dict(id=c["id"], path=c["asset"]["object_path"], clips=c["asset"]["clips"]) for c in cases]
        save(project / "Saved/RuoJing/model-compat-plan.json", plan)
        proof = project / "Saved/RuoJing/model-compat-runtime.json"
        proof.unlink(missing_ok=True)
        log_path = output / f"runtime-{index // 8:03}.log"
        log_path.unlink(missing_ok=True)
        engine = DslEngine({"engines.unreal_path": args.editor})
        code, log = await run_process([engine._unreal.executable(), str(project / "ModelCorpus.uproject"), "/Engine/Maps/Entry", "-game", "-unattended", "-RenderOffscreen", "-nosound", "-nosplash", "-rj-model-corpus", "-ResX=512", "-ResY=512", f"-abslog={log_path}"], timeout=240)
        (output / f"runtime-{index // 8:03}-stdout.log").write_text(log, encoding="utf-8")
        result = load(proof) if proof.exists() else {}
        runtime_log = log_path.read_text("utf-8", errors="replace") if log_path.exists() else log
        errors, global_errors, case_errors = attribute_runtime_errors(runtime_log)
        result["errors"] = errors
        for row in result.get("cases", []):
            row["process_exit_code"] = code
            row["errors"] = global_errors + case_errors.get(row["id"], [])
            if code != 0 or row["errors"]:
                row["ok"] = False
            screenshot = project / "Saved/RuoJing" / row.get("screenshot", "missing.png")
            if screenshot.is_file():
                from PIL import Image, ImageChops
                image = Image.open(screenshot).convert("RGB")
                background = Image.new("RGB", image.size, image.getpixel((0, 0)))
                histogram = ImageChops.difference(image, background).convert("L").histogram()
                row["render"] = dict(size=list(image.size), differing_pixels=sum(histogram[13:]),
                                     appearance_parity="unverified")
                target = output / "screenshots" / screenshot.name
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(screenshot, target)
        result.update(exit_code=code, log=log_path.name)
        save(output / "runtime" / f"batch-{index // 8:03}.json", result)
        all_observations.extend(result.get("cases", []))
        print(f"RUNTIME {index // 8 + 1}/{(len(candidates) + 7) // 8}: {len(result.get('cases', []))}/{len(cases)} observed, exit {code}", flush=True)
    save(project / "Saved/RuoJing/model-compat-runtime.json", dict(complete=len(all_observations) == len(candidates), cases=all_observations))


async def main(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.prepare_only or not (output / "corpus.json").exists():
        prepare(args, output)
    if args.prepare_only:
        return 0
    if not args.runtime_only:
        await import_cases(args, output)
    if not args.import_only:
        await runtime_cases(args, output)
    report = summarise(output)
    print(json.dumps(dict(cases=len(report["cases"]), counts=report["counts"], report=str(output / "report.json")), ensure_ascii=False), flush=True)
    acceptable = {"imported"} if args.import_only else {"runtime_passed"}
    return 0 if set(report["counts"]) <= acceptable else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--editor", required=True)
    parser.add_argument("--fetch-khronos", action="store_true")
    parser.add_argument("--download-address", help="Optional current GitHub DNS address; curl preserves host name and TLS verification")
    parser.add_argument("--local-only", action="store_true", help="Use only local models, with no catalogue or network")
    parser.add_argument("--local-models", type=Path)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--retry", action="store_true")
    stages = parser.add_mutually_exclusive_group()
    stages.add_argument("--prepare-only", action="store_true")
    stages.add_argument("--import-only", action="store_true")
    stages.add_argument("--runtime-only", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
