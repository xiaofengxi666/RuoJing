"""Prepare blinded, playable pairs and score independently recorded votes."""
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from .benchmark import save
from .playtest_assets import read_json, source_revision
from .storage import IGNORED_DIRS, safe_join
from .template_catalog import source_names


def prepare_blind(report_file: Path, output: Path, seed: int | None = None):
    report = read_json(report_file, limit=32_000_000)
    if report.get("mode") != "live" or not report.get("completed") or not report.get("pairs"):
        raise ValueError("盲评需要已记录两组结果的真实生成报告")
    records = {(row["case"], row["repeat"], row["arm"]): row for row in report["records"]}
    pairs = list(report["pairs"])
    if (report.get("planned") != 2 * len(pairs) or len(records) != 2 * len(pairs)
            or len({(row["case"], row["repeat"]) for row in pairs}) != len(pairs)
            or not all(row["comparable"] for row in pairs)):
        raise ValueError("盲评要求每对都有同一初始版本的两组运行")

    randomizer = random.Random(seed)
    randomizer.shuffle(pairs)
    inbox = output / "review"
    inbox.mkdir(parents=True, exist_ok=False)
    public, private = [], []
    for index, pair in enumerate(pairs, start=1):
        case, repeat = pair["case"], pair["repeat"]
        identity = f"pair-{index:03}"
        order = ["baseline", "candidate"]
        randomizer.shuffle(order)
        entries = {}
        for slot, arm in zip(("A", "B"), order):
            side = records[case, repeat, arm]
            generation = side.get("generation", {})
            entries[slot] = None
            if not generation.get("game"):
                continue
            folder = safe_join(report_file.parent, side["folder"])
            game = safe_join(folder, generation["game"])
            if not (game / "index.html").is_file():
                continue
            source_names(game)
            if source_revision(game) != generation.get("final_revision"):
                raise ValueError(f"{case} 第 {repeat} 次生成的工程版本已变化")
            destination = inbox / identity / slot
            # Copy only the standalone game tree. Run logs and arm names stay with the administrator.
            shutil.copytree(game, destination, ignore=shutil.ignore_patterns(*IGNORED_DIRS), symlinks=True)
            if source_revision(destination) != generation["final_revision"]:
                raise ValueError(f"{case} 第 {repeat} 次生成的工程复制后版本不一致")
            entries[slot] = f"{identity}/{slot}/index.html"
        public.append(dict(id=identity, case=case, games=entries))
        private.append(dict(id=identity, case=case, repeat=repeat, candidate_slot=("A", "B")[order.index("candidate")],
                            baseline_cost=records[case, repeat, "baseline"].get("cost"),
                            candidate_cost=records[case, repeat, "candidate"].get("cost")))
    save(inbox / "pairs.json", public)
    save(output / "blind-key.json", private)
    save(output / "votes.json", {row["id"]: {} for row in public})
    return len(public)


def score_blind(key: Path, votes_file: Path):
    pairs, votes = read_json(key), read_json(votes_file)
    if not isinstance(pairs, list) or not isinstance(votes, dict):
        raise ValueError("盲评需要版本映射数组和逐对投票对象")
    indexed = {pair["id"]: pair for pair in pairs}
    if len(indexed) != len(pairs) or len({(pair["case"], pair["repeat"]) for pair in pairs}) != len(pairs):
        raise ValueError("盲评版本映射含重复样本")
    if set(votes) - indexed.keys():
        raise ValueError("投票含未知盲评编号")
    totals = Counter(candidate=0, baseline=0, tie=0, unreviewed=0)
    by_case = defaultdict(Counter)
    rows = []
    for identity, pair in indexed.items():
        decisions = votes.get(identity, {})
        candidate = pair["candidate_slot"]
        if candidate not in {"A", "B"} or not isinstance(decisions, dict) or any(
                not name.strip() or value not in ("A", "B", "tie") for name, value in decisions.items()):
            raise ValueError(f"{identity} 需要评审姓名及 A、B 或 tie 投票")
        if len({name.strip().casefold() for name in decisions}) != len(decisions):
            raise ValueError(f"{identity} 的评审姓名重复")
        choices = Counter(decisions.values())
        majority = next((slot for slot, count in choices.items() if count * 2 > len(decisions)), "tie")
        outcome = ("unreviewed" if len(decisions) < 3 else "tie" if majority == "tie" else
                   "candidate" if majority == candidate else "baseline")
        totals[outcome] += 1
        by_case[pair["case"]][outcome] += 1
        rows.append(dict(id=identity, case=pair["case"], repeat=pair["repeat"], reviewers=len(decisions),
                         result=outcome, baseline_cost=pair.get("baseline_cost"), candidate_cost=pair.get("candidate_cost")))
    wins = totals["candidate"]
    rate = wins / len(rows) if rows else None
    return dict(pairs=len(rows), **totals, win_rate=rate, by_case=dict(by_case), results=rows,
                accepted=len(rows) >= 20 and not totals["unreviewed"] and wins * 10 >= 7 * len(rows))
