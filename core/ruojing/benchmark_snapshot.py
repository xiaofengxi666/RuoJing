"""Run paid comparisons from the current on-disk sources, including uncommitted files."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def input_roots(root):
    paths = ["core/ruojing", "core/benchmarks", "core/scripts/fixtures", "dsl/dist", "dsl/src",
             "dsl/package.json", "web/node_modules/esbuild", "web/node_modules/@esbuild",
             "web/node_modules/@babel/parser", "web/package-lock.json"]
    if not (root / "dsl/dist/rjc.mjs").is_file():
        paths.append("dsl/node_modules/typescript")  # The source compiler imports the TypeScript parser.
    yield from (root / name for name in paths)
    yield from sorted((root / "core/scripts").glob("benchmark*.py"))


def inputs(root):
    for path in input_roots(root):
        if path.is_file():
            yield path
        elif path.is_dir():
            for directory, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
                for file in sorted(files):
                    if not file.startswith(".") and not file.endswith((".pyc", ".pyo")):
                        yield Path(directory) / file


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def capture(root, destination):
    hashes = {}
    for path in inputs(root):
        name = path.relative_to(root).as_posix()
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        hashes[name] = file_hash(target)
    if hashes != {p.relative_to(root).as_posix(): file_hash(p) for p in inputs(root)}:
        raise ValueError("冻结期间基准输入发生变化，请重试。")
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    manifest = {"schema_version": 1, "sha256": digest, "files": hashes}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), "utf-8")


def frozen(output):
    return ROOT == Path(output).resolve() / "source" and (ROOT / "manifest.json").is_file()


def prepare_output(output):
    output = Path(output)
    if frozen(output) and set(p.name for p in output.iterdir()) == {"source"}:
        return
    output.mkdir(parents=True, exist_ok=False)


def provenance(output):
    if frozen(output):
        manifest = json.loads((ROOT / "manifest.json").read_text("utf-8"))
        return {"source_snapshot": {"manifest": "source/manifest.json", "sha256": manifest["sha256"]}}
    return {}


def launch(script, output, argv=None, *, resume=False):
    """Reserve the result directory and run its copied entry point in a fresh interpreter."""
    output = Path(output).resolve()
    if frozen(output):
        return None
    entry = Path(script).resolve().relative_to(ROOT)
    # A destination inside the runtime inputs would recursively copy its own output.
    if any(output.is_relative_to(path) for path in input_roots(ROOT)):
        raise ValueError("基准输出目录必须位于被采集的源码目录之外。")
    if resume:
        source = output / "source"
        manifest = json.loads((source / "manifest.json").read_text("utf-8"))
        hashes = {p.relative_to(source).as_posix(): file_hash(p) for p in inputs(source)}
        expected_sha = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        if hashes != manifest.get("files") or expected_sha != manifest.get("sha256"):
            raise ValueError("本轮冻结源码或清单已改变，无法继续。")
    else:
        output.mkdir(parents=True, exist_ok=False)
        try:
            with TemporaryDirectory(dir=output) as stage:
                staged = Path(stage) / "source"
                staged.mkdir()
                capture(ROOT, staged)
                staged.rename(output / "source")
        except (OSError, ValueError):
            if not any(output.iterdir()):
                output.rmdir()
            raise
    return subprocess.run([sys.executable, "-I", "-B", str(output / "source" / entry),
                           *(sys.argv[1:] if argv is None else argv)], check=False).returncode
