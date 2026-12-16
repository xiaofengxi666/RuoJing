"""Recompute the second study's tables from local browser records, retaining evidence hashes."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.game_capture import confirm_layered_assets


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(root, experiments):
    results = read(root / experiments.replays / "summary.json")
    archive = read(HERE / "evidence.json")["trials"]
    assert set(results) == set(archive) == {"cloud2", "snow1", "tram1", "pond1"}
    total = before = passed = after = 0
    for name, row in results.items():
        assert row["revision"] == archive[name]["mind"]["revision"]
        assert set(row["devices"]) == {"desktop", "mobile"}
        for viewport, device in row["devices"].items():
            location = root / experiments.replays / name / viewport / "report.json"
            assert digest(location) == device["report_sha"]
            report = read(location)
            assert report["device"] == viewport and report["ok"] and device["same_main"]
            assert report["audio_trial"]["ok"] and device["audio"]
            assert len(report["checks"]) == device["checks"] == device["passed"]
            assert all(c["passed"] for c in report["checks"]) and not report["blocked_requests"]
            total += len(report["checks"])
            passed += sum(c["passed"] for c in report["checks"])
        assert set(row["fresh"]) == set(row["original"]) and row["fresh"]["production_visual"] == "unverified"
        for key in row["fresh"]:
            if key != "production_visual":
                before += row["original"][key] == "passed"
                after += row["fresh"][key] == "passed"

    cloud = []
    for experiment in experiments.cloud:
        batch = read(root / experiment / "summary.json")
        assert sorted(i["device"] for i in batch) == ["desktop", "mobile"]
        for item in batch:
            assert item["revision"] == results["cloud2"]["revision"][:12]
            report_path = root / experiment / item["device"] / "original" / "report.json"
            report = read(report_path)
            core = next(f for f in report["screenshots"] if f["file"] == item["frame"])
            check = report["steps"][core["step_index"]]["check"]
            assert check["check_id"] == "core" and check["passed"] and not core["blank_canvas"]
            pixels = core["runtime"].get("asset_pixels", {}).get("assets/balloon.svg")
            assert pixels == item.get("pixels") and pixels and pixels["matched"] >= 12
            assert pixels["matched"] / pixels["sampled"] >= .70
            image_path = report_path.parent / core["file"]
            sample = dict(assets=[], pending=read(image_path.with_suffix(".points.json")))
            poses = image_path.with_suffix(".poses.json")
            if poses.exists():
                sample["paint_transforms"] = read(poses)
            confirm_layered_assets(image_path, sample)
            assert sample["asset_pixels"]["assets/balloon.svg"] == pixels
            cloud.append(dict(device=item["device"], matched=pixels["matched"] if pixels else None,
                              sampled=pixels["sampled"] if pixels else None, observed_pose=bool(pixels and pixels.get("paint_transform")),
                              sha256=digest(image_path), report_sha=digest(report_path)))

    audio = read(root / experiments.audio / "summary.json")
    assert len(audio) == 4 and {(i["device"], i["variant"]) for i in audio} == {
        (d, v) for d in ("desktop", "mobile") for v in ("original", "suggestion")}
    for item in audio:
        path = root / experiments.audio / item["device"] / item["variant"] / "report.json"
        report = read(path)
        assert item["revision"] == results["tram1"]["revision"][:12]
        assert item["checks"] == len(report["checks"]) == 14 and all(c["passed"] for c in report["checks"])
        assert report["ok"] and not report["blocked_requests"] and report["device"] == item["device"]
        trial = report["audio_trial"]
        item["report_sha"] = digest(path)
        assert item["audio"] == trial["ok"] == (item["variant"] == "suggestion")
        if not trial["ok"]:
            assert trial["issue"]["rearm_gap"] == item["gap"] == results["tram1"]["devices"][item["device"]]["audio_gap"]
        else:
            original = read(path.parents[1] / "original/report.json")
            assert [s["action"] for s in original["steps"]] == [s["action"] for s in report["steps"]]

    evidence = dict(scope="Archived games, local browser, no new model judgments",
                    checks=dict(passed=passed, total=total, nonvisual_before=before, nonvisual_after=after),
                    games=results, cloud_core=cloud, audio=audio)
    if experiments.production_only:
        return evidence, []

    # Reconstruct the historical three-start sample only. The newer browser sweep
    # validates the actual played routes, incomplete outcomes and both arms in all_starts.py.
    routes = {
        "12121": (["12121", "21121", "21211", "21211"], [4, 8, 10, 10]),
        "22112": (["22112", "21212", "21211", "21211"], [6, 9, 10, 10]),
        "22221": (["22221", "21221", "21211", "21211"], [1, 6, 10, 10]),
    }
    lab, images, starts_seen = [], [], set()
    for folder in [experiments.strategy, *experiments.strategy_extra]:
        base = root / folder
        metadata = read(base / "summary.json")
        starts = {item.get("start", "12121") for item in metadata}
        assert len(starts) == 1 and next(iter(starts)) in routes
        start = next(iter(starts))
        assert len(metadata) == 4 and start not in starts_seen
        assert folder != experiments.strategy or start == "12121"
        starts_seen.add(start)
        expected_routes, expected_scores = routes[start]
        for device in ("desktop", "mobile"):
            for mode in ("control", "exchange"):
                summary = read(base / f"{device}-{mode}.json")
                meta, = [item for item in metadata if item["device"] == device and item["mode"] == mode]
                assert meta["revision"] == results["cloud2"]["revision"][:12]
                assert meta["scores"] == [t["score"] for t in summary["trials"]]
                assert meta["status"] == summary["status"] and summary["metric"] == "sent"
                assert meta["budget"] == summary["budget"] and meta["seed"] == summary["seed"]
                assert summary["budget"] == 4 and summary["seed"] == 123 and summary["device"] == device
                runs, traces = [], []
                for trial in summary["trials"]:
                    report_path, = (base / "home/projects").glob("*/runtime/playtests/" + trial["id"] + "/report.json")
                    report = read(report_path)
                    assert report["revision"] == results["cloud2"]["revision"]
                    assert report["preview_source"] == "play_lab" and report["evidence_scope"] == "choice_preview"
                    assert report["scenario"]["seed"] == 123 and report["device"] == device
                    entry = dict(id=trial["id"], score=trial["score"], sha256=digest(report_path), valid=not trial["problem"])
                    assert report["ok"] == entry["valid"] and not report["blocked_requests"]
                    actions = [s["action"] for s in report["steps"] if s["action"]["action"] in ("key", "touch")]
                    entry["moves"] = "".join((step.get("selector") or step["key"])[-1] for step in actions[1:])
                    if entry["valid"]:
                        states = [step["observation"]["state"] for step in report["steps"]]
                        assert states[-1]["sent"] == entry["score"] and states[-1]["phase"] == trial["phase"]
                        entry["phase"] = states[-1]["phase"]
                    else:
                        assert entry["score"] is None and "目标不可交互" in trial["problem"]
                        entry.update(phase=None, problem="unavailable control")
                    if mode == "exchange":
                        assert entry["valid"] and entry["phase"] == "end" and len(actions) == 6
                        path = report_path.parents[2] / "last-play-lab.json"
                        receipt, = [r for r in read(path)["reports"] if r["id"] == trial["id"]]
                        assert receipt["report_sha"] == entry["sha256"]
                        traces.append(states)
                        if device == "mobile" and folder == experiments.strategy and len(images) < 3:
                            frame = next(f for f in report["screenshots"] if f.get("url") == trial["frame_url"])
                            file = report_path.parent / frame["file"]
                            assert digest(file) == frame["sha256"]
                            images.append((entry, file))
                    runs.append(entry)
                assert runs[0]["moves"] == start and runs[0]["score"] == expected_scores[0]
                if mode == "exchange":
                    assert summary["status"] == "confirmed"
                    assert [r["moves"] for r in runs] == expected_routes
                    assert [r["score"] for r in runs] == expected_scores
                    assert len({r["id"] for r in runs}) == 4 and traces[2] == traces[3]
                else:
                    assert len(runs) == 3 and summary["status"] != "confirmed"
                    assert all(not t["valid"] or t["score"] <= expected_scores[0] for t in runs)
                lab.append(dict(device=device, mode=mode, start=start, status=summary["status"], seed=summary["seed"],
                                page_limit=summary["budget"], trials=runs))
    evidence["play_lab"] = lab
    return evidence, images


def contact_sheet(images, output):
    # Use the unedited final mobile captures and derive the control labels from the reports.
    sheet = Image.new("RGB", (1278, 1040), "#f3f5f5")
    draw = ImageDraw.Draw(sheet)
    def font(size, bold=False):
        return ImageFont.truetype("C:/Windows/Fonts/" + ("msyhbd.ttc" if bold else "msyh.ttc"), size)

    for col, (entry, file) in enumerate(images):
        x = 30 + col * 414
        heading = ("起点", "交换第 1、2 站", "再交换第 3、4 站")[col]
        draw.text((x, 21), heading, "#223947", font(24, True))
        draw.text((x + 390, 19), f"{entry['score']} 封", "#0d675c", font(28, True), anchor="ra")
        for index, move in enumerate(entry["moves"]):
            left = x + index * 79
            draw.rounded_rectangle((left, 72, left + 72, 114), radius=9,
                                   fill="#ffdea0" if move == "1" else "#b8e7da")
            draw.text((left + 36, 91), "投递" if move == "1" else "补油",
                      font=font(19, True), fill="#223947", anchor="mm")
        with Image.open(file) as image:
            assert image.size == (390, 844)
            sheet.paste(image.convert("RGB"), (x, 134))
    draw.text((30, 994), "云邮局   /   模拟触控   ·   390 × 844   ·   种子 123   ·   第四页独立复跑仍送达 10 封",
              "#445865", font(18))
    sheet.save(output, "WEBP", quality=93, method=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--production-only", action="store_true", help="exclude legacy strategy work")
    parser.add_argument("--strategy", default="order-c")
    parser.add_argument("--strategy-extra", nargs="*", default=["order-spare-a", "order-spare-b"])
    parser.add_argument("--audio", default="audio-rearm-b")
    parser.add_argument("--replays", default="nonvisual-c")
    parser.add_argument("--cloud", nargs="+", default=["cloud-points-e", "cloud-points-f", "cloud-points-g"])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions are required")
    evidence, images = collect(ROOT / ".validation/aq15", args)
    args.output.mkdir(exist_ok=False, parents=True)
    if images:
        contact_sheet(images, args.output / "route.webp")
    (args.output / "after.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", "utf8")
    print(evidence["checks"])
