"""Use only previously verified game archives and read-only screenshots."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import prepare, HERE, ROOM, OUT, ROOT, CHECK, artifact, gallery, replay

LABELS=["start","play-0-0","play-0-3","result-0"]


def photo(folder, revision, label, width, name):
    row, location=replay.evidence_for(folder / f"{width}-0")
    assert row["revision"]==revision and row["passed"]
    replay.measured_report(row, location)
    shot=row["attempts"][row["measured"]]["frames"][label]
    source=location / str(row["measured"]) / shot["file"]
    assert source.resolve().parent==(location / str(row["measured"])).resolve()
    assert replay.sha(source)==shot["sha256"]
    with Image.open(source) as image:
        assert image.size==(width,replay.VIEWPORTS[width][1])
        image.verify()
    gallery.place(ROOM,name,source.read_bytes())
    return name


def montage(width):
    w, h={390:(390,844),1440:(800,500)}[width]
    im=Image.new("RGB",(w*2+48,h+85),"#f6f5ec")
    draw=ImageDraw.Draw(im)
    font=ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc",22)
    for index, (source, caption, color) in enumerate([
        ("original","若境原作 · 底栏显示信量","#456783"),("scene","手工样例 · 两岛各标信量","#076353")]):
        x=16+(w+16)*index
        draw.rounded_rectangle((x,25,x+7,45),3,fill=color)
        draw.text((x+17,34),caption,font=font,fill="#133347",anchor="lm")
        with Image.open(ROOM / f"{source}-{width}-1.png") as frame:
            im.paste(frame.convert("RGB").resize((w,h),Image.Resampling.LANCZOS),(x,69))
    im.save(OUT / f"compare-{width}.png",optimize=True)


def main():
    game=prepare()
    mobile=replay.read(OUT/"demo-checks.json")
    assert replay.source_revision(game)==mobile["revision"]
    assert mobile["sha"]==replay.sha(ROOM/"scene.html")
    assert replay.read(CHECK/"new/manifest.json")["package"]==replay.sha(ROOM/"original.html")
    assert mobile["scores"]==replay.read(CHECK/"new/offline.json")["scores"]
    measure=replay.read(OUT/"measure.json")
    assert measure["replayed_maker_context"]["total"]==dict(original=dict(chars=419500, images=20),
                                                           revised=dict(chars=313881,images=8))
    cases=ElementTree.parse(OUT/"tests-b.xml").getroot()[0]
    assert cases.attrib["failures"]==cases.attrib["skipped"]==cases.attrib["errors"]=="0"
    files=["original.html","scene.html","index.html"]
    scene=game.parent/"proof"
    records=[]
    for width in replay.VIEWPORTS:
        for route in range(2):
            path=scene/f"{width}-{route}"
            row,location=replay.evidence_for(path)
            assert row["revision"]==mobile["revision"] and row["passed"]
            capture=replay.measured_report(row,location)
            check=replay.assess(replay.CASES["cloud"],replay.plan("cloud",route,width),route,capture)
            assert check["passed"] and not any(check[k] for k in ("small","overflow","clipped"))
            records.append(dict(width=width,route=route,matched=check["matched"],passed=True))
        for key,folder,rev in (("original",CHECK/"new/proof",replay.source_revision(artifact("new"))),
                               ("scene",scene,mobile["revision"])):
            for i,label in enumerate(LABELS):
                files.append(photo(folder,rev,label,width,f"{key}-{width}-{i}.png"))
    references={}
    for case in ("cloud","fern","ferry","keys"):
        for arm,folder in (("codex", ROOT/".validation/rj17/codex"),("prior", ROOT/".validation/fh19/live/self")):
            name=case+"1"
            source=replay.source(folder/name,arm,name)
            rev=replay.source_revision(source)
            files.append(photo(folder/name/"proof",rev,"play-0-0",390,f"{arm}-{case}.png"))
            references[arm+"-"+case]=rev
    for size in (390,1440):
        montage(size)
    gallery.place(ROOM,"index.html",(HERE/"room.html").read_bytes())
    with ZipFile(OUT/"SceneLab.zip","w",ZIP_DEFLATED,compresslevel=7) as z:
        for name in files:
            src=ROOM/name
            assert not src.is_symlink() and src.resolve().parent==ROOM.resolve()
            z.write(src,"SceneLab/"+name)
    with ZipFile(OUT/"SceneLab.zip") as z:
        assert z.testzip() is None and len(z.namelist())==35
    replay.save(HERE/"evidence.json",dict(**measure,reference_revisions=references,local_design=mobile,
                original_revision=replay.source_revision(artifact("new")),controls=records,
                tests=int(cases.attrib["tests"]),archive_contents={name:replay.sha(ROOM/name) for name in files}))
    print("standalone files",len(files),"validated paths",len(mobile["scores"]),"backend",cases.attrib["tests"])


if __name__=="__main__":
    main()
