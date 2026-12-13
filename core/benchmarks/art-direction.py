"""Offline scripted maker and reviewer, real Edge input on independent Ice Post copies."""
import argparse
import asyncio
import json
import random
import runpy
import shutil
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.game_production import RUBRIC
from ruojing.llm import ChatResult, ToolCall
from ruojing.quality_blind_review import copy_blind_game, score_blind
from ruojing.runtime.agent import Agent
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.evolution import record_agent_champion_checkpoint
from ruojing.runtime.native_images import REFS_KEY
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services
from ruojing.storage import content_revision, safe_join
from ruojing.template_catalog import write_game
from ruojing.tools.playtest import used_playtest_pages, verify_playtest_files


MAIL_ROUTE = runpy.run_path(str(Path(__file__).with_name("level-transfer.py")))["mail_route"]
PROMPT = "制作一款三关冰湖送信解谜游戏。让玩家看清冰面是能穿过还是会刹停。"
MARK = '''<g id="flat" stroke-linejoin="round" stroke-linecap="round">
        <path d="M-67 1 -44-15H42L67 1 44 16H-43Z" fill="#16465f" stroke="#b5f5f4" stroke-width="3"/>
        <path d="M-54 0 -37-10H41L55 0 36 10H-41Z" fill="#4798ac"/>
        <path d="M-23-7 -37 0 -23 7M23-7 37 0 23 7M-14 0H14" fill="none" stroke="#f7ffff" stroke-width="5"/>
        <path d="M43-27 46-17 56-14 46-11 43-1 40-11 30-14 40-17Z" fill="#fff8c5"/>
      </g>'''
REGIONS = {"mobile": (.278, .465, .216, .078), "desktop": (.37, .51, .134, .116)}


class Script:
    def __init__(self, device, seed, case="marker"):
        self.device = device
        self.case = case
        self.reviews = 0
        self.cards = []
        self.route = MAIL_ROUTE(device, seed, "fork")
        self.route.steps[1].purpose = "core"
        self.route.steps[1].capture = True

    def review(self, content):
        if not any(item.get("type") == "image_url" for item in content):
            raise ValueError("评审未收到实机图")
        scores = {key: dict(score=2, frame="frame-02.png", reason="固定的对照量表，非真人判断") for key in RUBRIC}
        if self.reviews == 0:
            scores["readability"].update(score=1, reason="硬冰细线和背景滑痕相近",
                region=dict(zip(("x", "y", "width", "height"), REGIONS[self.device])))
        self.reviews += 1
        return ChatResult(content=json.dumps(dict(observations="脚本量表", limitations="不验证真实视觉偏好",
                                                  production_rubric=scores), ensure_ascii=False))

    async def chat(self, messages, tools=None, **kwargs):
        if not tools:
            return self.review(messages[-1]["content"])
        done = [item["content"] for item in messages if item["role"] == "tool"]
        step = len(done)

        def call(tool_name, **args):
            return ChatResult(content="", tool_calls=[ToolCall(id=f"call_{step}", name=tool_name, arguments=json.dumps(args))])

        if step in (0, 4):
            return call("play_game", **self.route.model_dump())
        if step in (1, 5):
            return call("review_playtest", evidence_id=json.loads(done[-1])["id"], focus="硬冰标记与浮雪的区别")
        if step in (2, 6):
            card = json.loads(done[-1]).get("art_direction") or {}
            self.cards.append(card)
            if step == 6:
                return ChatResult(content="已复评原路线")
            if card.get("aspect") != "readability" or card.get("step") != 1:
                return ChatResult(content="未收到冰面局部线索，不改工程")
            return call("read_file", path="index.html")
        if step == 3:
            original = Path(__file__).with_name("ice-post").joinpath("index.html").read_text("utf-8")
            if self.case == "hud":
                return call("edit_file", path="index.html", edits=[dict(old="#stop { color:#a83e2b }",
                            new="#stop { color:#174380; text-decoration: underline }")])
            old = next(line.strip() for line in original.splitlines() if '<g id="flat"' in line)
            return call("edit_file", path="index.html", edits=[dict(old=old, new=MARK)])
        raise ValueError(done[-1][:300])


def patch_stats(store, pid, old, new, device):
    crops = []
    left, top, width, height = REGIONS[device]
    for report in (old, new):
        path = safe_join(store.project_dir(pid), f"runtime/playtests/{report['id']}/frame-02.png")
        with Image.open(path) as image:
            crops.append(image.convert("L").crop((int(left * image.width), int(top * image.height),
                          int((left + width) * image.width), int((top + height) * image.height))))
    diff = ImageChops.difference(*crops)
    return dict(region_px=crops[0].width * crops[0].height, gray_delta_ge_32=sum(diff.histogram()[32:]))


def reading_card(store, pid, report, target):
    frames = [next(shot for shot in report["screenshots"] if shot["step_index"] == index) for index in (0, 1)]
    box = frames[0]["runtime"]["scene_region"]
    if not box or frames[1]["runtime"]["scene_region"] != box:
        raise ValueError("需要位置固定的实机场景")
    width, height = box[2] - box[0], box[3] - box[1]
    sheet = Image.new("RGB", (width, height * 2 + 10), "#fff4db")
    for index, frame in enumerate(frames):
        path = safe_join(store.project_dir(pid), f"runtime/playtests/{report['id']}/{frame['file']}")
        with Image.open(path) as image:
            sheet.paste(image.crop(box), (0, index * (height + 10)))
    sheet.save(target)
    return report["steps"][2]["observation"]["state"]["position"]


