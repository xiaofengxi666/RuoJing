"""Build a static report from local Edge captures. No network or game execution."""
import argparse
import io
import json
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import OLD, PRIOR, WORK, read
from gallery import SCENES


def publish(path, data, check):
    if check:
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)


def frames(case, device, current, check):
    _, route, _, indices = SCENES[case]
    tag = "recheck" if case == "wind" else "audit"
    source = (WORK if current else OLD) / tag / case / "after" / device / route
    shots = read(source / "observations.json")["screenshots"]
    if current and case == "wind" and device == "mobile":
        # Only two frames exist. Both later views link to the one recorded failure.
        assert len(shots) == 2 and shots[-1]["label"].startswith("操作失败")
        indices = (0, 1, 1)
    paths = []
    for stage, index in enumerate(indices):
        shot = shots[index]
        assert shot["file"] == f"frame-{index:02d}.png"
        if current and case == "wind":
            assert shot["state"] is None
        else:
            assert shot["state"]["phase"] == ("ready", "playing", "done")[stage]
        if current:
            path = f"frames/{case}-{device}-{index:02d}.webp"
            with Image.open(source / shot["file"]) as original:
                frame = original.convert("RGB")
            frame.thumbnail((1200, 900), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            frame.save(buf, format="WEBP", quality=84, method=5)
            if path not in paths:
                publish(HERE / path, buf.getvalue(), check)
        else:
            path = f"../{PRIOR.name}/frames/{case}-after-{device}-{stage}.webp"
            with Image.open(HERE / path) as image:
                image.verify()
        paths.append(path)
    return paths


def report(check):
    old = read(PRIOR / "evidence.json")["samples"]
    new = read(HERE / "evidence.json")["samples"]
    stops = read(HERE / "stops.json")
    if not check:
        (HERE / "frames").mkdir(exist_ok=True)
    records = []
    for case, (name, _, action, _) in SCENES.items():
        stop = stops[case]
        item = dict(key=case, name=name, action=action, arms=[], available=stop["available"],
                    required=stop["current_input"] + stop["minimum_output"], gap=stop["missing"])
        assert item["required"] - item["available"] == item["gap"]
        for current, row in enumerate((old[case + "/after"], new[case])):
            audit = row["audit"]
            count = sum(t[2] for t in audit["rows"].values())
            start = row["first_entry"]
            item["arms"].append(dict(
                ok=audit["ok"], verified=row["verified"], raw=row["raw"], routes=count,
                stats=[f"第 {start} 轮" if start else "未写入", f"{count} / {len(audit['rows'])}",
                       row["calls"], f"{row['phase_used']['verify']:,}", f"{row['raw']:,}",
                       f"{row['seconds']:.2f} 秒"],
                frames=[frames(case, device, current, check) for device in ("mobile", "desktop")]))
        records.append(item)
    pairs = [list(arm) for arm in zip(*(r["arms"] for r in records))]
    totals = {k: [sum(row[k] for row in arm) for arm in pairs] for k in ("verified", "ok", "routes", "raw")}
    data = json.dumps(dict(totals=totals, games=records), ensure_ascii=False)
    # Inline the previous study's styles at build time so file:// works offline.
    style = (PRIOR / "report.template.html").read_text("utf8").split("<style>")[1].split("</style>")[0]
    page = (HERE / "report.template.html").read_text("utf8").replace("__STYLE__", style).replace("__DATA__", data)
    publish(HERE / "index.html", page.encode("utf8"), check)
    print(len(records), "pairs,", len(list((HERE / "frames").glob("*.webp"))), "current stills,", totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the page and stills without writing")
    report(parser.parse_args().check)
