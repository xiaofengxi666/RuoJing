"""Extract comparable stills from the original local Edge runs for the offline report."""
import json
from pathlib import Path

from PIL import Image

STUDY = Path(__file__).resolve().parent
WORK = STUDY.parents[2] / ".validation/f21b"
# Title, recorded route, key action, frame numbers for opening / action / result.
SCENES = {
    "loom": ("织毯接梭", "active", "主动接梭", (0, 2, 4)),
    "wind": ("云端风闸", "immediate", "放行首架邮机", (0, 2, 4)),
    "radio": ("山谷译电", "repair", "选择联系桥工", (0, 2, 3)),
    "stamp": ("错版邮票", "revise", "撤回第一次盖章", (0, 3, 5)),
}


def frames(case, arm, device):
    _, route, _, indices = SCENES[case]
    tag = "recheck" if case == "wind" else "audit"
    source = WORK / tag / case / arm / device / route
    if (case, arm, device) == ("radio", "before", "mobile"):
        # The broken game never left the title. Keep the last actual frame for the result.
        indices = (0, 2, 2)
    paths = []
    for stage, index in enumerate(indices):
        target = STUDY / "frames" / f"{case}-{arm}-{device}-{stage}.webp"
        with Image.open(source / f"frame-{index:02d}.png") as original:
            image = original.convert("RGB")
        image.thumbnail((1200, 900), Image.Resampling.LANCZOS)
        image.save(target, quality=84, method=5)
        paths.append(target.relative_to(STUDY).as_posix())
    return paths


def report():
    samples = json.loads((STUDY / "evidence.json").read_bytes())["samples"]
    folder = STUDY / "frames"
    folder.mkdir(exist_ok=True)
    records = []
    for case, (title, _, step, _) in SCENES.items():
        item = dict(name=title, step=step, frames=[], stats=[], ok=[])
        for arm in ("before", "after"):
            sample = samples[case + "/" + arm]
            audit = sample["audit"]
            item["ok"].append(audit["ok"])
            count = sum(ok for _, _, ok in audit["rows"].values())
            item["stats"].append([
                f"第 {sample['first_entry']} 轮", f"{sample['first_input']:,}",
                f"{count} / {len(audit['rows'])}", str(sample["calls"]),
                f"{sample['raw']:,}", f"{sample['seconds']:.0f} 秒",
            ])
            item["frames"].append([frames(case, arm, device) for device in ("mobile", "desktop")])
        records.append(item)
    template = (STUDY / "report.template.html").read_text(encoding="utf8")
    page = template.replace("__DATA__", json.dumps(records, ensure_ascii=False))
    (STUDY / "index.html").write_text(page, encoding="utf8", newline="\n")
    print(len(records), "pairs,", sum(f.stat().st_size for f in folder.glob("*.webp")), "bytes")


if __name__ == "__main__":
    report()
