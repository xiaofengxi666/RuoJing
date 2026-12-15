"""Bundle the three original games, plus their measured frames. Never package local projects or conversations."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED
from hashlib import sha256

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parent))
from validate_new import ROOT, DATA, ROOM, CHECK, generated, gallery, replay
from demo import CHECK as OLD, HERE, OUT as STUDY
from publish import LABELS


def comparison(width):
    w,h={390:(390,844),1440:(700,438)}[width]
    arms=[("prior","若境上一轮"),("codex","Codex 源码版"),("generated","若境本次生成")]
    if width==1440:
        arms=[arms[0],arms[2]]
    mosaic=Image.new("RGB",((w+16)*len(arms)+16,h+84),"#f6f5ec")
    draw=ImageDraw.Draw(mosaic)
    font=ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc",23)
    for i,(arm,caption) in enumerate(arms):
        x=16+(w+16)*i
        draw.rounded_rectangle((x,22,x+8,47),3,fill="#107963" if arm=="generated" else "#486280")
        draw.text((x+18,34),caption,font=font,fill="#18384b",anchor="lm")
        with Image.open(ROOM/f"{arm}-{width}-1.png") as image:
            mosaic.paste(image.convert("RGB").resize((w,h),Image.Resampling.LANCZOS),(x,68))
    mosaic.save(DATA/f"compare-{width}.png",optimize=True)


def main():
    game,record,run=generated()
    checks=replay.read(CHECK/"results.json")
    costs=replay.read(CHECK/"cost.json")
    offline=replay.read(CHECK/"offline.json")
    assert checks["revision"]==record["final_revision"]==costs["revision"]
    assert len(checks["rows"])==6 and all(r["passed"] for r in checks["rows"])
    assert len(offline["scores"])==19 and offline["sha"]==replay.sha(ROOM/"generated.html")
    files={"generated.html":offline["sha"]}
    preview=run["tasks"][0]["diagnostics"]["mind_draft"]["previews"][1]
    entry=game.parent/"runtime/playtests"/preview["id"]
    report=replay.read(entry/"report.json")
    assert preview["device"]=="mobile" and preview["revision"]==report["revision"] and report["ok"]
    def photo(frame,folder,name):
        file=folder/frame["file"]
        assert file.resolve().parent==folder.resolve() and replay.sha(file)==frame["sha256"]
        files[name]=gallery.place(ROOM,name,file.read_bytes())
    photo(next(s for s in report["screenshots"] if s["step_index"]==0),entry,"first.png")
    sources={}
    for arm,base in (("prior",OLD/"new"),("codex",OLD/"codex"),("generated",CHECK)):
        if arm!="generated":
            manifest=replay.read(base/"manifest.json")
            file=OLD.parent/"room/games"/("new.html" if arm=="prior" else "codex.html")
            assert replay.sha(file)==manifest["package"]
            files[arm+".html"]=gallery.place(ROOM,arm+".html",file.read_bytes())
            sources[arm]=manifest["revision"]
        else:
            sources[arm]=record["final_revision"]
        for w in (390,320,1440):
            row,location=replay.evidence_for(base/"proof"/f"{w}-0")
            assert row["passed"] and row["revision"]==sources[arm]
            assert row["scenario"]==replay.plan("cloud",0,w).model_dump(mode="json",exclude_none=True)
            replay.measured_report(row,location)
            for index,label in enumerate(LABELS):
                frame=row["attempts"][row["measured"]]["frames"][label]
                photo(frame,location/str(row["measured"]),f"{arm}-{w}-{index}.png")
    files["index.html"]=gallery.place(ROOM,"index.html",(HERE/"compare.html").read_bytes())
    for w in (390,1440):
        comparison(w)
    package=DATA/"CloudPost.zip"
    with ZipFile(package,"w",ZIP_DEFLATED,compresslevel=7) as z:
        for name in files:
            assert not (ROOM/name).is_symlink() and (ROOM/name).resolve().parent==ROOM.resolve()
            z.write(ROOM/name,"CloudPost/"+name)
    with ZipFile(package) as z:
        assert z.testzip() is None and len(z.namelist())==len(files)==41
        assert all(sha256(z.read("CloudPost/"+name)).hexdigest()==digest for name,digest in files.items())
    evidence=dict(**costs,versions=sources,first_revision=preview["revision"],files=files,zip_sha=replay.sha(package),
                  selfplay=checks["rows"],scores=offline["scores"],diagnosis=replay.read(STUDY/"diagnosis.json"),
                  flash=replay.read(CHECK/"controls.json"),sprite=replay.read(CHECK/"sprite.json"))
    replay.save(HERE/"new-evidence.json",evidence)
    print("packaged",len(files),"verified files",package.stat().st_size,"bytes")


if __name__=="__main__":
    main()
