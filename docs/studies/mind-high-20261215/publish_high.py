"""Build the three-way offline comparison using only previously checked games and captures."""
import asyncio
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parent))
from pack import OUT, ROOM, HERE, LIVE, PRIOR, replay, gallery, get_trial, audit
import verify_compare

OLD=HERE.parent/"mind-scene-20261215"
BOARD=OUT/"compare"
FONT="C:/Windows/Fonts/msyhbd.ttc"

NOTES="""<section class="info" id="notes">
<div><div class="eyebrow">01 / 追踪同一座房屋</div><h2>第二站投出 5 封信后，哪座屋子会靠近？</h2>
<p>按 Enter 开始，按 2 补油，再按 1 投递。手机可点屏幕底部按钮。先看信到达时的蓝顶屋，再看原来的远岛和信量怎样来到近处。</p>
<p><a href="switch.gif" target="_blank" rel="noopener">慢放若境 high 的第二站</a>　·　<a href="handoff.png" target="_blank" rel="noopener">查看三个时刻</a></p>
<p>各版实拍都选择 2、1、2、1、2，送达 9 封。画面处于相同的游戏进度，提示文字的动画时点有差异。三份都是原作，手工修订没有参加盲选。</p></div>
<div><div class="eyebrow">02 / 若境两次实测</div><h2>上轮与本轮 high 的用量</h2>
<div class="item"><span>实际请求</span><b>15 → 20</b></div>
<div class="item"><span>起稿 Token</span><b>56,207 → ≥148,174</b></div>
<div class="item"><span>交稿后 Token</span><b>241,064 → 366,301</b></div>
<div class="item"><strong>总 Token</strong><b>297,271 → ≥514,475</b></div>
<p>本轮 20 次请求都指定 high，其中一次中断，没有用量回执。恢复原进度后继续，未重复计入本地回放。上轮没有指定推理强度。</p>
<small>若境本轮也更新了开工提示和连拍。仅一份新作品，不能单独判断推理强度的作用。没有向制作模型提供另外两款作品或手工修改稿。</small></div>
</section>"""


def sheet(panels,filename):
    page=Image.new("RGB",(406*len(panels)+16,924),"#f7f6ee")
    ink=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,22)
    for i,(label,src) in enumerate(panels):
        x=16+406*i
        ink.rounded_rectangle((x,21,x+7,47),3,fill="#0c7a6b" if i==len(panels)-1 else "#42627e")
        ink.text((x+18,34),label,fill="#173449",font=font,anchor="lm")
        with Image.open(src) as im:
            assert im.size==(390,844)
            page.paste(im,(x,64))
    page.save(filename)


