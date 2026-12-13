"""Replay the archived games, then try the visible policy's own input on a fresh page."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
TRANSFER = runpy.run_path(str(HERE / "strategy-transfer.py"))

from ruojing.benchmark import save
from ruojing.choice_teaching import same_play, teaching_result
from ruojing.playtesting import Expectation, PlayStep, run_scenario
from ruojing.strategy_search import observation


def teach(source, level, version):
    if level == "ice":
        anchor = '  $("controls").hidden = !play;'
        cue = '按空格或点按「等待 1 回合」，下一滑可捕金鱼'
        change = '''  if (play && !msg && s.trail.some(index => lake[index] === "B" && !s.catch.includes(index))) {
    $("status").textContent = "金鱼溜走了。下次CUE";
  }
'''
        if version == "taught":
            change += '''  if (play && !msg && !s.turn) $("status").textContent = "冰棱每回合升降。CUE";
  if (play && !msg && s.turn && !s.trail.length && !s.catch.some(index => lake[index] === "B")) {
    $("status").innerHTML = shard + (open ? "冰棱已沉" : "冰棱升起") + " ｜ 下一滑经过金鱼即可捕获";
  }
'''
        replacement = change.replace("CUE", cue) + anchor
    else:
        anchor = "  byId('message').textContent = message;"
        replacement = anchor + '''
  if (state.phase === 'playing') {
    const [main, branch] = waves[state.turn];
    byId('message').textContent = `主河还缺 ${Math.max(0,main-state.main)} · 支流还缺 ${Math.max(0,branch-state.branch)}。` + message;
  }'''
    if source.count(anchor) != 1:
        raise ValueError("教学插入点已变化")
    return source.replace(anchor, replacement)


async def play(args, scenario, **options):
    folder = args.output / scenario.name
    report = await run_scenario(args.browser, args.output, folder, scenario, extra_pages=0, require_audio=False,
                                require_performance=False, **options)
    report.update(id=scenario.name, scenario=scenario.model_dump())
    save(folder / "report.json", report)
    if (not report.get("ok") or any(report.get(key) for key in ("errors", "blocked_inputs", "blocked_requests",
                                                               "control_settle_timeouts", "early_ending"))):
        raise ValueError(f"{scenario.name} 试玩失败：{report['errors']}")
    return report


async def branch(args, record, level, version, device, name):
    identity = f"{level}-{version}-{device}-{name}"
    expected = record["runs"][f"{level}-new-{device}-{name}"]
    ice = level == "ice"
    scenario = TRANSFER["route"](identity, device, name, ice, expected.get("sequence"))
    plan = dict(start=1, marker=2 if ice else 1, grid=ice, end=6 if ice else 3, metric="tileId" if ice else "score")
    if ice and name == "A":
        scenario.steps[2].expect = Expectation(area="controls", path="tileId", operator="changed")
    scenario.steps[plan["end"]].expect = Expectation(area="ending", path="phase", value="won")
    report = await play(args, scenario, teaching_window=(1, plan["marker"]), slide_choice=ice,
                        strategy_move=1 if ice and name == "C" else None)
    sample = observation(report, scenario, plan, original=name == "A")
    end = report["steps"][plan["end"]]["observation"]["state"]
    if (not sample or any(end[key] != value for key, value in expected.items() if key not in {"scores", "sequence", "reset"})
            or not ice and [step["observation"]["state"]["score"] for step in report["steps"][1:4]] != expected["scores"]):
        raise ValueError(f"{identity} 与归档结果不符")
    return scenario, report, sample


async def dispatch(args, pair, result):
    higher = int(result["higher"] == "alternate")
    mode = "first" if result["first"] == "guided" else "retry"
    sample = pair[0 if mode == "first" else 1 - higher][1]["steps"][1]["teaching"]
    target = sample[mode]["target"]
    original = pair[0][0]
    if target[0] == "key":
        step = PlayStep(action="key", key=target[1], label=mode, capture=True)
    else:
        step = PlayStep(action="touch" if original.device == "mobile" else "click", x=target[1], y=target[2],
                        label=mode, capture=True)
    scenario = original.model_copy(update=dict(name=original.name[:-1] + mode, steps=[original.steps[0], step]))
    fresh = await play(args, scenario, teaching_window=(1, 1))
    actual = fresh["steps"][1]
    expected = pair[higher][1]["steps"][1]
    if (actual["teaching"]["screen"] != sample["screen"] or actual["observation"]["state"] != expected["observation"]["state"]
            or actual.get("input_point") != expected.get("input_point")):
        raise ValueError(f"{scenario.name} 实际操作没有重现对应状态")
    return dict(mode=mode, target=target, id=scenario.name)


async def compare(args, record, level, device):
    baseline = None
    results = []
    for version in (("new", "late", "taught") if level == "ice" else ("new", "taught")):
        pair = await asyncio.gather(*(branch(args, record, level, version, device, name) for name in ("A", "C")))
        if baseline and not all(same_play(old[1], new[1]) for old, new in zip(baseline, pair)):
            raise ValueError(f"{level}-{version}-{device} 教学修改改变了玩法状态")
        baseline = baseline or pair
        result = teaching_result(pair[0][1], pair[1][1], 1, pair[0][2], pair[1][2])
        print(level, device, version, result, flush=True)
        if (not result or result["first"] != ("guided" if version == "taught" else "unclear")
                or version == "late" and result["retry"] != "guided"):
            raise ValueError("未重现教学对照，请检查两路报告")
        if version != "new":
            result["dispatch"] = await dispatch(args, pair, result)
        results.append(result)
    return results


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    record = json.loads((HERE / "strategy-transfer-20261212.json").read_text("utf8"))
    TRANSFER["unpack"](args.output, record)
    results = dict(archive_sha256=record["archive_sha256"], files={}, trials=[])
    for level in ("ice", "port", "fork", "surge"):
        source = (args.output / f"{level}-new.html").read_text("utf8")
        for version in (("late", "taught") if level == "ice" else ("taught",)):
            path = args.output / f"{level}-{version}.html"
            path.write_bytes(teach(source, level, version).encode("utf8"))
            results["files"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        for device in ("desktop", "mobile"):
            results["trials"].extend(await compare(args, record, level, device))
            save(args.output / "results.json", results)


if __name__ == "__main__":
    asyncio.run(main())
