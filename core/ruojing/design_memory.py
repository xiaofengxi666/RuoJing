"""Local, opt-in evidence book. Only fixed vocabulary and counts reach the maker."""
import re
from collections import Counter
from contextlib import closing
from typing import Annotated, Literal

from pydantic import Field

from .design_lab import AXES, Concept, Data, digest
from .design_trial import DIMENSIONS, MIN_EXPOSED, ORDERS, PROBE, Answers, Ballot, performance, verified_studies
from .playtest_assets import read_json
from .storage import _write_json

BOOK = "design-lab/book.json"
SHA = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SCOPE = re.compile(r"翻灯|熄灯|点灯解谜|灯阵|联动.{0,8}(?:格|棋盘|解谜)|(?:格子|九宫格|棋盘).{0,10}(?:联动|翻转|亮灭)|lights? out", re.I)
OBJECTIVES = {"clarity": "预判联动", "feel": "看清操作后的变化", "art": "画面与故事协调", "again": "愿意再玩"}
RISKS = {"links": "检查玩家会不会把相邻刻线误读为整排翻转",
         "feedback": "检查玩家会不会把上一步的描边误认成下一步提示",
         "finale": "先教会两次联动可以抵消，留意末关反复点暗格后的退出，不把继续意愿当成留存",
         "shape": "检查缩小后能否认出同一物件的两种状态",
         "story": "检查未过关的玩家是否仍能理解目标"}


class Performance(Data):
    first: bool
    cleared: int = Field(ge=0, le=3)
    moves: int = Field(ge=1, le=240)
    final_played: bool = False


class Observation(Data):
    fingerprint: SHA
    variant: Literal["A", "B"]
    plays: list[Performance] = Field(min_length=2, max_length=2)
    answers: Answers


class Study(Data):
    game: Concept
    axis: Literal["links", "feedback", "shape", "story", "finale"]
    votes: dict[SHA, Observation] = Field(default_factory=dict, max_length=100)


class Book(Data):
    version: Literal[1] = 1
    studies: dict[SHA, Study] = Field(default_factory=dict)


def load_book(home):
    path = home / BOOK
    return Book.model_validate(read_json(path, limit=16000000)) if path.is_file() else Book()


def summarize(study):
    primary = AXES[study.axis][1]
    arms = ("variant", "control")
    choices = {key: dict.fromkeys((*arms, "tie"), 0) for key in DIMENSIONS}
    orders = {slot: Counter(total=0, exposed=0, variant=0, control=0, tie=0) for slot in ORDERS}
    behavior = {arm: Counter(starts=0, first_correct=0, cleared=0, finished=0, moves=0) for arm in arms}
    finale = study.axis == "finale"
    for vote in study.votes.values():
        order = orders[vote.variant]
        order["total"] += 1
        exposed = all(play.final_played and play.cleared >= 2 if finale else play.cleared for play in vote.plays)
        order["exposed"] += int(exposed)
        if not finale or exposed:
            for key, answer in vote.answers.model_dump().items():
                pick = "tie" if answer == "tie" else "variant" if answer == vote.variant else "control"
                choices[key][pick] += 1
                if key == primary:
                    order[pick] += 1
        for slot, play in zip(ORDERS, vote.plays):
            stats = behavior["variant" if slot == vote.variant else "control"]
            if slot == "A":
                stats["starts"] += 1
                stats["first_correct"] += int(play.first)
            stats["cleared"] += play.cleared
            stats["finished"] += int(play.cleared == 3)
            stats["moves"] += play.moves
    outcome = "unreviewed" if not study.votes else "insufficient"
    reasons = []
    if min(group["exposed"] for group in orders.values()) >= MIN_EXPOSED:
        outcome = "mixed"
        for preferred, other in (arms, arms[::-1]):
            if not all(group[preferred] * 2 > group["exposed" if finale else "total"] for group in orders.values()):
                continue
            best, alternative = behavior[preferred], behavior[other]
            delta = best["first_correct"] * alternative["starts"] - alternative["first_correct"] * best["starts"]
            if delta < 0 or (primary == "clarity" and not delta):
                reasons.append("first_correct")
            reasons.extend(key for key in ("cleared", "finished") if best[key] < alternative[key])
            reasons.extend(key for key, counts in choices.items() if counts[preferred] < counts[other])
            outcome = "tradeoff" if reasons else preferred
            break
    needed = {order: max(0, MIN_EXPOSED - values["exposed"]) for order, values in orders.items()}
    return dict(title=study.game.title, rule=study.game.rule, axis=study.axis, primary=primary, needed=needed,
                hypothesis=study.game.hypothesis, risk=study.game.risk, ballots=len(study.votes),
                orders=orders, preferences=choices, behavior=behavior, outcome=outcome, guardrails=reasons)


