"""Post-study eligibility check on immutable visual-review records. Does not request new reviews."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / ".validation/fh19"
sys.path.insert(0, str(ROOT / "core"))
from ruojing.art_comparison import art_review_frames
from ruojing.game_production import GAMEPLAY_PURPOSES
from ruojing.tools.playtest import verify_playtest_files


def read(file):
    return json.loads(file.read_bytes())


def previous_rule(actions, frames):
    return {s["file"] for s in frames if type(i := s.get("step_index")) is int and 0 <= i < len(actions)
            and actions[i].get("purpose") in GAMEPLAY_PURPOSES and not s.get("sequence")
            and not s.get("blank_canvas") and isinstance(s.get("state"), dict)
            and s["state"].get("phase") == "playing"}


def audit():
    evidence = read(DATA / "evidence.json")
    results, polishing = [], {}
    for name, groups in evidence["trials"].items():
        polishing[name] = {}
        for group in ("self", "notes"):
            folder = DATA / "live" / group / name
            gen = read(folder / "generation.json")
            assert groups[group]["revision"] == gen["final_revision"]
            run = read(folder / gen["run_file"])
            assert run["game_production"]["playtest_polish"]
            task = run["tasks"][0]
            diag = task["diagnostics"].get("visual_polish", {})
            polishing[name][group] = dict(target=diag.get("target", {}).get("aspect"),
                **{k: diag.get(k) for k in ("status", "reason", "pages_needed", "pages_available", "before")})
            storage = SimpleNamespace(project_dir=lambda pid: folder / "home/projects" / pid)
            for e in task["playtests"]:
                review = e.get("visual_review")
                if not review or not review.get("rubric_frames"):
                    continue
                saved = verify_playtest_files(storage, gen["project_id"], e)
                frames = [s for s in saved["screenshots"] if s["file"] in review["rubric_frames"]]
                before = previous_rule(e["scenario"]["steps"], frames)
                after = art_review_frames(e, frames, saved)
                assert before <= after and bool(before) == bool(review.get("art_rubric"))
                phases = {s["state"]["phase"] for s in frames if s["file"] in after}
                assert phases and phases <= {"play", "choice", "playing"}
                results.append(dict(name=name, group=group, device=e["device"], report=e["report_sha"],
                                    final_revision=gen["final_revision"] == e["revision"],
                                    before=sorted(before), after=sorted(after), phases=sorted(phases),
                                    original_art_rubric=bool(review.get("art_rubric"))))
    assert len({r["report"] for r in results}) == len(results)
    summary = dict(reports=len(results), before=sum(bool(r["before"]) for r in results),
                   after=sum(bool(r["after"]) for r in results),
                   extra_frames=sum(len(r["after"]) - len(r["before"]) for r in results))
    return dict(summary=summary, original_polishing=polishing, eligibility=results,
                files={name: hashlib.sha256((ROOT / "core/ruojing" / name).read_bytes()).hexdigest()
                       for name in ("tools/playtest.py", "art_comparison.py", "playtesting.py")})


if __name__ == "__main__":
    report = audit()
    (DATA / "eligibility.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(report["summary"])