def motion():
    def screen(ms):
        return OUT/"screens"/f"390-turn2-{ms}.png"
    sheet([("160 ms  ·  信在途中，已计分",screen(160)),
           ("560 ms  ·  旧屋和气球重叠",screen(560)),
           ("680 ms  ·  两块牌都写着下站",screen(680))],BOARD/"handoff.png")
    frames=[]
    for ms in ["before",*range(0,801,40),820]:
        page=Image.new("RGB",(410,912),"#f7f6ee")
        ink=ImageDraw.Draw(page)
        ink.text((12,27),"若境 high   /   第二站投递",font=ImageFont.truetype(FONT,17),fill="#173449",anchor="lm")
        stamp="操作前" if ms=="before" else f"{ms} ms"
        ink.text((398,27),stamp,font=ImageFont.truetype(FONT,17),fill="#087968",anchor="rm")
        with Image.open(screen(ms)) as im:
            page.paste(im,(10,56))
        frames.append(page)
    contact=Image.new("RGB",(5*123,5*274))
    for i,im in enumerate(frames):
        contact.paste(im.resize((123,274)),((i%5)*123,(i//5)*274))
    colors=contact.quantize(colors=256)
    pics=[im.quantize(palette=colors,dither=Image.Dither.NONE) for im in frames]
    path=BOARD/"switch.gif"
    pics[0].save(path,save_all=True,append_images=pics[1:],duration=[1100]+[120]*20+[60,1500],
                 loop=0,disposal=1,optimize=False)
    with Image.open(path) as data:
        assert data.n_frames==len(pics)
        data.seek(15)
        data.convert("RGB").save(OUT/"preview.png")


def assemble():
    game,g,run=get_trial()
    stats=audit(game,g,run)
    stats["package"]=replay.sha(ROOM/"index.html")
    assert stats==replay.read(OUT/"audit.json")
    records={key:replay.read(OUT/f"{key}.json") for key in ("gallery","layouts","scores","handoff")}
    assert all(r["package"]==stats["package"] for r in records.values())
    assert records["gallery"]["route"]=="21212"
    prev=replay.read(OLD/"new-evidence.json")
    assert prev["revision"]==replay.read(PRIOR/"generation.json")["final_revision"]
    files={}
    def add(name,path,digest):
        assert path.is_file() and not path.is_symlink() and replay.sha(path)==digest
        files[name]=gallery.place(BOARD,name,path.read_bytes())
        assert files[name]==digest
    old=OUT.parent/"gm22/room"
    for arm,origin in (("prior","generated"),("codex","codex")):
        for s in [".html",*(f"-{w}-{i}.png" for w in (390,320,1440) for i in range(4))]:
            add(arm+s,old/(origin+s),prev["files"][origin+s])
    add("generated.html",ROOM/"index.html",stats["package"])
    for w,view in records["gallery"]["views"].items():
        for num,phase in enumerate(["1","2","5","end"]):
            add(f"generated-{w}-{num}.png",OUT/"screens"/f"compare-{w}-{phase}.png",view["files"][phase])
    text=(OLD/"compare.html").read_text(encoding="utf-8")
    a,b=text.index('<section class="info"'),text.index('<footer>')
    text=(text[:a]+NOTES+"\n"+text[b:]).replace("若境本次生成","若境 high").replace(
        "现在投，还是留到下一站？","云邮局 · 换站对照").replace(
        "先盖住操作栏，在前两站之间切换。","先看第 1 站，再切到第 2 站。").replace(
        "看看能否找到下一座岛，再判断哪一站的信更多。","找找原来远处的 5 封信，看看它们跟着哪座房子走。")
    files["index.html"]=gallery.place(BOARD,"index.html",text.encode())
    sheet([("若境上一轮",BOARD/"prior-390-1.png"),("Codex 源码版",BOARD/"codex-390-1.png"),
           ("若境 high",BOARD/"generated-390-1.png")],OUT/"compare.png")
    motion()
    for name in ("handoff.png","switch.gif"):
        files[name]=replay.sha(BOARD/name)
    assert len(files)==42
    return files,records,stats,run,prev


def publish(files,records,stats,run,prev):
    test=replay.read(OUT/"compare.json")
    assert len(test["views"])==36 and test["sha"]==files["index.html"]
    path=OUT/"CloudPost-high.zip"
    with ZipFile(path,"w",ZIP_DEFLATED,compresslevel=7) as z:
        for name,digest in files.items():
            src=BOARD/name
            assert not src.is_symlink() and src.resolve().parent==BOARD.resolve() and replay.sha(src)==digest
            z.write(src,"CloudPost-high/"+name)
    with ZipFile(path) as z:
        assert len(z.namelist())==len(files) and z.testzip() is None
        assert all(sha256(z.read("CloudPost-high/"+k)).hexdigest()==v for k,v in files.items())
    diag=run["tasks"][0]["diagnostics"]["visual_polish"]
    calls=replay.read(LIVE/"calls.json")
    split=stats["submission"]["calls"]
    assert not any(c["actions"] for c in calls[-2:])
    reads=[c for c in calls[split:] if c["actions"] and set(c["actions"])<={"read_file","read_project"}]
    assert reads[:3]==calls[split:split+3]
    assert all(c.get("tokens") for c in calls)
    evidence=dict(original=stats["revision"],package=stats["package"],model=stats["model"],
        effort=stats["effort"],high_requests=stats["high"],receipts=stats["receipts"],
        interrupted=stats["interrupted"],unknown_reserve=stats["unknown_reserve"],complete=False,
        known_tokens=stats["usage"],draft=stats["draft_tokens"],after=sum(c["total"] for c in calls[split:]),
        read_only_after=[c["total"] for c in reads],review=sum(c["total"] for c in calls[-2:]),
        prior=prev["observed"],segments_seconds=stats["segments_seconds"],
        checks=stats["gates"],draft_burst=[x["device"] for x in stats["previews"] if x["burst"]],
        review_scores=diag["before"],polish={k:diag[k] for k in ("status","reason","pages_needed","pages_available")},
        scores=records["scores"]["scores"],rapid_inputs=records["handoff"]["real_time"],
        label_samples_ms={s["width"]:[r["ms"] for r in s["rows"] if r["turn"]==2 and len(r["tags"])==3]
                          for s in records["handoff"]["sampled"]},
        gallery_views=len(test["views"]),zip_sha256=replay.sha(path),files=files)
    assert sum(evidence["known_tokens"].values())==evidence["draft"]+evidence["after"]
    assert sum(evidence["prior"].values())==297271
    replay.save(HERE/"evidence.json",evidence)
    print("Verified",path.name,len(files),"files",path.stat().st_size,"bytes")


async def main():
    results=assemble()
    verify_compare.ROOM=BOARD
    verify_compare.CHECK=OUT
    await verify_compare.main()
    publish(*results)


if __name__=="__main__":
    asyncio.run(main())