def report(book):
    studies = {identity: summarize(study) for identity, study in book.studies.items()}
    lessons = []
    for axis in AXES:
        reviewed = [row for row in studies.values() if row["axis"] == axis
                    and row["outcome"] not in ("unreviewed", "insufficient")]
        if {row["rule"] for row in reviewed} != {"cross", "diagonal"}:
            continue
        outcomes = {row["outcome"] for row in reviewed}
        if outcomes in ({"variant"}, {"control"}):
            primary = AXES[axis][1]
            picks = {arm: sum(row["preferences"][primary][arm] for row in reviewed)
                     for arm in ("variant", "control", "tie")}
            lessons.append(dict(axis=axis, prefer=reviewed[0]["outcome"], studies=len(reviewed),
                                ballots=sum(picks.values()), picks=picks))
    return dict(studies=studies, lessons=lessons)


def collect_ballots(trial, home):
    from .runtime.rollout import RunLease

    verified = {identity: (game, axis, tickets) for identity, game, axis, tickets in verified_studies(trial)}
    with closing(RunLease((home / BOOK).parent)):
        book = load_book(home)
        for identity, (game, axis, _) in verified.items():
            study = book.studies.setdefault(identity, Study(game=game, axis=axis))
            if study.game != game or study.axis != axis:
                raise ValueError("已登记的实验与回放版本不一致")
        for path in sorted((trial / "inbox").glob("*.json")):
            ballot = Ballot.model_validate(read_json(path, limit=8192))
            if ballot.study not in verified or ballot.ticket == PROBE:
                raise ValueError("实验未知或为自动回放答卷")
            game, axis, tickets = verified[ballot.study]
            if ballot.ticket not in tickets:
                raise ValueError("非本实验邀请")
            study = book.studies[ballot.study]
            variant = tickets[ballot.ticket]
            item = Observation(fingerprint=digest(ballot.model_dump()), variant=variant,
                               answers=ballot.answers, plays=performance(game, ballot.traces, axis, variant))
            existing = study.votes.setdefault(digest(ballot.ticket), item)
            if existing != item:
                raise ValueError("同一邀请出现冲突答卷，本批未写入")
        active = [digest([item.axis, item.game.rule, [sorted(level.presses) for level in item.game.levels]])
                  for item in book.studies.values() if item.votes]
        if len(active) != len(set(active)):
            raise ValueError("同一设计已有答卷，不把重发邀请当作独立样本")
        result = report(book)
        _write_json(home / BOOK, book.model_dump())
        _write_json((home / BOOK).with_name("summary.json"), result)
        return result


def player_lessons(home, prompt):
    if not SCOPE.search(prompt):
        return []
    try:
        lessons = report(load_book(home))["lessons"]
    except (OSError, ValueError, RecursionError):
        return []
    priorities = {"finale": r"末关|难度|关卡|策略|逐关|最后一关", "feedback": r"操作|手感|响应|反馈|打击感",
                  "shape": r"美术|画面|剪影|风格", "links": r"预判|引导|教学|新手", "story": r"剧情|叙事|故事"}
    lessons.sort(key=lambda item: not re.search(priorities[item["axis"]], prompt))
    lines = []
    for lesson in lessons[:2]:
        action, primary = AXES[lesson["axis"]]
        direction = "可先试" if lesson["prefer"] == "variant" else "慎用"
        picks = lesson["picks"]
        lines.append(f"{direction}「{action}」：{lesson['studies']} 款九格联动谜题共 {lesson['ballots']} 份匿名答卷，"
                     f"「{OBJECTIVES[primary]}」改版/原版/平票为 {picks['variant']}/{picks['control']}/{picks['tie']}。"
                     f"{RISKS[lesson['axis']]}。")
    return lines
