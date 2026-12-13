"""Plan and score offline Web game comparisons without requiring any product's private test API."""
import argparse
import random
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .benchmark import save
from .benchmark_data import benchmark_directory
from .playtest_assets import read_json, source_revision
from .quality_blind_review import copy_blind_game, score_ballots
from .storage import safe_join
from .template_catalog import source_names


PRODUCTS = ("ruojing", "codex", "claude-code", "gemini-cli")
BRIEF = "交付可离线运行的 Web 游戏，入口 index.html。桌面和手机均能实际操作、完成一局并重开。"


class Limits(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    suite: Literal["web-quality-v1", "web-transfer-v1"] = "web-quality-v1"
    case: str | None = None
    repeats: int = Field(default=2, ge=1, le=20)
    seconds: int = Field(gt=0)
    cost: float = Field(gt=0)
    currency: str = Field(pattern="^[A-Z]{3}$")


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    status: Literal["submitted", "failed"]
    version: str = Field(min_length=1)
    model: str = Field(min_length=1)
    seconds: float = Field(ge=0)
    cost: float = Field(ge=0)
    desktop: bool | None
    mobile: bool | None
    choice: bool | None
    evidence: str = Field(min_length=1)


def _prompts(limits):
    suite = read_json(benchmark_directory() / f"{limits.suite}.json")
    prompts = {case["id"]: case["prompt"] + BRIEF for case in suite["cases"]
               if limits.case is None or case["id"] == limits.case}
    if not prompts:
        raise ValueError(f"题集 {limits.suite} 不含指定题目 {limits.case}")
    return prompts


def _jobs(prompts, repeats):
    return {f"{case}-{repeat}-{product}": (case, repeat, product)
            for repeat in range(1, repeats + 1) for case in prompts for product in PRODUCTS}


def plan(output, limits):
    prompts = _prompts(limits)
    jobs = _jobs(prompts, limits.repeats)
    output.mkdir(parents=True, exist_ok=False)
    save(output / "prompts.json", prompts)
    save(output / "limits.json", limits.model_dump())
    order = list(jobs)
    random.SystemRandom().shuffle(order)
    save(output / "runs.json", {name: dict(status="pending", version="", model="", seconds=None, cost=None,
         desktop=None, mobile=None, choice=None, evidence="") for name in order})
    return len(order)


def _entries(root, limits, prompts):
    jobs = _jobs(prompts, limits.repeats)
    records = read_json(root / "runs.json")
    if not isinstance(records, dict) or records.keys() != jobs.keys():
        raise ValueError("必须登记全部计划任务，失败或超时也不能删行")
    entries = {}
    for name, job in jobs.items():
        try:
            record = Record.model_validate(records[name])
        except ValueError as error:
            raise ValueError(f"{name} 的运行或费用记录不完整：{error}") from error
        passed = False
        revision = None
        if record.status == "submitted" and record.seconds <= limits.seconds and record.cost <= limits.cost:
            checks = (record.desktop, record.mobile, record.choice)
            if None in checks:
                raise ValueError(f"{name} 须先独立核对双端完整流程和玩法选择")
            passed = all(checks)
            if passed:
                game = safe_join(root, f"runs/{name}/game")
                if not (game / "index.html").is_file():
                    raise ValueError(f"{name} 缺少游戏入口")
                source_names(game)
                revision = source_revision(game)
        entries[job] = dict(name=name, passed=passed, revision=revision, **record.model_dump())
    return entries


def prepare(root, output, seed=None):
    limits = Limits.model_validate(read_json(root / "limits.json"))
    prompts = read_json(root / "prompts.json")
    if prompts != _prompts(limits):
        raise ValueError("题目与当前冻结题集不一致")
    entries = _entries(root, limits, prompts)
    pairs = [(case, repeat, product) for case, repeat, product in entries if product != PRODUCTS[0]]
    randomizer = random.Random(seed)
    randomizer.shuffle(pairs)
    output.mkdir(parents=True, exist_ok=False)
    inbox = output / "review"
    public, key = [], []
    for index, (case, repeat, product) in enumerate(pairs, 1):
        candidate = entries[case, repeat, PRODUCTS[0]]
        opponent = entries[case, repeat, product]
        identity = f"pair-{index:03}"
        row = dict(id=identity, case=case, repeat=repeat, opponent=product)
        key.append(row)
        if not candidate["passed"] or not opponent["passed"]:
            row["automatic"] = "candidate" if candidate["passed"] else "baseline" if opponent["passed"] else "tie"
            continue
        row["candidate_slot"] = randomizer.choice(("A", "B"))
        games = {}
        for slot in ("A", "B"):
            entry = candidate if row["candidate_slot"] == slot else opponent
            game = safe_join(root, f"runs/{entry['name']}/game")
            destination = inbox / identity / slot
            if destination.resolve().is_relative_to(game):
                raise ValueError("盲评输出目录不能位于参赛游戏内")
            copy_blind_game(game, destination, entry["revision"], entry["name"])
            games[slot] = f"{identity}/{slot}/index.html"
        public.append(dict(id=identity, prompt=prompts[case], games=games))
    save(inbox / "pairs.json", public)
    save(output / "votes.json", {row["id"]: {} for row in public})
    save(output / "blind-key.json", dict(limits=limits.model_dump(), prompts=prompts, runs=list(entries.values()), pairs=key))
    return len(public)


def score(root):
    key, votes = read_json(root / "blind-key.json"), read_json(root / "votes.json")
    limits = Limits.model_validate(key["limits"])
    pairs = key["pairs"]
    jobs = _jobs(key["prompts"], limits.repeats)
    expected = {job for job in jobs.values() if job[2] != PRODUCTS[0]}
    runs = {record["name"]: record for record in key["runs"]}
    if (key["prompts"] != _prompts(limits) or len(pairs) != len(expected)
            or len(key["runs"]) != len(jobs) or runs.keys() != jobs.keys()
            or {(row["case"], row["repeat"], row["opponent"]) for row in pairs} != expected
            or {row["id"] for row in pairs} != {f"pair-{index:03}" for index in range(1, len(pairs) + 1)}):
        raise ValueError("盲评对照表不完整或重复")
    playable = {row["id"] for row in pairs if "automatic" not in row}
    if not isinstance(votes, dict) or votes.keys() - playable:
        raise ValueError("投票仅允许双方都通过独立验收的已知配对")
    for row in pairs:
        sides = [runs[f"{row['case']}-{row['repeat']}-{product}"] for product in (PRODUCTS[0], row["opponent"])]
        outcomes = tuple(side["passed"] for side in sides)
        automatic = {(True, False): "candidate", (False, True): "baseline", (False, False): "tie"}.get(outcomes)
        if row.get("automatic") != automatic or (automatic is None) != (row["id"] in playable):
            raise ValueError("配对计分与交付记录不符")
        if row["id"] in playable:
            for slot in ("A", "B"):
                game = safe_join(root / "review", f"{row['id']}/{slot}")
                source_names(game)
                entry = sides[0] if row["candidate_slot"] == slot else sides[1]
                if source_revision(game) != entry["revision"]:
                    raise ValueError(f"{row['id']} 的盲评作品已变化")
    delivery = {}
    for product in PRODUCTS:
        records = [runs[name] for name, job in jobs.items() if job[2] == product]
        delivery[product] = dict(planned=len(records), passed=sum(row["passed"] for row in records),
            over_budget=sum(row["cost"] > limits.cost or row["seconds"] > limits.seconds for row in records),
            total_seconds=sum(row["seconds"] for row in records), total_cost=sum(row["cost"] for row in records))
    reports = {}
    for opponent in PRODUCTS[1:]:
        group = [row for row in pairs if row["opponent"] == opponent]
        manual = [row for row in group if row["id"] in playable]
        ballots = score_ballots(manual, {row["id"]: votes.get(row["id"], {}) for row in manual})
        results = {row["id"]: row["result"] for row in ballots["results"]}
        outcomes = Counter(row.get("automatic") or results[row["id"]] for row in group)
        complete = not outcomes["unreviewed"]
        reports[opponent] = dict(pairs=len(group), wins=outcomes["candidate"], losses=outcomes["baseline"],
            ties=outcomes["tie"], unreviewed=outcomes["unreviewed"], win_rate=outcomes["candidate"] / len(group) if complete else None,
            both_playable=dict(pairs=len(manual), wins=ballots["candidate"], losses=ballots["baseline"], ties=ballots["tie"],
                               win_rate=ballots["win_rate"] if complete else None, results=ballots["results"]))
    return dict(complete=all(not group["unreviewed"] for group in reports.values()), limits=key["limits"],
                delivery=delivery, opponents=reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("plan")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--suite", default="web-quality-v1", choices=("web-quality-v1", "web-transfer-v1"))
    create.add_argument("--case", help="仅为指定题目建立四组先导对照，省略时使用全题集")
    create.add_argument("--seconds", type=int, required=True)
    create.add_argument("--cost", type=float, required=True)
    create.add_argument("--currency", required=True)
    create.add_argument("--repeats", type=int, default=2)
    collect = commands.add_parser("prepare")
    collect.add_argument("--input", type=Path, required=True)
    collect.add_argument("--output", type=Path, required=True)
    evaluate = commands.add_parser("score")
    evaluate.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "plan":
            limits = Limits(suite=args.suite, case=args.case, seconds=args.seconds, cost=args.cost,
                            currency=args.currency, repeats=args.repeats)
            print(f"{plan(args.output, limits)} 项任务待执行，未调用任何模型")
        elif args.command == "prepare":
            print(f"{prepare(args.input, args.output)} 对作品待盲评，仅分享 review 目录")
        else:
            result = score(args.input)
            save(args.input / "results.json", result)
            print("投票齐全" if result["complete"] else "投票不足，保留缺评项")
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
