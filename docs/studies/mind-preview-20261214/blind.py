"""Prepare blind, offline copies of the four archived comparisons and count volunteer ballots."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

HERE = Path(__file__).resolve().parent
UI = HERE.parent / "mind-delivery-20261214" / "room"
PAIRS = ("self-notes", "self-codex", "notes-codex")
CONTROLS = {"cloud1": "12", "fern1": "123", "ferry1": "12", "keys1": "H"}
# The four briefs specify Enter/start and named HTML buttons. Record a single
# bit per game after start + an applicable action in the same live iframe.
TRACKER = b"""<script>(() => {
  const actions = "CONTROLS";
  let started = false, done = false;
  function input(code) {
    if (code === 'start' || code === 'replay') started = true;
    else if (started && !done && code && actions.includes(code)) {
      done = true;
      parent.postMessage('rj-blind-played', '*');
    }
  }
  addEventListener('keydown', e => {
    if (!e.isTrusted || e.repeat || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.code === 'Enter') input('start');
    if (e.code === 'Space') input('H');
    if (/^Digit[123]$/.test(e.code)) input(e.code.slice(-1));
  }, true);
  addEventListener('pointerdown', e => {
    if (!e.isTrusted || e.button !== 0 || !e.isPrimary) return;
    const id = e.target.closest('button:enabled')?.id;
    if (id === 'start' || id === 'replay') input(id);
    if (id === 'hit') input('H');
    if (/^k[123]$/.test(id)) input(id.slice(-1));
  }, true);
})();</script>"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False).replace("<", "\\u003c").encode()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked(path, sha):
    data = path.read_bytes()
    require(digest(data) == sha, f"文件校验失败 {path.name}")
    return data


def tracked_game(body, controls):
    policy = re.search(br'<meta http-equiv="Content-Security-Policy"[^>]+>', body)
    require(policy, "离线游戏入口不完整")
    require(re.fullmatch(r"[123H]+", controls), "操作键不符")
    tracker = TRACKER.replace(b"CONTROLS", controls.encode())
    return body[:policy.end()] + tracker + body[policy.end():]


def pack(root, out, pair):
    """The organizer keeps key.json. Only public/ is included in the player archive."""
    require(pair in PAIRS, "未知对照组")
    arms = pair.split("-")
    room = root / "room"
    manifest = read(room / "receipts.json")
    require(manifest["study"] == HERE.name, "请使用首玩对照的完整试玩室")
    evidence = json.loads(checked(root / "evidence.json", manifest["input"]))
    raw = checked(room / "games.js", manifest["room"]["games.js"])
    works = json.loads(raw.split(b"window.studies = ", 1)[1].rstrip(b";\n\r"))
    require(sorted(w["key"] for w in works) == sorted(CONTROLS), "题目不完整或重复")
    records = {(g["name"], g["arm"]): g for g in manifest["games"]}
    require(len(records) == len(manifest["games"]), "作品清单重复")
    files = {name: (UI / name).read_bytes() for name in ("index.html", "room.css", "room.js")}
    cards, mapping = [], {}
    for work in works:
        name = work["key"]
        labels = work["labels"]
        card = {k: work[k] for k in ("key", "title", "round", "text", "labels")}
        ids, entries = {}, []
        for arm in arms:
            record = records[name, arm]
            require(record["revision"] == evidence["trials"][name][arm]["revision"], "作品版本不符")
            entry = "games/" + record["sha"][:24] + ".html"
            require(record["entry"] == entry and re.fullmatch(r"games/[0-9a-f]{24}\.html", entry), "游戏路径不符")
            body = checked(room / entry, record["sha"])
            game = tracked_game(body, CONTROLS[name])
            identity = digest(game)[:24]
            link = "games/" + identity + ".html"
            files[link] = game
            item, = [t for t in [*work["works"], work["reference"]] if t["file"] == entry]
            frames = item["frames"]
            require(set(frames) == {"320", "390", "1440"}, "截图设备缺失")
            for width, photos in frames.items():
                rows = [r for r in record["frames"] if r["width"] == int(width)]
                require(photos == [r["file"] for r in rows] and len(photos) == len(labels), "截图顺序不符")
                for r in rows:
                    path = r["file"]
                    require(re.fullmatch(r"media/[0-9a-f]{24}\.png", path) and r["sha"] == r["original"],
                            "需要未转码的原图")
                    files[path] = checked(room / path, r["sha"])
            ids[identity] = arm
            entries.append(dict(id=identity, file=link, frames=frames))
        require(len(ids) == 2, "两款游戏内容相同")
        mapping[name] = ids
        card["works"] = sorted(entries, key=lambda t: t["id"])
        cards.append(card)
    return write_package(out, arms, files, cards, mapping, manifest["input"])


