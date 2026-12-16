"""Verify the input, text and frame records for the isolated snow game repair."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
from choices import VIEWPORTS, read, routes, sha, source, source_revision


def verify_pair(root, version):
    data = read(root / "summary.json")
    assert data["revision"] == version and set(data["devices"]) == {"desktop", "mobile"}
    for device, row in data["devices"].items():
        path, = (root / "home/projects").glob("*/runtime/playtests/" + row["id"] + "/report.json")
        assert sha(path) == row["report_sha"]
        report = read(path)
        assert report["device"] == device and report["revision"] == version
        assert report["ok"] and not report["blocked_requests"] and not report.get("visual_review")
        assert len(report["checks"]) == row["checks"] and all(c["passed"] for c in report["checks"])
        assert row["warning"] == report["result_warning"] and "undefined" in row["warning"]
        assert row["added_purpose"] == (device == "mobile") == (not row["archive_marked"])
        assert [f["phase"] for f in row["pair"]] == ["frozen", "won"]
        for ref in row["pair"]:
            frame, = [f for f in report["screenshots"] if f["file"] == ref["file"]]
            assert frame["step_index"] == ref["step"] and frame["state"]["phase"] == ref["phase"]
            assert sha(path.parent / frame["file"]) == ref["sha256"] == frame["sha256"]
        assert row["model_judgment"] is None
        if device == "desktop":
            assert "下标 14" in row["warning"] and "第 3 更" in row["warning"]
    return data["devices"]


def verify_repair(base, after):
    evidence = read(base / "summary.json")
    game = source(ROOT / ".validation/rq02/mind/snow1", "mind", "snow1")
    fixed = base / "fixed"
    version = source_revision(game)
    assert version == evidence["archive"] == after["games"]["snow1"]["revision"]
    assert evidence["fixed"] == source_revision(fixed) != version
    assert evidence["file"] == "src/main.js"
    old, new = map(str.encode, evidence["change"])
    assert old.count(b"[turn]") == 1 and old.replace(b"[turn]", b"[turn-1]") == new
    inputs = lambda root: {p.relative_to(root) for p in root.rglob("*") if p.is_file()}
    assert inputs(game) == inputs(fixed)
    for f in inputs(game):
        raw = (game / f).read_bytes()
        if f.as_posix() == evidence["file"]:
            assert raw.count(old) == 1
            raw = raw.replace(old, new)
        assert raw == (fixed / f).read_bytes()

    expected = routes("snow1")
    assert len(expected) == 11 and set(map(int, evidence["views"])) == set(VIEWPORTS)
    checks, traces, captures = Counter(), {}, {}
    for w, pair in evidence["views"].items():
        assert set(pair) == {"archive", "fixed"}
        assert set(pair["archive"]) == set(pair["fixed"]) == set(expected)
        captures[w] = {}
        for route, goal in expected.items():
            a, b = pair["archive"][route], pair["fixed"][route]
            cold = goal == "温室结冰"
            subtitle = "第" + "一二三四"[len(route) - 1] + "更" if cold else "天亮了"
            temperature = 3 + 2 * route.count("1") - sum((1, 3, 1, 2)[:len(route)])
            assert cold == (temperature <= 0)
            for name, row in (("archive", a), ("fixed", b)):
                assert row["expected"] == subtitle and row["goal"] == goal
                assert row["correct"] == row["actual"].startswith(subtitle)
                assert row["actual"] in row["text"] and "再玩一局" in row["text"]
                assert f"温度 {temperature} 格" in row["text"] and goal in row["text"]
                assert f"观测{route.count('2')}次" in row["text"].replace(" ", "")
                checks[name + "_correct"] += int(row["correct"])
                if "frame" in row:
                    file = base / f"{name}-{w}-{route}.png"
                    assert file.name == row["frame"] and sha(file) == row["sha256"]
                    with Image.open(file) as image:
                        assert image.size == (int(w), VIEWPORTS[int(w)][1])
                    captures[w].setdefault(route, {})[name] = row["sha256"]
            assert b["correct"] and a["text"].replace(a["actual"], b["actual"]) == b["text"]
            assert a["actual"].partition(" · ")[2] == b["actual"].partition(" · ")[2]
            assert cold or a["text"] == b["text"]
            result = dict(goal=goal, observed=route.count("2"), temperature=temperature, expected=subtitle,
                          before=a["actual"], after=b["actual"])
            assert traces.setdefault(route, result) == result
            checks["paired"] += 1
            if not a["correct"]:
                checks["missing_ordinal" if "undefined" in a["actual"] else "off_by_one"] += 1
        assert set(captures[w]) == {"22", "1122", "1121"}
    assert checks["paired"] == checks["fixed_correct"] == 33
    return dict(scope="Offline game copy. Only the result subtitle changed. No production approval or model score.",
                archive=version, fixed=evidence["fixed"], file=evidence["file"], change=evidence["change"],
                counts=checks, routes=traces, frame_sha256=captures, source_summary_sha256=sha(base / "summary.json"))


def sheet(base, out):
    image = Image.new("RGB", (854, 600), "#f4f5f0")
    draw = ImageDraw.Draw(image)
    def font(size, bold=False):
        return ImageFont.truetype("C:/Windows/Fonts/" + ("msyhbd.ttc" if bold else "msyh.ttc"), size)
    for i, (label, name) in enumerate([("原版", "archive"), ("修复副本", "fixed")]):
        x = 26 + 412 * i
        draw.text((x, 12), label, font=font(24, True), fill="#1c3740" if not i else "#08604f")
        for index, (route, title) in enumerate([("22", "连续两次观测"), ("1122", "生火两次再观测两次")]):
            y = 58 + index * 248
            if not i:
                draw.text((x, y), title, font=font(19, True), fill="#38555d")
            with Image.open(base / f"{name}-390-{route}.png") as frame:
                image.paste(frame.convert("RGB").crop((0, 72, 390, 272)), (x, y + 34))
    draw.text((26, 560), "雪山气象站   /   390 × 844 模拟触控   ·   同一结算区域原尺寸截取", font=font(17), fill="#38555d")
    image.save(out, "WEBP", lossless=True, method=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pair", default="snow-pair-b")
    parser.add_argument("--repair", default="snow-repair-a")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or any((args.output / ("snow." + ext)).exists() for ext in ("webp", "json")):
        parser.error("enable assertions and choose a result folder with after.json and no snow outputs")
    base = ROOT / ".validation/aq15"
    report = verify_repair(base / args.repair, read(args.output / "after.json"))
    report["observed"] = verify_pair(base / args.pair, report["archive"])
    sheet(base / args.repair, args.output / "snow.webp")
    with (args.output / "snow.json").open("x", encoding="utf8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(report["counts"])
