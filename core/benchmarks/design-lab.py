"""Verify an offline, non-voting download and publish only public pilot artifacts."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.benchmark_snapshot import ROOT, file_hash
from ruojing.design_lab import load_generation
from ruojing.design_trial import Ballot, FULL, PROBE, TEMPLATE, comparison_step, flip, puzzle, render, verified_studies
from ruojing.player_strategies import hint_steps, read_first_screen
from ruojing.playtest_assets import read_json
from ruojing.playtesting import PlayStep, perform, probe_page, settle_controls
from ruojing.storage import _write_json


async def press(cdp, target, action="click"):
    options = dict(key=target) if action == "key" else dict(selector="#" + target)
    if await perform(cdp, PlayStep(action=action, label=target, duration_ms=150, **options)):
        raise ValueError("离线操作失败：" + target)


async def check_practice(cdp, expected):
    if not await settle_controls(cdp):
        raise ValueError("练习按钮未稳定")
    result = await cdp.evaluate("""(() => {
        const grid = [...document.querySelectorAll('#practice button')];
        const visible = grid.reduce((bits, tile, index) =>
            bits | (Number(tile.getAttribute('aria-pressed') === 'true') << index), 0);
        const controls = [...grid, document.querySelector('#rules').open ? document.querySelector('#resume') : document.querySelector('#start')];
        const invalid = controls.flatMap(tile => {
            const rect = tile.getBoundingClientRect();
            if (rect.width >= 44 && rect.height >= 44 && rect.left >= 0 && rect.top >= 0 &&
                rect.right <= innerWidth && rect.bottom <= innerHeight) return [];
            return [[tile.id, rect.left, rect.top, rect.width, rect.height]];
        });
        return [grid.length, invalid, visible, window.__ruojingInspect().practice];
    })()""")
    if result != [9, [], expected, expected]:
        raise ValueError(f"练习画面或触控布局不符：{result}")


async def onboarding(cdp, game):
    await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=320, height=568, deviceScaleFactor=1, mobile=True))
    await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=True))
    opening = flip(game.rule, FULL, 5)
    await check_practice(cdp, opening)
    cues = hint_steps(await read_first_screen(cdp), "mobile")
    if len(cues) != 1 or await perform(cdp, cues[0]):
        raise ValueError("窄屏无法仅凭可见提示操作")
    await check_practice(cdp, FULL)
    await press(cdp, "try5", "touch")
    await check_practice(cdp, opening)
    await press(cdp, "try1", "touch")
    await check_practice(cdp, flip(game.rule, opening, 1))
    await press(cdp, "practiceReset", "touch")
    await check_practice(cdp, opening)
    await press(cdp, "start", "touch")
    await press(cdp, "cell5", "touch")
    before = await cdp.evaluate("window.__ruojingInspect()")
    if before["bits"] != flip(game.rule, puzzle(game, 0, 0)[0], 5) or before["phase"] != "playing":
        raise ValueError("练习污染了正式棋盘")
    await press(cdp, "help", "touch")
    await check_practice(cdp, opening)
    await press(cdp, "try1", "touch")
    await check_practice(cdp, flip(game.rule, opening, 1))
    await press(cdp, "resume", "touch")
    if await cdp.evaluate("window.__ruojingInspect()") != before:
        raise ValueError("关闭规则时改变了正式进度")
    await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=False))
    await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=1280, height=850, deviceScaleFactor=1, mobile=False))
    await press(cdp, "help")
    await check_practice(cdp, opening)
    await press(cdp, "Space", "key")
    await check_practice(cdp, FULL)
    await press(cdp, "Escape", "key")
    if await cdp.evaluate("[window.__ruojingInspect(),document.activeElement.id]") != [before, "help"]:
        raise ValueError("键盘退出规则后没有恢复进度和焦点")


async def check_feedback(browser, offline, game):
    async with asyncio.timeout(30), probe_page(browser, offline.as_uri(), local_only=True) as cdp:
        while not await cdp.evaluate("typeof window.__ruojingInspect === 'function'"):
            await asyncio.sleep(.1)
        await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=390, height=844, deviceScaleFactor=1, mobile=False))
        await cdp.send("Emulation.setEmulatedMedia", dict(features=[dict(name="prefers-reduced-motion", value="no-preference")]))
        await press(cdp, "start")
        point = await cdp.evaluate("""(() => {
            const rect = document.querySelector('#cell5').getBoundingClientRect();
            return {x:rect.left + rect.width/2, y:rect.top + rect.height/2};
        })()""")
        initial, solution = puzzle(game, 0, 0)
        for beat, bits in [("hit", flip(game.rule, initial, 5)), ("tap", initial)]:
            await cdp.send("Input.dispatchMouseEvent", dict(type="mousePressed", button="left", clickCount=1, **point))
            if beat == "hit" and not await cdp.evaluate("""(() => {
                const tile = document.querySelector('#cell5');
                return tile.matches(':active') && getComputedStyle(tile).transform === 'none' &&
                    getComputedStyle(tile).boxShadow.includes('inset');
            })()"""):
                raise ValueError("按下未获得即时回应")
            await cdp.send("Input.dispatchMouseEvent", dict(type="mouseReleased", button="left", clickCount=1, **point))
            outcome = await cdp.evaluate("""[document.querySelector('#board').dataset.beat,window.__ruojingInspect().bits,
                document.querySelectorAll('#board .flash').length,document.querySelector('#board .origin')?.id]""")
            if outcome != [beat, bits, 5, "cell5"]:
                raise ValueError(f"连按反馈、联动数或规则状态不符：{outcome}")
        await cdp.send("Emulation.setEmulatedMedia", dict(features=[dict(name="prefers-reduced-motion", value="reduce")]))
        await press(cdp, f"cell{solution[0]}")
        result = await cdp.evaluate("""[document.querySelector('#board').dataset.beat,window.__ruojingInspect().bits,
            document.querySelector('#board').getAnimations({subtree:true}).length,document.activeElement.id]""")
        if result != ["finish", FULL, 0, "next"] or cdp.blocked or cdp.errors:
            raise ValueError(f"减少动态效果下过关结果、反馈或焦点不符：{result}")
        return dict(pressed=True, beats=["hit", "tap", "finish"], rapid_pair_restored=True,
                    reduced_motion_finish=True, linked_tiles=5, focus="next")


async def download(browser, page, study, game):
    with TemporaryDirectory(prefix="rj-vote-") as temp:
        folder = Path(temp)
        offline = folder / "index.html"
        offline.write_bytes(page)
        feedback = await check_feedback(browser, offline, game)
        async with asyncio.timeout(60), probe_page(browser, offline.as_uri(), local_only=True) as cdp:
            while not await cdp.evaluate("typeof window.__ruojingInspect === 'function'"):
                await asyncio.sleep(.1)
            version = await cdp.send("Browser.getVersion", session=False)
            await cdp.send("Browser.setDownloadBehavior", dict(behavior="allow", downloadPath=temp), session=False)
            await onboarding(cdp, game)
            for target in ("skip", "cell5", "help", "try5", "resume", "skip", "clarity-B", "feel-A", "art-tie", "again-A",
                           "seal", "edit", "again-B", "seal", "download"):
                await press(cdp, target)
            saved = folder / f"reply-{PROBE[:12]}.json"
            while not saved.is_file():
                await asyncio.sleep(.1)
            ballot = Ballot.model_validate(read_json(saved))
            if (ballot.study != study or ballot.ticket != PROBE or ballot.traces != [[[5]], [[5]]]
                    or ballot.answers.model_dump() != dict(clarity="B", feel="A", art="tie", again="B")
                    or cdp.blocked or cdp.errors):
                raise ValueError("下载答卷与回放不一致或有异常请求")
            return dict(product=version["product"], offline_download=True, edited=True, eligible=False, feedback=feedback,
                        practice=dict(touch="320x568", min_target=44, keyboard_return=True, progress_preserved=True,
                                      practice_in_ballot=False))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser", required=True)
    args = parser.parse_args()
    root, output = args.trial, args.output
    generation, _ = load_generation(root / "generation.json")
    trial = read_json(root / "trial.json")
    studies = list(verified_studies(root))
    template = (ROOT / TEMPLATE).read_text("utf-8")
    if template != (root / "source" / TEMPLATE).read_text("utf-8"):
        raise ValueError("只允许在本机可信模板上验证下载")
    record = dict(source=trial["source_snapshot"]["sha256"], protocol=trial["protocol"], games=[], player_ballots_included=0)
    sheet = Image.new("RGB", (4 * 390, 844))
    guide = Image.new("RGB", (4 * 390, 844))
    for index, (study, game, axis, tickets) in enumerate(studies):
        page = render(template, game, axis, study, PROBE, "A")
        checked = await download(args.browser, page, study, game)
        runs = trial["studies"][index]["runs"]
        first_frame = comparison_step(runs["mobile-A"], axis)
        record["games"].append(dict(title=game.title, invitations=len(tickets), download=checked,
            runs={name: dict(checks=row["checks"], trace=row["trace"], report_sha256=row["report"],
                             first_frame_sha256=row["frames"][first_frame], practice=row["practice"]) for name, row in runs.items()}))
        if evolution := trial["studies"][index].get("evolution"):
            record["games"][index]["evolution"] = evolution
        for column, order in enumerate(("B", "A")):
            keys = sorted(runs[f"mobile-{order}"]["frames"], key=int)
            filename = f"frame-{keys.index(first_frame):02}.png"
            with Image.open(root / f"game-{index + 1}" / f"mobile-{order}" / filename) as frame:
                if frame.size != (390, 844):
                    raise ValueError("不是预期的手机视口")
                sheet.paste(frame, (390 * (2 * index + column), 0))
            with Image.open(root / f"game-{index + 1}" / "practice-mobile-A" / f"frame-{column:02}.png") as frame:
                if frame.size != (390, 844):
                    raise ValueError("练习截图不是预期的手机视口")
                guide.paste(frame, (390 * (2 * index + column), 0))
    output.mkdir(parents=True, exist_ok=False)
    for index, (study, game, axis, _) in enumerate(studies):
        destination = output / f"demo-{index + 1}.html"
        destination.write_bytes(render(template, game, axis, study, "", "A"))
        record["games"][index]["demo_sha256"] = file_hash(destination)
    fields = ("version", "axis", "mode", "status", "prompt_sha256", "model_sha256", "request_limit", "output_limit",
              "timeout", "games_sha256", "games", "requests", "responses", "attempts", "tokens", "elapsed_ms")
    _write_json(output / "generation.json", {key: generation[key] for key in fields})
    sheet.save(output / "paired.png")
    guide.save(output / "onboarding.png")
    _write_json(output / "summary.json", record)
    print(json.dumps(dict(games=len(studies), checks=sum(run["checks"] for row in record["games"] for run in row["runs"].values()),
                          offline_downloads=len(record["games"]), player_ballots_included=0)))


if __name__ == "__main__":
    asyncio.run(main())
