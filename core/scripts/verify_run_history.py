"""Measure history reads using isolated, explicitly synthetic data; never contacts a model."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.storage import Storage, _write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, default=1000)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    store = Storage(args.output / "synthetic-data")
    pid = store.create_project("合成性能夹具（非真实运行）", "web", "2d")["id"]
    runs = store.project_dir(pid) / "runs"
    runs.mkdir(exist_ok=True)
    for index in range(args.count):
        rid = f"run_synthetic_{index:06}"
        _write_json(runs / f"{rid}.json", dict(id=rid, project_id=pid, created_at="2026-01-01T00:00:00Z",
                    status="completed", runtime_version=1, prompt="合成性能记录", tasks=[], context={"synthetic": "x" * 32768}))
        (runs / f"{rid}.events.jsonl").write_text("".join(json.dumps(dict(seq=index * 100 + n + 1,
                    run_id=rid, project_id=pid, type="log", data={"message": "synthetic"})) + "\n" for n in range(100)), "utf-8")

    def digest():
        result = hashlib.sha256()
        for path in sorted(runs.iterdir()):
            result.update(path.name.encode())
            result.update(path.read_bytes())
        return result.hexdigest()

    before = digest()
    original = Path.open
    def measure(action):
        reads = {"metadata": 0, "events": 0}
        def observed(path, mode="r", *values, **options):
            if path.parent.name == "runs" and "r" in mode:
                reads["events" if path.suffix == ".jsonl" else "metadata"] += 1
            return original(path, mode, *values, **options)
        start = time.perf_counter()
        with patch.object(Path, "open", observed):
            value = action()
        return value, dict(elapsed_ms=round((time.perf_counter() - start) * 1000, 2), source_reads=reads)

    full, baseline = measure(lambda: store.list_runs(pid, include_events=False))
    first, migration = measure(lambda: store.runs_page(pid))
    restarted = Storage(store.root.parent)
    _, restart = measure(lambda: (restarted.recover_interrupted_runs(), restarted.run_index.high_water()))
    page, indexed = measure(lambda: restarted.runs_page(pid))
    assert [r["id"] for r in page["items"]] == [r["id"] for r in full[:30]]
    assert page == first and restarted.run_index.high_water() == args.count * 100
    assert restart["source_reads"] == indexed["source_reads"] == {"metadata": 0, "events": 0}
    assert digest() == before
    result = dict(scope="isolated synthetic history, local I/O measurements only", runs=args.count,
                  events=args.count * 100, full_metadata_list=baseline, first_migration=migration,
                  warm_restart=restart, indexed_page=indexed, source_files_unchanged=True)
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
