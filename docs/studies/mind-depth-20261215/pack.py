"""Publish a verified, local-only playable file with sources and visual evidence."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build import OUT, ROOM, ROOT, HERE, generated, replay, gallery

def pack():
    src, record, _=generated()
    game=ROOM/"index.html"
    sha=replay.sha(game)
    name=OUT/"CloudPost-Revision.zip"
    public={}
    for key in ("routes","layout","input","journey"):
        data=replay.read(OUT/(key+".json"))
        assert data["sha"]==sha
        public[key]=data
    assert len(public["layout"]["rows"])==45 and not any(r["issues"] for r in public["layout"]["rows"])
    assert len(public["routes"]["results"])==19
    for folder,doc in [("before",ROOT/".validation/gm22/room/generated.html"),("after",game)]:
        assert replay.read(OUT/folder/"sample.json")["sha"]==replay.sha(doc)
    public["layout"]={"views":45,"windows":[[r["width"],r["height"]] for r in public["layout"]["rows"] if r["phase"]=="play"],
                      "reported_overlaps_or_clips":0}
    public["generated_revision"]=record["final_revision"]
    public["edited_revision"]=replay.source_revision(OUT/"source")
    public["first_play"]=[{k:v for k,v in r.items() if k!="frames"} for r in replay.read(OUT/"first.json")["rows"]]
    public["comparison"]=replay.read(OUT/"observations.json")["rows"]
    assert all(r["revision"]==public["edited_revision" if r["name"]=="edited" else "generated_revision"]
               for r in public["comparison"])
    public["bursts"]=replay.read(OUT/"bursts.json")["rows"]
    public["offline_only"]=True
    raw=(json.dumps(public,ensure_ascii=False,indent=2)+"\n").encode()
    gallery.place(HERE,"evidence.json",raw)
    files={"index.html":game.read_bytes(),"compare.png":(OUT/"compare.png").read_bytes(),
           "switch.gif":(OUT/"switch.gif").read_bytes(),"handoff.png":(OUT/"handoff.png").read_bytes(),
           "evidence.json":raw,"README.txt":(
               "云邮局 · 五岛航线\r\n\r\n解压后直接打开根目录 index.html，可离线玩。\r\n"
               "Enter 开始或重开。1 投递，2 跳过补油。触屏直接点按钮。换站约一秒，按钮恢复后可以继续。\r\n"
               "想看房屋怎么交接，先跳过第一站，再投递第二站。看蓝绿色屋顶的灯塔怎样从远处靠近。\r\n"
               "switch.gif 为两版按游戏帧时间对齐的半速对照。compare.png 为第二站三版实拍，handoff.png 为换站细节。\r\n"
               "这是在若境存档基础上直接改写的独立版本。source 为开发源码，使用 ES 模块和若境运行库。\r\n"
               "无需运行开发环境，离线入口在本包根目录。").encode("utf-8-sig")}
    for p in (OUT/"source").rglob("*"):
        if not p.is_file():
            continue
        rel=p.relative_to(OUT/"source")
        assert p.read_bytes()==((src if rel.parts[0]=="vendor" else HERE/"game")/rel).read_bytes()
        files["source/"+rel.as_posix()]=p.read_bytes()
    assert all(not gallery.PRIVATE.search(data) for k,data in files.items() if not k.endswith((".gif",".png")))
    with ZipFile(name,"w",compression=ZIP_DEFLATED,compresslevel=7) as z:
        for k,v in files.items():
            z.writestr(k,v)
    with ZipFile(name) as z:
        assert z.testzip() is None and set(z.namelist())==set(files)
        assert all(z.read(k)==v for k,v in files.items())
    print(len(files),"files",name.stat().st_size,"bytes",sha,flush=True)
if __name__=="__main__":
    pack()
