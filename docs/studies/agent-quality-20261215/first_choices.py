"""Re-read paired first moves from the eight existing production browser records."""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "core")]
from collect_improvements import digest, read
from ruojing import mind_choices
from ruojing.playtesting import PlayScenario
from ruojing.tools.playtest import describe_screenshots

SAMPLES = {
    "cloud2": ("云邮局", "补油 · 油量 2", "投递 · 油量 0，送出 1 封"),
    "snow1": ("雪山气象站", "生火 · 温度 4", "观测 · 温度 2，记录 1 次"),
    "tram1": ("枫叶缆车", "中轨 · 1 片", "左轨 · 0 片"),
    "pond1": ("荷塘踏石", "小跳 · 落在 1 号石", "大跳 · 到 2 号石落水"),
}


def compose(name, frames, output):
    title, *labels = SAMPLES[name]
    card = Image.new("RGB", (838, 978), "#f1f5f5")
    ink = ImageDraw.Draw(card)
    headings = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)
    body = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
    ink.text((20, 12), f"{title}    /    同一局势下的两种开局", "#163a42", font=headings)
    for i, (file, label) in enumerate(zip(frames, labels, strict=True)):
        x = 20 + 408*i
        ink.text((x, 53), ("首局　" if i == 0 else "重开　") + label, "#24564f", font=body)
        with Image.open(file) as img:
            assert img.size == (390, 844)
            card.paste(img.convert("RGB"), (x, 84))
    ink.text((20, 942), "若境存档   /   390 × 844 模拟触控   ·   两张实拍取帧时机可能不同，仅对照选择结果。", "#395761", font=body)
    path = output / (name+".webp")
    card.save(path, "WEBP", quality=92, method=5)
    return digest(path)


def collect(base, audit, output):
    prior = read(audit)["games"]
    frozen = read(HERE / "evidence.json")["trials"]
    results = dict(scope="Existing replays. No new inputs, pages, model calls or judgments.",
                   method=digest(Path(mind_choices.__file__)), games={})
    output.mkdir(parents=True, exist_ok=False)
    for name in SAMPLES:
        archive = prior[name]
        assert archive["revision"] == frozen[name]["mind"]["revision"]
        game = results["games"][name] = dict(revision=archive["revision"], devices={})
        for device in ("desktop", "mobile"):
            source = base / name / device
            file = source / "report.json"
            checksum = digest(file)
            assert checksum == archive["devices"][device]["report_sha"]
            data = read(file)
            scenario = PlayScenario.model_validate(data["scenario"])
            assert device == scenario.device and archive["devices"][device]["same_main"]
            describe_screenshots(source, "", data["screenshots"])
            pair = mind_choices.first_choice(scenario, data)
            assert pair and pair["different_phase"] == (name == "pond1") and not pair["same_pixels"]
            frames = []
            for filename, index in zip(pair["frames"], pair["inputs"], strict=True):
                frame, = [f for f in data["screenshots"] if f["file"] == filename]
                assert digest(source / filename) == frame["sha256"]
                assert data["steps"][index]["observation"]["state"] == frame["state"]
                action = data["steps"][index]["action"]
                frames.append(dict(file=filename, sha256=frame["sha256"], step=frame["step_index"],
                                   action=action.get("key") or action["selector"]))
            game["devices"][device] = dict(seed=scenario.seed, report_sha=checksum, pair=pair, frames=frames)
            if device == "mobile":
                assert scenario.seed == game["devices"]["desktop"]["seed"]
                assert game["devices"]["desktop"]["pair"]["values"] == pair["values"]
                game["image_sha256"] = compose(name, [source / f for f in pair["frames"]], output)
            assert digest(file) == checksum
        print(name, pair["values"], flush=True)
    with (output / "first-choices.json").open("x", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(results,indent=2,ensure_ascii=False)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--source",type=Path,default=ROOT / ".validation/aq15/nonvisual-c")
    parser.add_argument("--audit",type=Path,default=HERE / "verified-v2/after.json")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions before collecting")
    collect(args.source,args.audit,args.output)
