"""Compare original browser renders at matching game frame times. No generated in-betweens."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from frames import size, key, shot
from build import ROOT, OUT, ROOM, probe_page, replay, ready
from PIL import Image, ImageDraw, ImageFont

source = ROOT/".validation/gm22/room/generated.html"
edited = ROOM/"index.html"
font_file = "C:/Windows/Fonts/msyhbd.ttc"

async def capture(doc, folder):
    (OUT/folder).mkdir(exist_ok=True,parents=True)
    async with probe_page(str(replay.DEFAULT_BROWSER),doc.as_uri(),local_only=True) as cdp:
        await size(cdp,390,844)
        await ready(cdp)
        assert await cdp.evaluate("window.__ruojingReady")
        js=cdp.evaluate
        await js("""window.queue=[];window.requestAnimationFrame=fn=>window.queue.push(fn);
            window.tick=ms=>{window.queue.splice(0).forEach(fn=>fn(ms));
              document.getAnimations().forEach(a=>{a.pause();a.currentTime=ms});
              return window.queue.length};true""")
        await asyncio.sleep(.14)
        assert await js("tick(3000)")>0
        await key(cdp,"Enter")
        await js("tick(3100)")
        await shot(cdp,f"{folder}/open.png")
        for lap,digit in enumerate("21"):
            await key(cdp,digit)
            for ms in range(0,1201,50):
                await js(f"tick({3100+1500*lap+ms})")
                await shot(cdp,f"{folder}/{lap}-{ms}.png")
            assert await js("window.__ruojingInspect().completed")==lap+1
            await js(f"tick({3100+1500*(lap+1)})")
        assert not cdp.errors and not cdp.blocked
    (OUT/folder/"stamp.txt").write_text(replay.sha(doc),"ascii")
    print("captured",folder,flush=True)

def sheet(panels):
    font=ImageFont.truetype(font_file,21)
    page=Image.new("RGB",(len(panels)*406+16,924),"#f8f5ea")
    draw=ImageDraw.Draw(page)
    for i,(name,img) in enumerate(panels):
        x=16+406*i
        draw.rounded_rectangle((x,21,x+8,46),4,fill="#087968" if i==len(panels)-1 else "#345973")
        draw.text((x+19,17),name,font=font,fill="#193651")
        with Image.open(img) as screen:
            assert screen.size==(390,844)
            page.paste(screen,(x,64))
    return page

def compose():
    before,after=OUT/"raw-old",OUT/"raw-new"
    assert (before/"stamp.txt").read_text()==replay.sha(source)
    assert (after/"stamp.txt").read_text()==replay.sha(edited)
    sheet([("若境原稿",before/"0-1200.png"),
           ("存档 Codex 源码版",ROOT/".validation/gm22/room/codex-390-1.png"),
           ("本次源码修订",after/"0-1200.png")]).save(OUT/"compare.png")
    sheet([("原稿  ·  投递后 150 毫秒",before/"1-150.png"),
           ("修订  ·  信仍飞向蓝绿顶邮局",after/"1-150.png"),
           ("修订  ·  紫顶风车靠近",after/"1-850.png")]).save(OUT/"handoff.png")
    images,durations=[],[]
    def add(name,subtitle,ms):
        pair=sheet([("原稿",before/name),("源码修订",after/name)])
        draw=ImageDraw.Draw(pair)
        for x in [392,798]:
            draw.text((x,34),subtitle,anchor="rm",font=ImageFont.truetype(font_file,17),fill="#386177")
        images.append(pair.resize((662,739),Image.Resampling.LANCZOS))
        durations.append(ms)
    add("open.png","第一站",1050)
    for lap,op in enumerate(["跳过 1 封","投递 5 封"]):
        for ms in range(0,1201,50):
            add(f"{lap}-{ms}.png",f"{op}   ·   {ms} ms",100 if ms<1200 else 1350)
    # A single palette avoids changes to static skies across frames.
    contact=Image.new("RGB",(166*5,185*11))
    for i,img in enumerate(images):
        contact.paste(img.resize((166,185)),(i%5*166,i//5*185))
    palette=contact.quantize(colors=256)
    frames=[img.quantize(palette=palette,dither=Image.Dither.NONE) for img in images]
    path=OUT/"switch.gif"
    frames[0].save(path,save_all=True,append_images=frames[1:],loop=0,duration=durations,disposal=1,optimize=False)
    with Image.open(path) as check:
        assert check.n_frames==len(images)
        check.seek(29)
        check.convert("RGB").save(OUT/"gif-monitor.png")
    print("GIF",len(images),path.stat().st_size,flush=True)

async def main():
    if "--compose" not in sys.argv:
        await capture(source,"raw-old")
        await capture(edited,"raw-new")
    compose()

if __name__=="__main__":
    asyncio.run(main())
