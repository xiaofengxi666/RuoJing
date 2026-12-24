"""Audit the maker's actual image selection from archived dual-device routes. No model calls."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class Archive:
    def __init__(self, root):
        self.root = root

    def project_dir(self, pid):
        return self.root / pid


def collect(args):
    sys.path.insert(0, str(args.core.resolve()))
    from ruojing import mind_choices, mind_endings
    from ruojing.world import model as world_model
    from ruojing.runtime import mind_delivery, playtest_images
    from ruojing.playtesting import PlayScenario
    from ruojing.tools.playtest import describe_screenshots

    modules = [mind_choices, mind_endings, world_model, mind_delivery, playtest_images]
    methods = {m.__name__: digest(Path(m.__file__)) for m in modules}
    assert all(Path(m.__file__).is_relative_to(args.core.resolve()) for m in modules)
    record = HERE / "verified-v2/choices/first-choices.json"
    prior = read(record)
    rows = {}
    storage = Archive(args.work.resolve())
    storage.root.mkdir(parents=True, exist_ok=False)
    for name, game in prior["games"].items():
        project = storage.project_dir(name)
        frames = {"without": {}, "with": {}}
        rows[name] = {}
        for device, info in game["devices"].items():
            source = args.source / name / device
            assert digest(source / "report.json") == info["report_sha"]
            report = read(source / "report.json")
            route = PlayScenario.model_validate(report["scenario"])
            assert route.device == device
            folder = project / "runtime/playtests" / device
            folder.mkdir(parents=True, exist_ok=False)
            for shot in source.glob("*.png"):
                shutil.copyfile(shot, folder / shot.name)
            report.update(id=device, revision=game["revision"], report_url=f"/local/{device}")
            describe_screenshots(folder, "", report["screenshots"])
            pair = mind_choices.first_choice(route, report)
            assert pair and pair == info["pair"]
            assert not mind_endings.result_label_warning(report)
            report["world_model"] = world_model.route_insight(report)
            assert not report["world_model"].get("review")
            for mode, group in frames.items():
                summary = {**report, "first_choice": pair} if mode == "with" else report
                group[device] = playtest_images.mind_frames(storage, name, summary)
            rows[name][device] = dict(report_sha=info["report_sha"], same_choice=True)
            assert digest(source / "report.json") == info["report_sha"]
        for mode, group in frames.items():
            images = mind_delivery._paired_frames(group)
            assert len(images) == 4
            for device in game["devices"]:
                files = []
                for img in images:
                    if not img["path"].startswith("runtime/visual/" + device + "/"):
                        continue
                    checksum = digest(project / img["path"])
                    originals = args.source / name / device
                    matches = [p.name for p in originals.glob("*.png") if digest(p) == checksum]
                    assert len(matches) == 1 and img["sha256"] == checksum
                    files.append(dict(file=matches[0], sha256=checksum, label=img["label"]))
                assert len(files) == 2
                rows[name][device][mode] = files
        assert rows[name]["desktop"]["with"] == rows[name]["desktop"]["without"]
        for device, info in game["devices"].items():
            assert info["pair"]["frames"][1] not in [r["file"] for r in rows[name][device]["without"]]
        assert [r["file"] for r in rows[name]["mobile"]["with"]] == game["devices"]["mobile"]["pair"]["frames"]
        print(name, {k: [i["file"] for i in rows[name]["mobile"][k]] for k in frames})
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        data = dict(scope=("Archive replay of the maker's four attachment slots. "
                           "With and without first_choice in the same code. No model request or visual verdict."),
                    source_sha256=digest(record), methods=methods, games=rows)
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--core", type=Path, default=ROOT / "core")
    parser.add_argument("--source", type=Path, default=ROOT / ".validation/aq15/nonvisual-c")
    options = parser.parse_args()
    if not __debug__ or options.output.exists():
        parser.error("Enable assertions and choose a new file")
    collect(options)