def write_package(out, arms, files, cards, mapping, source_hash):
    payload = encoded(cards)
    study = "blind-" + digest(payload + files["room.js"])[:24]
    files["games.js"] = (b"window.blindBallot = true;\nwindow.studyId = " + encoded(study)
                         + b";\nwindow.studies = " + payload + b";\n")
    out.mkdir(parents=True, exist_ok=False)
    public = out / "public"
    archive = out / "play.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, content in files.items():
            target = public / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(content)
            bundle.writestr(name, content)
    with zipfile.ZipFile(archive) as bundle:
        require(set(bundle.namelist()) == set(files) and all(bundle.read(n) == b for n, b in files.items()),
                "试玩压缩包校验失败")
    key = dict(study=study, arms=arms, pairs=mapping, input=source_hash, archive=digest(archive.read_bytes()))
    (out / "key.json").write_bytes(encoded(key))
    return key


def counts(arms):
    return {field: dict.fromkeys([*arms, "tie", "skipped"], 0) for field in ("art", "feel")}


def summarize(key, exports):
    """Each browser profile has one random id per study. Never merge conflicting exports."""
    arms = key["arms"]
    totals, individual = counts(arms), counts(arms)
    questions = {name: counts(arms) for name in key["pairs"]}
    seen, duplicates = {}, 0
    for data in exports:
        require(data.get("version") == 2 and data.get("study") == key["study"]
                and set(data) == {"version", "study", "participant", "ballots"}, "投票版本或批次不符")
        pid = data["participant"]
        require(isinstance(pid, str) and re.fullmatch("[0-9a-f]{32}", pid), "匿名编号无效")
        if pid in seen:
            require(seen[pid] == encoded(data), "同一编号有不同答卷，请只保留最终导出")
            duplicates += 1
            continue
        seen[pid] = encoded(data)
        votes = data["ballots"]
        require(isinstance(votes, dict) and set(votes) == set(questions), "题目不符")
        personal = counts(arms)
        for name, row in votes.items():
            lookup = key["pairs"][name]
            require(set(row) == {"order", "opened", "played", "revealed", "art", "feel"}
                    and row["revealed"] is False and isinstance(row["order"], list)
                    and sorted(row["order"]) == sorted(lookup), f"{name} 题目顺序或揭晓状态不符")
            for attr in ("opened", "played"):
                values = row[attr]
                require(isinstance(values, list) and len(values) == 2 and all(type(v) is bool for v in values),
                        "操作记录无效")
            require(all(not p or o for p, o in zip(row["played"], row["opened"])), "操作与打开记录矛盾")
            require(row["feel"] is None or all(row["played"]), "需要操作过两款游戏才能投重玩票")
            for field in totals:
                pick = row[field]
                require(pick in (None, "A", "B", "tie"), "选项无效")
                group = lookup[row["order"]["AB".index(pick)]] if pick in ("A", "B") else pick or "skipped"
                for counter in (questions[name], totals, personal):
                    counter[field][group] += 1
        for field, row in personal.items():
            left, right = arms
            verdict = left if row[left] > row[right] else right if row[right] > row[left] else "tie"
            if row["skipped"] == len(questions):
                verdict = "skipped"
            individual[field][verdict] += 1
    return dict(study=key["study"], profiles=len(seen), duplicate_exports=duplicates,
                per_profile=individual, by_game=questions, ballots=totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("pack")
    build.add_argument("--root", type=Path, default=HERE.parents[2] / ".validation/fh19")
    build.add_argument("--pair", choices=PAIRS, default=PAIRS[0])
    build.add_argument("--out", type=Path, required=True)
    report = sub.add_parser("report")
    report.add_argument("--key", type=Path, required=True)
    report.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    if args.action == "pack":
        result = pack(args.root, args.out, args.pair)
        print(result["study"], len(result["pairs"]), args.out / "play.zip")
    else:
        paths = [p for path in args.files for p in (sorted(path.glob("*.json")) if path.is_dir() else [path])]
        result = summarize(read(args.key), map(read, paths))
        print(json.dumps(result, ensure_ascii=False, indent=2))
