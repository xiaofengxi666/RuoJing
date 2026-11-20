import json
import shutil

import pytest

from ruojing import benchmark_snapshot as snapshot


def test_fresh_interpreter_runs_both_arms_from_the_frozen_working_tree(tmp_path, monkeypatch):
    root, output = tmp_path / "checkout", tmp_path / "out"
    package = root / "core/ruojing"
    package.mkdir(parents=True)
    shutil.copyfile(snapshot.__file__, package / "benchmark_snapshot.py")
    fixture = root / "core/benchmarks/fixture"
    fixture.parent.mkdir()
    fixture.write_text("uncommitted", "utf-8")
    parser = root / "dsl/node_modules/typescript/package.json"
    parser.parent.mkdir(parents=True)
    parser.write_text("{}", "utf-8")
    runtime = package / "current.py"
    runtime.write_text('value = "before"', "utf-8")
    entry = root / "core/scripts/benchmark_probe.py"
    entry.parent.mkdir()
    entry.write_text("""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing import benchmark_snapshot as snapshot
output, original = map(Path, sys.argv[1:])
assert snapshot.launch(__file__, output) is None
snapshot.prepare_output(output)
arms = []
for value in ('baseline', 'candidate'):
    (original / 'core/benchmarks/fixture').write_text(value, 'utf-8')
    (original / 'core/ruojing/current.py').write_text('value = "changed"', 'utf-8')
    from ruojing import current
    arms.append([current.value, (snapshot.ROOT / 'core/benchmarks/fixture').read_text('utf-8')])
(output / 'report.json').write_text(json.dumps(dict(arms=arms, **snapshot.provenance(output))), 'utf-8')
""", "utf-8")
    monkeypatch.setattr(snapshot, "ROOT", root)
    assert snapshot.launch(entry, output, [str(output), str(root)]) == 0
    report = json.loads((output / "report.json").read_text("utf-8"))
    manifest = json.loads((output / report["source_snapshot"]["manifest"]).read_text("utf-8"))
    assert manifest["sha256"] == report["source_snapshot"]["sha256"]
    assert manifest["files"]["core/benchmarks/fixture"] == snapshot.file_hash(output / "source/core/benchmarks/fixture")
    assert manifest["files"]["dsl/node_modules/typescript/package.json"] == snapshot.file_hash(parser)
    assert report["arms"] == [["before", "uncommitted"]] * 2
    with pytest.raises(FileExistsError):
        snapshot.launch(entry, output, [])
    with pytest.raises(ValueError, match="输出目录"):
        snapshot.launch(entry, fixture.parent / "out", [])


def test_capture_refuses_input_changes_during_copy(tmp_path, monkeypatch):
    source = tmp_path / "core/benchmarks/input"
    source.parent.mkdir(parents=True)
    source.write_text("original", "utf-8")
    copy = shutil.copy2

    def edit_after_copy(path, target):
        copy(path, target)
        path.write_text("edited during capture", "utf-8")

    monkeypatch.setattr(shutil, "copy2", edit_after_copy)
    with pytest.raises(ValueError, match="冻结期间"):
        snapshot.capture(tmp_path, tmp_path / "copy")
    assert not (tmp_path / "copy/manifest.json").exists()
