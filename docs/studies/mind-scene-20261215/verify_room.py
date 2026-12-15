"""Check the packaged report, its full-size images, links and covered controls in offline Edge."""
import asyncio
import base64
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import HERE, ROOM, OUT, replay
from smoke import ready
from ruojing.playtesting import probe_page


def verify_package():
    files = replay.read(HERE / "evidence.json")["archive_contents"]
    with ZipFile(OUT / "SceneLab.zip") as archive:
        assert len(files) == len(archive.namelist()) == 35
        for name, digest in files.items():
            assert sha256(archive.read("SceneLab/" + name)).hexdigest() == digest == replay.sha(ROOM/name)
    assert (HERE/"room.html").read_bytes() == (ROOM/"index.html").read_bytes()
    return len(files)


async def loaded(js):
    for _ in range(90):
        if await js("Array.from(document.images).every(i=>i.complete && i.naturalWidth>0)"):
            break
        await asyncio.sleep(.04)
    else:
        raise AssertionError("image unavailable")
    assert await js("document.documentElement.scrollWidth<=innerWidth")
    assert await js("Array.from(document.images).every(i=>i.parentElement.href===i.src)")


async def check():
    out = dict(files=verify_package(), board=[], examples=[])
    async with probe_page(str(replay.DEFAULT_BROWSER), (ROOM/"index.html").as_uri(), local_only=True) as cdp:
        await ready(cdp)
        js = cdp.evaluate

        async def click(group, i):
            await js(f"document.querySelectorAll('#{group} button')[{i}].click();true")
            assert await js(f"document.querySelectorAll('#{group} button')[{i}].ariaPressed") == "true"

        async def mask(show):
            if await js("document.getElementById('mask').ariaPressed==='true'") != show:
                await js("document.getElementById('mask').click();true")
            assert await js("document.getElementById('board').classList.contains('hidden')") == show
            assert await js("document.getElementById('mask').innerText") == ("显示操作栏" if show else "盖住操作栏")
            assert await js("""Array.from(document.querySelectorAll('.photo')).every(el=>{
                const after=getComputedStyle(el,'::after');
                return after.content.includes('操作区已盖住') && Math.abs(parseFloat(after.height)-el.clientHeight/4)<1;
            })""") == show
            if show:
                assert await js("!/[0-9]/.test(document.getElementById('answer').innerText+document.getElementById('tip').innerText)")

        assert await js("Array.from(document.querySelectorAll('.play'),el=>el.getAttribute('href'))") == [
            "original.html", "scene.html"]
        for w, h in [(1440,900),(390,844),(320,568)]:
            await cdp.send("Emulation.setDeviceMetricsOverride",
                           dict(width=w, height=h, deviceScaleFactor=1, mobile=False))
            await js("scrollTo(0,0);true")
            for n, width in enumerate((1440,390,320)):
                await click("size",n)
                for phase in range(4):
                    await click("phase",phase)
                    await loaded(js)
                    assert await js("Array.from(document.querySelectorAll('.photo img'),x=>[x.getAttribute('src'),x.naturalWidth])") == [
                        [f"{arm}-{width}-{phase}.png",width] for arm in ("original","scene")]
                    assert await js("document.getElementById('mask').disabled") == (phase==3)
                    assert await js("!!document.getElementById('question').innerText")
                    if phase == 3:
                        assert await js("document.getElementById('mask').ariaPressed") == "false"
                    else:
                        await mask(True)
                    if phase==1 and width==320:
                        await js("scrollTo(0,0);true")
                        data = await cdp.send("Page.captureScreenshot",{"format":"png"})
                        (OUT / f"report-{w}.png").write_bytes(base64.b64decode(data["data"]))
                    if phase!=2:
                        await mask(False)
                    out["board"].append([w,width,phase])
            for i, key in enumerate(("cloud","fern","ferry","keys")):
                await click("game",i)
                await loaded(js)
                assert await js("Array.from(document.querySelectorAll('.example img'),x=>[x.getAttribute('src'),x.naturalWidth])") == [
                    [f"{arm}-{key}.png",390] for arm in ("codex","prior")]
                assert await js("!!document.getElementById('where').innerText")
                out["examples"].append([w,key])
        assert not cdp.errors, cdp.errors[:3]
    out["report_sha256"] = replay.sha(ROOM / "index.html")
    replay.save(OUT / "report-checks.json",out)
    print("OK",out["files"],"files,",len(out["board"]),"views,",len(out["examples"]),"archived comparisons")


if __name__ == "__main__":
    asyncio.run(check())
