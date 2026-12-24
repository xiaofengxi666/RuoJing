"""Create an offline report from final-version observations only."""
import asyncio
import io
from pathlib import Path
import sys
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from summarize import CASES, OLD, PAST, PREVIOUS, WORK, freeze, read, summary, totals, validate
import json

SCENES = {
    "loom": ("织毯接梭", "实时动作", "active", "主动接梭", (0, 2, 4)),
    "wind": ("云端风闸", "回合策略", "immediate", "放行与充能", (0, 2, 4)),
    "radio": ("山谷译电", "分支叙事", "repair", "联系桥工，修桥", (0, 2, 3)),
    "stamp": ("错版邮票", "已有游戏改版", "revise", "盖章后撤回", (0, 3, 5)),
}
ROUTES = dict(active="主动接梭", idle="静置", immediate="先放行", save="先充能", exhausted="零电放行",
              repair="修桥", halt="停渡", broadcast="播报", silence="静默", revise="撤回", original="原判分")


def put(file, content):
    if file.exists():
        assert file.read_bytes() == content, file
    else:
        file.parent.mkdir(exist_ok=True, parents=True)
        with file.open("xb") as out:
            out.write(content)


def shots(case, device, past):
    _, _, route, _, indices = SCENES[case]
    folder = (OLD if past else WORK) / "audit" / case / "after" / device / route
    photos = read(folder / "observations.json")["screenshots"]
    output = []
    if len(photos) <= indices[-1]:
        indices = (0, max(0, len(photos) - 2), len(photos) - 1)
    for i in indices:
        assert photos[i]["file"] == f"frame-{i:02d}.png"
        label = photos[i]["label"]
        if past:
            src = "../" + PREVIOUS.name + f"/frames/{case}-audit-{device}-{i:02d}.webp"
            with Image.open(HERE / src) as img:
                img.verify()
        else:
            with Image.open(folder / photos[i]["file"]) as img:
                image = img.convert("RGB")
            image.thumbnail((1200, 900), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            image.save(stream, format="WEBP", quality=84, method=5)
            src = f"frames/{case}-{device}-{i:02d}.webp"
            put(HERE / src, stream.getvalue())
        output.append(dict(src=src, label=label))
    return output


def item(case, entry, past):
    routes = entry["audit"]["rows"]
    return dict(ok=entry["verified"], played=entry["first_play"], write=entry["first_write"],
                focus=entry["focus_requests"], used=entry["raw"], calls=entry["calls"],
                verified=entry["phase_used"]["verify"], reviews=len(entry["reviews"]),
                passed=sum(v[2] for v in routes.values()), count=len(routes),
                routes={d: [[ROUTES[k.split("/")[1]], *v] for k,v in routes.items() if k.startswith(d + "/")]
                        for d in ("mobile", "desktop")},
                photos={d: shots(case, d, past) for d in ("mobile", "desktop")})


async def check(plan):
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.playtesting import probe_page
    from verify_pages import ready, set_size
    count = 0
    async with probe_page(plan["browser"], (HERE / "index.html").as_uri()) as cdp:
        await ready(cdp, "document.querySelectorAll('#tabs button').length===4")
        for w,h in ((1400,960), (960,760), (390,844), (320,640)):
            await set_size(cdp, w, h, w < 500)
            for k, name in enumerate(CASES):
                await cdp.evaluate(f"document.querySelectorAll('#tabs button')[{k}].click()")
                for d in (0,1):
                    await cdp.evaluate(f"document.querySelectorAll('#device button')[{d}].click()")
                    for s in (0,1,2):
                        await cdp.evaluate(f"document.querySelectorAll('#stage button')[{s}].click()")
                        await ready(cdp, "document.images.length===2 && [...document.images].every(i=>i.complete&&i.naturalWidth)")
                        assert await cdp.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (w,k,d,s)
                        assert await cdp.evaluate("document.querySelectorAll('button[aria-pressed=true]').length===3")
                        assert await cdp.evaluate("[...document.images].every(i=>i.src===i.parentElement.href)")
                        assert await cdp.evaluate("document.querySelector('h2').textContent") == SCENES[name][0]
                        count += 1
        assert not cdp.errors, cdp.errors[:1]
    print("Verified offline report states", count)


def main():
    plan = validate()
    freeze.WORK = WORK
    sys.path.insert(0, str(WORK / "after/core"))
    import verify
    from analyze import replay
    book = read(HERE / "evidence.json")
    summary(book)
    assert verify.source_hash(WORK / "after") == book["source"] == plan["sources"]["after"]
    games = []
    for key in CASES:
        name, genre, _, scenario, _ = SCENES[key]
        old, new = PAST["samples"][key], book["samples"][key]
        assert replay(key, "after", new["final"], "audit") == new["audit"]
        games.append(dict(title=name, genre=genre, scenario=scenario, arms=[item(key, old, True), item(key, new, False)]))
    data = json.dumps(dict(games=games, totals=[totals(PAST), totals(book)]), ensure_ascii=False, separators=(",", ":"))
    template = (HERE / "page.html.in").read_text("utf8")
    assert template.count("__DATA__") == 1
    put(HERE / "index.html", template.replace("__DATA__", data.replace("<", "\\u003c")).encode("utf8"))
    asyncio.run(check(plan))


if __name__ == "__main__":
    main()