def blind_pack(output, slot):
    identity = "pair-001"
    key = [dict(id=identity, case="ice-art", repeat=1, candidate_slot=slot)]
    (output / "blind-key.json").write_text(json.dumps(key), "utf-8")
    (output / "votes.json").write_text(json.dumps({identity: {}}), "utf-8")
    if score_blind(output / "blind-key.json", output / "votes.json")["unreviewed"] != 1:
        raise ValueError("空白投票不应计胜")
    with zipfile.ZipFile(output / "ice-art-blind.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for side in ("A", "B"):
            for name in ("index.html", "post.js", "desktop.png", "mobile.png"):
                path = output / "review" / side / name
                archive.writestr(f"{side}/{name}", path.read_bytes())


async def experiment(service, output, device, seed, case, order):
    script = Script(device, seed, case)
    service.model = script
    store = service.storage
    project = store.create_project("冰湖标记对照", "web", "2d")
    pid = project["id"]
    files = {name: Path(__file__).with_name("ice-post").joinpath(name).read_bytes() for name in ("index.html", "post.js")}
    write_game(store.game_dir(pid), files)
    run = dict(id="run_ice_art", mode="agent", acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
               game_production=dict(gates=["visual"], silent=True, mode="agent", playtest_polish=True))
    ctx = ToolContext(service, pid, run_id=run["id"], task_id="task_ice_art", role="web_engineer",
                      state=dict(acceptance=run["acceptance"], game_production=run["game_production"], single_agent=True))

    def checkpoint(trigger, info):
        record_agent_champion_checkpoint(run, store, pid, label=trigger, round_no=info["step"], state=ctx.state)
        if case == "cost" and trigger == "review_playtest" and script.reviews == 1:
            source = store.read_game_file(pid, "post.js")
            old = "hard = !hard;\n    moves++;"
            if source.count(old) != 1:
                raise ValueError("反例修改点不唯一")
            store.write_game_file(pid, "post.js", source.replace(old, "hard = !hard;\n    moves += 2;"))

    ctx.checkpoint_champion = checkpoint
    agent = Agent(service.roles[ctx.role], script, registry, ctx, system="一次实机美术对照，保持原路线与原规则。")
    result = await agent.run(PROMPT)
    if result.status != "completed" or len(script.cards) != 2:
        raise ValueError((result.status, result.text, script.cards))
    reports = [verify_playtest_files(store, pid, entry) for entry in ctx.state["playtests"].values()]
    old, new = reports
    champion = run["champion"]
    final = champion["checkpoints"][-1]
    expected = {"cost": "changed", "marker": "preferred", "hud": "unverified"}[case]
    if (not all(row["ok"] for row in reports) or final["art_comparison"]["status"] != expected
            or script.cards[-1]["status"] != expected or final["promoted"] != (case == "marker")
            or champion["best_revision"] != (new if case == "marker" else old)["revision"]):
        raise ValueError((script.cards, final))
    if case == "marker":
        refs = [ref for message in agent._history for ref in message.get(REFS_KEY, []) if "-art-native" in ref["path"]]
        if len(refs) != 2 or store.read_game_bytes_snapshot(pid, "post.js")[0] != files["post.js"]:
            raise ValueError("应有两张观察图，且规则文件不变")
        for label, ref in zip(("input", "revision"), refs):
            path = safe_join(store.project_dir(pid), ref["path"])
            if content_revision(path.read_bytes()) != ref["sha256"]:
                raise ValueError("拼图哈希不符")
            shutil.copyfile(path, output / f"{device}-{label}.png")
        for slot, report, game in zip(order, reports, (Path(__file__).with_name("ice-post"), store.game_dir(pid))):
            folder = output / "review" / slot
            if device == "desktop":
                copy_blind_game(game, folder, report["revision"], "冰湖邮路")
            if reading_card(store, pid, report, folder / f"{device}.png") != 3:
                raise ValueError("读图题的实际落点不是第三间小屋")
    row = dict(device=device, case=case, pages=used_playtest_pages(ctx.state),
               revisions=[report["revision"] for report in reports], scripted_reviews=script.reviews,
               passed_checks=[sum(check["passed"] for check in report["checks"]) for report in reports],
               wait_moves=[report["steps"][1]["observation"]["state"]["moves"] for report in reports],
               trace=new["polish"]["comparison"]["status"], art=final["art_comparison"], promoted=final["promoted"],
               **patch_stats(store, pid, old, new, device))
    print(device, case, row["trace"], row["art"]["status"], flush=True)
    return row


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    service = Services.create(output / "home", model=Script("desktop", 123))
    try:
        service.settings.update({"engines": {"browser_path": args.browser}, "agent": {"native_image_input": True},
            "llm": {"model": "art-script", "model_limits": [dict(pattern="art-script", vision=True, context_window=200000, max_output=8192)]}})
        order = ["A", "B"]
        random.SystemRandom().shuffle(order)
        rows = [await experiment(service, output, device, 123, case, order)
                for case in ("marker", "cost", "hud") for device in ("desktop", "mobile")]
        if any(first["revisions"] != second["revisions"] for first, second in zip(rows[::2], rows[1::2])):
            raise ValueError("两种设备上的工程版本不一致")
        blind_pack(output, order[1])
        data = dict(seed=123, external_model_calls=0, human_votes=0, scripted_scores=[9, 10], results=rows)
        (output / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    finally:
        service.preview.close()


if __name__ == "__main__":
    asyncio.run(main())
