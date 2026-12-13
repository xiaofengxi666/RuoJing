"""Replay a one-landmark experiment and a shipped puzzle through the real maker tool, offline."""
import argparse
import asyncio
import json
from pathlib import Path
import random
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.level_transfer import production_probe
from ruojing.playtesting import PlayScenario
from ruojing.quality_blind_review import copy_blind_game, score_blind
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services
from ruojing.storage import safe_join
from ruojing.template_catalog import catalog, write_game
from ruojing.tools.decision_probe import DecisionArgs, probe_game_decision
from ruojing.tools.playtest import record_playtest, used_playtest_pages, verify_playtest_files


def mail_route(device, seed, case):
    keys = {"wait": "Space", "right": "ArrowRight", "post": "ArrowUp"}

    def press(target, area=None, field=None, value=None):
        action = dict(action="touch" if device == "mobile" else "click", selector="#" + target)
        if device == "desktop" and target in keys:
            action = dict(action="key", key=keys[target])
        check = dict(area=area, path=field, value=value) if area else None
        return dict(**action, label=target, duration_ms=220, capture=area in {"start", "ending"} or field == "level", expect=check)

    first = press("right", "controls", "position", 1) if case == "fork-alt" else press("wait", "controls", "hard", True)
    middle = [press("right"), press("right")] if case == "through" else [press("right")]
    return PlayScenario(name="三封冬信", device=device, seed=seed, steps=[
        press("start", "start", "phase", "playing"), first, press("right"),
        press("post", "progress", "delivered", True), press("next", "progress", "level", 1), *middle,
        press("post", "progress", "delivered", True), press("next", "progress", "level", 2),
        press("wait" if case in {"east", "through"} else "right"), press("right"), press("post", "ending", "phase", "won"),
        press("restart", "restart", "level", 0), dict(action="inspect", label="重开", expect=dict(area="restart", path="phase", value="playing")),
    ])


async def experiment(service, case, device, seed, output, copies):
    if case == "lamps":
        _, files, routes = next(catalog(["tpl_000000001007"]))
        route = next(item for item in routes if item.device == device)
        scenario = PlayScenario.model_validate(dict(route.model_dump(), seed=seed))
        prompt = "做一个两关的灯阵解谜游戏。"
    else:
        path = Path(__file__).with_name("ice-post")
        files = {name: (path / name).read_bytes() for name in ("index.html", "post.js")}
        if case in {"east", "through"}:
            if files["post.js"].count(b"destination: 2,") != 1:
                raise ValueError("需要唯一的末关投递点")
            files["post.js"] = files["post.js"].replace(b"destination: 2,", b"destination: 3,")
        if case == "through":
            files["post.js"] = files["post.js"].replace(b"destination: 1,", b"destination: 3,")
        scenario = mail_route(device, seed, case)
        prompt = "做一个有三关的冰湖送信解谜游戏。"
    store = service.storage
    project = store.create_project(case + "-" + device, "web", "2d")
    pid = project["id"]
    write_game(store.game_dir(pid), files)
    revision = store.game_revision(pid)
    ctx = ToolContext(service, pid, run_id="run_transfer", task_id="task_transfer", state=dict(
        single_agent=True, agent_game_gate=True, acceptance=game_contract(project, dict(mode="agent", prompt=prompt)),
        game_production=dict(decision_probe=production_probe(prompt, None, True), mode="agent", gates=[])))
    entry, _ = await record_playtest(ctx, scenario)
    if not entry["ok"]:
        raise ValueError((case, device, entry["errors"], [row for row in entry["checks"] if not row["passed"]]))
    result = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
    trial = result.receipt["decision_probe"]
    report = verify_playtest_files(store, pid, entry)
    if (trial["status"] != "observed" or "contact_sheet" not in trial or revision != store.game_revision(pid)
            or len(ctx.state["playtests"]) != 1 or any(step["observation"]["overflow"] for step in report["steps"])):
        raise ValueError((case, device, result.text))
    sheet = trial["contact_sheet"]
    shutil.copyfile(safe_join(store.project_dir(pid), sheet["path"]), output / f"{case}-{device}.png")
    if case in {"fork", "east"} and device == "desktop":
        copies[case] = store.game_dir(pid), revision
    hud = sorted({round(item["y"], 2) for step in report["steps"] for item in step["observation"]["hud"]
                  if item.get("id") == "hud" and item.get("visible")})
    routes = {name: {key: row[key] for key in ("level_inputs", "value", "progress")} for name, row in trial["routes"].items()}
    campaign = trial["campaign"]
    print(case, device, trial["transfer_signal"], campaign["status"], campaign.get("stopped_at"), routes, flush=True)
    return dict(case=case, device=device, revision=revision, pages=used_playtest_pages(ctx.state),
                transfer=trial["transfer"], signal=trial["transfer_signal"], changes=trial["transfer_changes"],
                campaign={key: value for key, value in campaign.items() if key not in ("frame", "report_url")},
                author_hud_y=hud, routes=routes)


def review_pair(output, copies):
    order = ["east", "fork"]
    random.SystemRandom().shuffle(order)
    for slot, case in zip(("A", "B"), order):
        game, revision = copies[case]
        copy_blind_game(game, output / "review" / slot, revision, case)
    key = [dict(id="pair-001", case="ice-post", repeat=1, candidate_slot=("A", "B")[order.index("fork")])]
    (output / "blind-key.json").write_text(json.dumps(key), "utf-8")
    (output / "votes.json").write_text(json.dumps({"pair-001": {}}), "utf-8")
    if score_blind(output / "blind-key.json", output / "votes.json")["unreviewed"] != 1:
        raise ValueError("缺少真人投票时不能计胜")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=123)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    service = Services.create(output / "home")
    try:
        service.settings.update({"engines": {"browser_path": args.browser}})
        copies = {}
        rows = [await experiment(service, case, device, args.seed, output, copies)
                for case in ("fork", "fork-alt", "east", "lamps", "through") for device in ("desktop", "mobile")]
        for first, second in zip(rows[::2], rows[1::2]):
            if (first["revision"] != second["revision"] or first["signal"] != second["signal"]
                    or first["campaign"] != second["campaign"]):
                raise ValueError("双端版本或结果不一致")
            if first["case"] == "through":
                if first["campaign"]["status"] != "won" or first["campaign"]["route"] != "campaign":
                    raise ValueError("三关均在远岸时，应能用同一走法连续投递")
            elif first["campaign"]["status"] != "unfinished" or first["campaign"]["stopped_at"] != 1:
                raise ValueError("三封信和灯阵都应在第二关停下，不能凭首尾获胜推断全程通用")
        if rows[0]["revision"] != rows[2]["revision"]:
            raise ValueError("不同首关解法必须使用同一游戏版本")
        review_pair(output, copies)
        data = dict(seed=args.seed, pages=sum(row["pages"] for row in rows), results=rows)
        (output / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    finally:
        service.preview.close()


if __name__ == "__main__":
    asyncio.run(main())
