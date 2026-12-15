"""Paired screenshots, no generator identities, independent requests in both display orders."""
import argparse
import asyncio
import base64
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import BOOK, CASES, DATA, ROOT, SCHEDULE, evidence_for, read, save, sha, source

POLICY = HERE / "visual-protocol.json"
SPEC = read(POLICY)
DIMENSIONS = SPEC["dimensions"]
ARMS = ("codex", "mind")
UNSAFE = re.compile(r"(?:sk-[a-zA-Z0-9_-]{14,}|RJ_TEST_|\.env\.rj|file:///|api_key|[A-Za-z]:[\\/]Users|https?://)", re.I)


def locked(path, data):
    if path.exists():
        assert path.read_bytes() == data, path.name
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)


def lock_report(path, values):
    locked(path, (json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sheet(root, name, arm, width, height, labels):
    folder = root / arm / name
    trial, proof = evidence_for(folder / "proof" / f"{width}-0")
    current = source(folder, arm, name)
    if not current:
        raise FileNotFoundError("missing game")
    from ruojing.playtest_assets import source_revision
    assert trial["revision"] == source_revision(current)
    index = trial["measured"]
    receipt = trial["attempts"][index]
    base = proof / str(index)
    assert sha(base / "raw.json") == receipt["report_sha"]
    images, hashes = [], []
    for label in labels:
        meta = receipt["frames"].get(label)
        if not meta:
            raise FileNotFoundError("missing matched frames")
        path = base / meta["file"]
        assert path.resolve().parent == base.resolve() and sha(path) == meta["sha256"]
        with Image.open(path) as frame:
            assert frame.size == (width, height)
            images.append(frame.convert("RGB"))
        hashes.append(meta["sha256"])
    columns = len(labels) if width == 390 or len(labels) == 3 else 2
    size = ((390, 844) if width == 390 else (720, 450) if columns == 3 else (896, 560))
    gap = 6
    result = Image.new("RGB", ((size[0] + gap) * columns - gap, (size[1] + gap) * (len(labels) // columns) - gap),
                       "#24282d")
    for n, image in enumerate(images):
        result.paste(image.resize(size, Image.Resampling.LANCZOS), ((size[0] + gap) * (n % columns),
                                                                  (size[1] + gap) * (n // columns)))
    stream = io.BytesIO()
    result.save(stream, "JPEG", quality=95, subsampling=0)
    payload = stream.getvalue()
    return payload, dict(inputs=hashes, revision=trial["revision"], sheet=digest(payload), size=list(result.size),
                         received=receipt["passed"])


def prepare(root, name, *, arms=ARMS, series="R17"):
    directory = root / "review" / name
    data = {}
    labels = SPEC["timed_labels" if "times" in CASES[name[:-1]] else "labels"]
    for arm in arms:
        data[arm] = {}
        for device, (w, h) in SPEC["frames"].items():
            raw, item = sheet(root, name, arm, w, h, labels)
            locked(directory / (item["sheet"] + ".jpg"), raw)
            data[arm][device] = item
    # Preassign order independently of source content and observed scores.
    order = sorted(arms, key=lambda arm: digest(f"{series}/{name}/{arm}".encode()))
    info = dict(protocol=sha(POLICY), book=sha(HERE / "cases.json"), labels=labels,
                cases=data, order=[order, order[::-1]])
    path = directory / "paired.json"
    lock_report(path, info)
    return path, info


def messages(folder, name, info, order):
    sequence = "初始、第一步操作后、结算" if len(info["labels"]) == 3 else "初始、开始后、第一步操作后、结算"
    brief = CASES[name[:-1]]["task"] + BOOK["common"]
    parts = [dict(type="text", text="作品需求\n" + brief + "\n各图先横后竖，按行阅读。顺序为" + sequence + "。\n" + SPEC["rubric"])]
    for label, arm in zip(("A", "B"), order, strict=True):
        for device in SPEC["frames"]:
            expected = info["cases"][arm][device]["sheet"]
            payload = (folder / (expected + ".jpg")).read_bytes()
            assert digest(payload) == expected
            parts.append(dict(type="text", text=label + (" 桌面" if device == "desktop" else " 手机")))
            parts.append(dict(type="image_url", image_url=dict(url="data:image/jpeg;base64," + base64.b64encode(payload).decode())))
    return [dict(role="system", content=SPEC["system"]), dict(role="user", content=parts)]


def validate(scores):
    assert isinstance(scores, dict) and set(scores) == {"A", "B"}
    for item in scores.values():
        assert isinstance(item, dict) and set(item) == {"evidence", *DIMENSIONS}
        assert all(type(item[k]) is int and 1 <= item[k] <= 10 for k in DIMENSIONS)
        notes = item["evidence"]
        assert type(notes) is list and len(notes) == 2
        assert all(type(t) is str and 1 <= len(t) <= 140 and not UNSAFE.search(t) for t in notes)
    return scores


def live_provider(max_calls):
    from dotenv import dotenv_values
    from ruojing.benchmark import MeteredModel
    from ruojing.llm import OpenAICompatible
    settings = dotenv_values(ROOT / ".env.rj-test.local", interpolate=False, encoding="utf-8-sig")
    url = urlsplit(settings["RJ_TEST_URL"])
    assert url.scheme == "https" and url.hostname and not url.username and not url.query and not url.fragment
    assert settings["RJ_TEST_MODEL"] == SPEC["model"] and settings["RJ_TEST_KEY"]
    cfg = dict(model=SPEC["model"], base_url=settings["RJ_TEST_URL"], api_key=settings["RJ_TEST_KEY"],
               temperature=SPEC["temperature"], max_tokens=2000, use_environment_proxy=False)
    provider = MeteredModel(cfg, max_calls, retry_transient=False)
    provider.client = OpenAICompatible(lambda: provider.config, retries=0, stream_retries=0, rate_retries=0, timeout=160)
    return provider


async def review(root, names, live, *, prepare_pair=prepare, compose=messages):
    from ruojing.llm import parse_json
    provider = live_provider(len(names) * 2) if live else None
    failed = 0
    try:
        for name in names:
            assert name in SCHEDULE
            try:
                path, info = prepare_pair(root, name)
            except FileNotFoundError:
                print("missing evidence", name, flush=True)
                continue
            for i, order in enumerate(info["order"]):
                dest = path.with_name(f"vote-{i}.json")
                if not dest.is_file() and provider:
                    query = compose(path.parent, name, info, order)
                    reply = None
                    try:
                        reply = await provider.chat(query, [])
                        assert reply.finish_reason not in ("length", "content_filter") and not reply.tool_calls
                        scores = validate(parse_json(reply.content))
                    except Exception as error:
                        failed += 1
                        status = getattr(error, "status", None)
                        failure = dict(kind=type(error).__name__, status=status if type(status) is int else None,
                                       order=i, usage=usage(reply))
                        print("review error", name, i, failure, flush=True)
                        errors = path.with_name("errors.json")
                        save(errors, [*(read(errors) if errors.is_file() else []), failure])
                        if failed >= 2:
                            return
                        continue
                    failed = 0
                    lock_report(dest, dict(model=SPEC["model"], pair=sha(path), order=order,
                                           usage=usage(reply), assessment=scores))
                if dest.is_file():
                    record = read(dest)
                    assert record["pair"] == sha(path) and record["order"] == order
                    scores = validate(record["assessment"])
                    print(name, i, order, [sum(s[k] for k in DIMENSIONS) for s in [scores["A"], scores["B"]]], flush=True)
    finally:
        if provider:
            await provider.client.aclose()


def usage(reply):
    return {k: int((reply.usage or {}).get(k, 0) or 0) for k in ("prompt_tokens", "completion_tokens")} if reply else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("trial", nargs="*")
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    asyncio.run(review(args.root, args.trial or SCHEDULE, args.live))
