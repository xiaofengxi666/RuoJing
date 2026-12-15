"""Recompute the paired estimates from the colocated public evidence. Standard library only."""
from collections import Counter
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from statistics import mean
import json
import sys

HERE = Path(__file__).resolve().parent
A, B, C = "source", "focus14", "free14"
TITLES = ("light", "parcel", "bell", "garden")
ASPECTS = ("art", "clarity", "storytelling", "feedback", "layout")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(test, message):
    if not test:
        raise ValueError(message)


def verify(root):
    for name, digest in read(root / "manifest.json").items():
        file = (root / name).resolve()
        require(file.is_relative_to(root.resolve()) and sha256(file.read_bytes()).hexdigest() == digest, name)


def pair(data, left, right):
    scores = {}
    for title in TITLES:
        records = [r for r in data["reviews"][title] if set(r["order"]) == {left, right}]
        require(Counter(tuple(r["order"]) for r in records) == Counter([(left, right), (right, left)]), title)
        per_game = {left: [], right: []}
        for r in records:
            for arm, side in zip(r["order"], "AB", strict=True):
                values = [r["assessment"][side][key] for key in ASPECTS]
                require(all(type(x) is int and 1 <= x <= 5 for x in values), title)
                per_game[arm].append(values)
        scores[title] = {arm: list(map(mean, zip(*rows))) for arm, rows in per_game.items()}
    totals = {t: [sum(s[left]), sum(s[right])] for t, s in scores.items()}
    delta = {key: mean(s[left][i] - s[right][i] for s in scores.values()) for i, key in enumerate(ASPECTS)}
    return dict(titles=totals, means=list(map(mean, zip(*totals.values()))), delta=delta)


def shortest(board):
    masks = [sum(1 << i for i in range(9) if abs(i // 3 - k // 3) + abs(i % 3 - k % 3) <= 1)
             for k in range(9)]
    for size in range(10):
        for indices in combinations(range(9), size):
            state = board
            for i in indices:
                state ^= masks[i]
            if state == 511:
                return size


def delivered(row):
    gates = row["gates"]
    return (row["status"] == "completed" and row["qa"] is True and len({x["id"] for x in gates}) == 11
            and all(x["status"] == "passed" for x in gates))


def study(data):
    games = data["games"]
    answer = {}
    for left, right in ((C, B), (C, A), (B, A)):
        answer[f"{left} vs {right}"] = pair(data, left, right)
    both = [t for t in TITLES if all(delivered(games[a][t]) and games[a][t]["usage_complete"] for a in (B, C))]
    answer["matched_titles"] = both
    for arm in (A, B, C):
        rows = games[arm]
        require(set(rows) == set(TITLES), arm)
        for title, row in rows.items():
            require(len(row["routes"]) == (5 if title in ("light", "parcel") else 3), title)
            require(all(r["revision"] == row["revision"] for r in row["routes"]), title)
        garden = [shortest(level["initial"]) for level in data["garden"][arm]]
        require(garden == [level["minimum"] for level in data["garden"][arm]], arm)
        answer[arm] = dict(
            official=None if arm == A else sum(delivered(row) for row in rows.values()),
            verified_routes=sum(r["final_ok"] for row in rows.values() for r in row["routes"]),
            offline_checks=sum(row["standalone"][device][-1] for row in rows.values() for device in ("desktop", "mobile")),
            first_tokens=sum(row["first"] for row in rows.values()),
            all_reported_tokens=sum(row["input"] + row["output"] for row in rows.values()),
            missing_usage=[t for t in TITLES if not rows[t]["usage_complete"]],
            pages=sum(row["pages"] for row in rows.values()),
            matched_tokens=sum(rows[t]["input"] + rows[t]["output"] for t in both),
            matched_seconds=round(sum(rows[t]["seconds"] for t in both), 2),
            matched_pages=sum(rows[t]["pages"] for t in both), garden=garden)
    for measure in ("first_tokens", "matched_tokens", "matched_seconds", "matched_pages"):
        answer["change_pct_" + measure] = round(100 * (answer[C][measure] / answer[B][measure] - 1), 2)
    return answer


if __name__ == "__main__":
    if "--verify" in sys.argv:
        verify(HERE.parent)
    print(json.dumps(study(read(HERE / "evidence.json")), ensure_ascii=False, indent=2))
