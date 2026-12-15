"""Independent fresh-page replays and order-reversed ratings, with separate early and final evidence."""
import argparse
import asyncio
import base64
import io
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from generate import ARMS, BOOK_PATH, BROWSER, CASES, DATA, NAMES, SPEC, conditions, paired, read, sha, task

PREVIEW = HERE / "preview-protocol.json"
EARLY = read(PREVIEW)
sys.path.insert(0, str(BOOK_PATH.parent))


def load_runtime(root, legacy):
    if not legacy:
        sys.path.insert(0, str(root / "source/core"))
        import ruojing

        assert Path(ruojing.__file__).resolve().is_relative_to(root / "source")
        from generate import ORIGINAL_GENERATOR
        actual = conditions(root / "source", BROWSER)
        frozen = read(root / "conditions.json")
        assert frozen["generator"] in (actual["generator"], ORIGINAL_GENERATOR)
        assert {**actual, "generator": frozen["generator"]} == frozen
    import replay
    import judge

    assert judge.SPEC["model"] == SPEC["model"] and judge.SPEC["temperature"] == SPEC["temperature"]
    return replay, judge


def final_pair(root, name):
    import judge

    return judge.prepare(root, name, arms=ARMS, series="R18")


def preview_frames(folder):
    info = read(folder / "generation.json")
    run = read(folder / info["run_file"])
    assert len(run["tasks"]) == 1
    auto = run["tasks"][0].get("diagnostics", {}).get("mind_preview")
    if not auto or not auto["ok"] or not auto["evidence_id"]:
        raise FileNotFoundError("no successful automatic first play")
    project = (folder / info["game"]).resolve().parent
    assert project.is_relative_to(folder.resolve())
    base = project / "runtime/playtests" / auto["evidence_id"]
    assert base.resolve().parent == (project / "runtime/playtests").resolve()
    raw = read(base / "report.json")
    assert raw["ok"] and raw["evidence_scope"] == "choice_preview" and raw["preview_source"] == "game_mind"
    assert raw["id"] == auto["evidence_id"] and raw["revision"] == auto["revision"] and raw["run_id"] == run["id"]
    assert raw["device"] == "mobile" and raw["input_actions"] == ["touch", "touch"]
    frames = [s for s in raw["screenshots"] if not s.get("sequence")]
    if [s["step_index"] for s in frames] != [-1, 0, 1]:
        raise FileNotFoundError("unmatched preview steps")
    images = []
    for frame in frames:
        path = base / frame["file"]
        assert path.resolve().parent == base.resolve() and not path.is_symlink()
        payload = path.read_bytes()
        assert sha(payload) == frame["sha256"]
        with Image.open(io.BytesIO(payload)) as pic:
            assert pic.size == (320, 568) and pic.format == "PNG"
            pic.verify()
        images.append(payload)
    return raw["revision"], images


def preview_pair(root, name):
    import judge

    directory = root / "early" / name
    arms = {}
    for arm in ARMS:
        revision, imgs = preview_frames(root / arm / name)
        arms[arm] = dict(revision=revision, frames=[sha(i) for i in imgs])
        for payload in imgs:
            judge.locked(directory / (sha(payload) + ".png"), payload)
    order = sorted(ARMS, key=lambda a: sha(f"R18-early/{name}/{a}".encode()))
    info = dict(protocol=sha(PREVIEW.read_bytes()), book=sha(BOOK_PATH.read_bytes()), cases=arms, order=[order, order[::-1]])
    report = directory / "paired.json"
    judge.lock_report(report, info)
    return report, info


def preview_message(folder, name, info, order):
    parts = [dict(type="text", text="作品需求\n" + task(name) + "\n" + EARLY["rubric"])]
    for label, arm in zip(("A", "B"), order, strict=True):
        parts.append(dict(type="text", text=label + " · 手机实机原图"))
        for expected in info["cases"][arm]["frames"]:
            raw = (folder / (expected + ".png")).read_bytes()
            assert sha(raw) == expected
            parts.append(dict(type="image_url", image_url=dict(url="data:image/png;base64," +
                                                              base64.b64encode(raw).decode())))
    return [dict(role="system", content=EARLY["system"]), dict(role="user", content=parts)]


async def replays(root, arm, name, replay):
    from types import SimpleNamespace

    for no_capture in ([False, True] if "times" in CASES[name[:-1]] else [False]):
        args = SimpleNamespace(root=root, arm=arm, trial=[name], no_capture=no_capture, width=None, browser=BROWSER)
        for recovery in (False, True, True):
            args.recover = recovery
            await replay.main(args)


def pending(root, area, name):
    return any(not (root / area / name / f"vote-{n}.json").is_file() for n in (0, 1))


async def evaluate(args):
    root = args.root.resolve()
    replay, judge = load_runtime(root, args.legacy)
    names = args.names or NAMES
    assert all(n in NAMES for n in names)
    for name in names:
        work = ["mind"] if args.legacy else ARMS
        ready = []
        for arm in work:
            path = root / arm / name
            if not (path / "generation.json").exists() or (not args.legacy and not (path / "audit.json").exists()):
                continue
            if args.play:
                await replays(root, arm, name, replay)
            ready.append(arm)
        if len(ready) != len(work):
            continue
        if not args.legacy:
            paired(*(read(root / a / name / "audit.json") for a in ARMS))
        if pending(root, "review", name):
            await judge.review(root, [name], args.live, prepare_pair=judge.prepare if args.legacy else final_pair)
        if not args.legacy and pending(root, "early", name):
            await judge.review(root, [name], args.live, prepare_pair=preview_pair, compose=preview_message)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use normal Python without -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    parser.add_argument("--legacy", action="store_true", help="Process only the older Mind versus Codex comparison")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--play", action="store_true")
    parser.add_argument("--live", action="store_true")
    options = parser.parse_args()
    options.root = options.root or (DATA.parent / "rj17" if options.legacy else DATA)
    asyncio.run(evaluate(options))
