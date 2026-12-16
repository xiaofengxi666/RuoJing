"""Rebuild the shareable summary from local archives. No network or generation."""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
import choices
import judge
from replay import (BOOK, CASES, ROOT, VIEWPORTS, evidence_for, measured_report, plan, read,
                    reassess, save, sha, source, source_revision)
from ruojing.web_quality_benchmark import source_hash

DATA = ROOT / ".validation/rq02"
ARMS = ("mind", "codex")
NAMES = ("cloud2", "snow1", "tram1", "pond1")
MODEL = "gpt-6.3-astra"


def provenance():
    a, b = [read(DATA / side / "conditions.json") for side in ARMS]
    rj, codex = a.pop("frozen"), b.pop("frozen")
    assert a == b and a["model"] == MODEL and a["reasoning_effort"] == "high"
    assert a["cases_sha"] == sha(judge.HERE / "cases.json") and a["limits"] == BOOK["limits"]
    assert source_hash(DATA / "mind/source") == rj
    catalog = Path("E:/AI/codex-main/codex-rs/models-manager/models.json")
    model = next(v for v in read(catalog)["models"] if v["slug"] == MODEL)
    template = model["model_messages"]["instructions_template"]
    assert sha(catalog) == codex["catalog_sha"] and judge.digest(template.encode()) == codex["template_sha"]
    assert sha(ROOT / ".validation/q13/rt/debug/codex-app-server.exe") == codex["binary_sha"]
    return dict(**a, mind=rj, codex=codex, visual_protocol=sha(judge.POLICY))


def log(side, name, meta):
    folder = DATA / side / name
    mind = side == "mind"
    trial = name.split(".")[0]
    row = read(folder / ("generation.json" if mind else "result.json"))
    meter = read(folder / ("requests.json" if mind else "meter.json"))
    wire = read(folder / "wire.json")
    assert len(wire) == len(meter) == row["requests"] and row["model"] == MODEL
    assert all(x["model"] == MODEL and x["reasoning_effort"] == "high" for x in wire)
    assert {k: sum(x[k] or 0 for x in meter) for k in row["usage"]} == row["usage"]
    info = read(folder / "job.json") if mind else row
    assert info["prompt"] == CASES[trial[:-1]]["task"] + BOOK["common"]
    if mind:
        assert info["source"] == meta[side] and info["game_mind"] and info["maker_vision"]
        run = read(folder / row["run_file"])
        settings = run["runtime_settings"]
        assert settings["web_game_mind"] and not settings["web_game_mind_draft"]
    else:
        assert all(row[k] == v for k, v in meta[side].items())
        assert set(read(folder / "codex_effort.json")) == {"low"}
        assert all(x["sent_reasoning_effort"] == "high" for x in meter)
    summary = dict(status=row["status"], requests=len(wire), seconds=row["seconds"], **row["usage"])
    if trial != name:
        assert meter[-1]["error_code"] == "stream_error" and meter[-1]["prompt_tokens"] is None
        return dict(**summary, interrupted="stream_error", missing_usage=1)
    assert all(x["prompt_tokens"] and x["completion_tokens"] for x in meter)
    if mind:
        gates = run.get("quality_results")
        summary.update(passed_gates=sum(g["status"] == "passed" for g in gates) if gates else None,
                       reported_gates=len(gates) if gates else None,
                       timed_out=bool(row.get("timed_out")), phase_use=row["token_budget"]["phase_used"])
    else:
        assert row["status"] == "completed" and row["blocked"] is None
        assert set(row["tools"]) <= {"read_file", "write_file", "edit_file", "play_game"}
    summary["first_play_tokens"] = row["first_play_game"]["total"] if mind else row["first"]["tokens"]
    revision = source_revision(source(folder, side, name))
    passes = []
    for w in VIEWPORTS:
        for index in (0, 1):
            receipt, location = evidence_for(folder / "proof" / f"{w}-{index}")
            scenario = plan(name[:-1], index, w)
            assert receipt["revision"] == revision and receipt["capture"]
            assert receipt["scenario"] == scenario.model_dump(mode="json", exclude_none=True)
            check = reassess(receipt, CASES[name[:-1]], scenario, index, measured_report(receipt, location))
            passes.append(check["passed"])
    return dict(**summary, revision=revision, replay_passes=passes)


def votes(name):
    folder = DATA / "review" / name
    index = folder / "paired.json"
    pair = read(index)
    assert pair["protocol"] == sha(judge.POLICY) and pair["book"] == sha(judge.HERE / "cases.json")
    assert pair["labels"] == judge.SPEC["labels"]
    for arm in ARMS:
        for device, size in judge.SPEC["frames"].items():
            _, image = judge.sheet(DATA, name, arm, *size, pair["labels"])
            assert image == pair["cases"][arm][device]
            assert sha(folder / (image["sheet"] + ".jpg")) == image["sheet"]
    assert sorted(pair["order"]) == [list(reversed(ARMS)), list(ARMS)]
    result = []
    for i, order in enumerate(pair["order"]):
        record = read(folder / f"vote-{i}.json")
        assert record["model"] == MODEL and record["pair"] == sha(index) and record["order"] == order
        assessment = judge.validate(record["assessment"])
        result.append(dict(first=order[0], **{arm: [assessment[k][d] for d in judge.DIMENSIONS]
                                              for arm, k in zip(order, "AB", strict=True)}))
    return result


def audit(work):
    meta = provenance()
    trials = {name: dict(title=CASES[name[:-1]]["title"], votes=votes(name),
                         **{side: log(side, name, meta) for side in ARMS}) for name in NAMES}
    first = {side: log(side, "tram1.err1", meta) for side in ARMS}
    choices.ARCHIVE, choices.GAMES = DATA, ("cloud2", "snow1")
    sweep = choices.audit(work / "routes-a")
    assert sweep == read(work / "routes-a/routes.json")
    frames = read(work / "frames-a/frames.json")
    for row in frames:
        assert row["revision"] == trials["tram1"][row["arm"]]["revision"]
        for frame in row["frames"].values():
            assert sha(work / "frames-a" / frame["file"]) == frame["sha256"]
    audio = read(work / "audio-b/audio.json")
    assert audio["revision"] == trials["tram1"]["mind"]["revision"]
    for row in audio["rows"]:
        assert row["report"] == sha(work / "audio-b" / row["device"] / row["variant"] / "report.json")
    return dict(protocol=meta, dimensions=judge.DIMENSIONS, trials=trials, interrupted_tram=first,
                sweeps=sweep, frames=frames, audio=audio)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, default=ROOT / ".validation/aq15")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = audit(args.work)
    if args.output:
        if args.output.exists():
            raise FileExistsError(args.output)
        save(args.output, data)
    else:
        assert data == read(HERE / "evidence.json")
    print("Checked source fingerprints, usage receipts, screenshots, votes, routes and audio.")
