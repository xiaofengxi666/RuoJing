"""Offline audit of the 2026-12-13 Web game comparison, using only the Python standard library."""
import argparse
import hashlib
import itertools
import json
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import mean


HERE = Path(__file__).resolve().parent
CASES = {"light": "守灯人", "parcel": "留在站台的伞", "bell": "雨落铜铃", "garden": "晴日花田"}
GROUPS = {"new3": "首轮", "new4": "复验", "holdout": "新增题"}
ASPECTS = ("art", "clarity", "storytelling", "feedback", "layout")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def score_pair(group, records):
    """Keep paired units. Reversed presentations within a title are never independent samples."""
    require([record["order"] for record in records] == [["source", group], [group, "source"]], "未按原计划换序")
    points = defaultdict(list)
    for record in records:
        for side, version in zip("AB", record["order"]):
            row = record["assessment"][side]
            scores = [row[key] for key in ASPECTS]
            require(all(type(n) is int and 1 <= n <= 5 for n in scores), "五项分数必须在 1 到 5 之间")
            points[version].append(scores)
    first, control = points[group], points["source"]
    totals = [(sum(a), sum(b)) for a, b in zip(first, control)]
    return {
        "orders": totals,
        "ruojing": mean(x for x, _ in totals),
        "codex": mean(y for _, y in totals),
        "by_aspect": {k: mean(a[i] - b[i] for a, b in zip(first, control)) for i, k in enumerate(ASPECTS)},
    }


def board_after(board, pos):
    """Top left is bit zero. The orthogonal cross is an involution."""
    mask = sum(1 << i for i in range(9) if abs(i // 3 - pos // 3) + abs(i % 3 - pos % 3) <= 1)
    return board ^ mask


def flower_paths(board):
    # The nine switches commute. Pressing the same cell twice cancels, so no shortest path needs duplicates.
    solutions = []
    for size in range(10):
        for path in itertools.combinations(range(9), size):
            end = board
            for cell in path:
                end = board_after(end, cell)
            if end == 511:
                solutions.append([cell + 1 for cell in path])
    return solutions


def check_garden(levels):
    require(len(levels) == 3, "需要三关")
    depths = []
    for level in levels:
        labels = level["labels"]
        require(len(labels) == 9 and all(s.endswith(("花苞", "盛开")) for s in labels), "缺少公开棋盘")
        board = sum(1 << i for i, x in enumerate(labels) if x.endswith("盛开"))
        paths = flower_paths(board)
        require(paths and board == level["initial"] and len(paths) == level["sets"], "初盘或解的数量不符")
        depth = len(paths[0])
        require(0 < depth == level["minimum"] == len(level["route"]), "最短步数不符")
        require(sorted(level["route"]) in paths, "实测路线未能复现")
        depths.append(depth)
    return depths


def fleets(version):
    """Equal weight per permitted order, independent of the unknown order of previous games."""
    if version == "source":
        routes = {s for d in range(1, 5) for s in itertools.permutations((1, 2, 3, 4, d))
                  if s[0] != 1 and s[0] != s[1]}
        return sorted(routes), (1, 2, 1, 1)
    if version == "new3":
        routes = [s for s in itertools.product(range(1, 6), repeat=5) if max(s) - min(s) >= 3]
        return routes, (2, 4, 2, 3)
    if version == "new4":
        return sorted(set(itertools.permutations((1, 4, 3, 1, 5)))), (2, 4, 2, 2)
    raise ValueError(version)


def lighthouse(version, initial):
    routes, (start, capacity, cost, refill) = fleets(version)
    legal = []
    for actions in itertools.product((False, True), repeat=5):
        fuel = start
        for lit in actions:
            if lit and fuel < cost:
                break
            fuel = fuel - cost if lit else min(fuel + refill, capacity)
        else:
            legal.append(actions)

    def play(row):
        def score(forecast):
            saved, fuel = 0, start
            for idx, ships in enumerate(row):
                if fuel >= cost and (not forecast or idx == 4 or fuel >= 2 * cost or ships >= row[idx + 1]):
                    fuel -= cost
                    saved += ships
                else:
                    fuel = min(fuel + refill, capacity)
            return saved

        best = max(sum(n for n, on in zip(row, actions) if on) for actions in legal)
        return {"read": score(True), "greedy": score(False), "best": best, "total": sum(row)}

    def informed(look):
        # A player who knows the complete distribution and remembers all previous observations.
        @lru_cache(None)
        def optimal(night, fuel, indices):
            if night == 5:
                return 0
            groups = defaultdict(list)
            for i in indices:
                groups[routes[i][night:night + 1 + look]].append(i)
            value = 0
            for visible, possible in groups.items():
                pool = tuple(possible)
                dark = optimal(night + 1, min(capacity, fuel + refill), pool)
                lit = 0
                if fuel >= cost:
                    lit = len(pool) * visible[0] + optimal(night + 1, fuel - cost, pool)
                value += max(dark, lit)
            return value

        return optimal(0, start, tuple(range(len(routes)))) / len(routes)

    require(tuple(initial) in routes, "首局超出规则")
    scores = [play(row) for row in routes]
    return {
        "first": play(initial), "orders": len(routes), "legal": len(legal),
        "better": sum(x["read"] > x["greedy"] for x in scores),
        "worse": sum(x["read"] < x["greedy"] for x in scores),
        "optimal": sum(x["read"] == x["best"] for x in scores),
        "known_no_preview": round(informed(0), 4), "known_preview": round(informed(1), 4),
    }


def study(data):
    output = {"comparisons": {}, "lighthouse": {}, "garden": {}, "generation": {}}
    require(set(data["reviews"]) == set(GROUPS), "批次不符")
    require(set(data["games"]) == {"source", *GROUPS}, "工程批次不符")
    for group in GROUPS:
        pairs = {case: score_pair(group, obs) for case, obs in data["reviews"][group].items()}
        require(set(pairs) == ({"garden"} if group == "holdout" else {"light", "parcel", "bell"}), "题数不符")
        orders = [order for pair in pairs.values() for order in pair["orders"]]
        output["comparisons"][group] = {
            "pairs": pairs,
            "presentations": {"wins": sum(a > b for a, b in orders), "ties": sum(a == b for a, b in orders),
                              "losses": sum(a < b for a, b in orders)},
            "ruojing": round(mean(p["ruojing"] for p in pairs.values()), 3),
            "codex": round(mean(p["codex"] for p in pairs.values()), 3),
            "by_aspect": {k: round(mean(p["by_aspect"][k] for p in pairs.values()), 3) for k in ASPECTS},
        }
    for version in ("source", "new3", "new4"):
        score = lighthouse(version, data["lighthouse"][version]["ships"])
        for name in ("read", "greedy", "best"):
            require(data["lighthouse"][version][name] == score["first"][name], "单局分数不符")
        output["lighthouse"][version] = score
    for version in ("source", "holdout"):
        output["garden"][version] = check_garden(data["garden"][version])
    standalone = []
    for version, games in data["games"].items():
        require(set(games) == set(CASES if version == "source" else data["reviews"][version]), "工程缺失或多余")
        for case, item in games.items():
            attempts = item["routes"]
            require(len(attempts) == (5 if case in ("light", "parcel") else 3), "回放数不符")
            require(len({a["name"] for a in attempts}) == len(attempts), "回放重复")
            require({x["device"] for x in attempts} == {"desktop", "mobile", "compact"}, "回放设备不完整")
            require(all(a["revision"] == item["revision"] for a in attempts), "回放版本不符")
            require(all(type(a[k]) is bool for a in attempts for k in ("first_ok", "final_ok")), "回放结果不符")
            require(set(item["standalone"]) == {"desktop", "mobile"}, "单文件设备不完整")
            for runs in item["standalone"].values():
                require(isinstance(runs, list) and runs and all(type(x) is bool for x in runs), "单文件结果不符")
                standalone.append(runs)
            checks = [a["final_ok"] for a in attempts]
            output["generation"][version + "/" + case] = {
                "status": item["status"], "passed": item["qa"],
                "total_tokens": item["input"] + item["output"], "usage_complete": item["usage_complete"],
                "routes": len(checks), "first": sum(a["first_ok"] for a in attempts), "final": sum(checks)}
    all_games = list(output["generation"].values())
    output["replays"] = {
        "original": {key: sum(game[key] for game in all_games) for key in ("routes", "first", "final")},
        "standalone": {"routes": len(standalone), "first": sum(r[0] for r in standalone),
                       "final": sum(r[-1] for r in standalone)},
    }
    # Compare the same three titles. The service interruption in new3 makes its usage incomplete.
    costs = output["three_title_costs"] = {}
    for group in ("source", "new4"):
        games = [data["games"][group][case] for case in data["reviews"]["new4"]]
        require(all(g["usage_complete"] is True for g in games), "不能用缺失的用量比较成本")
        costs[group] = {"tokens": sum(g["input"] + g["output"] for g in games),
                        "seconds": round(sum(g["seconds"] for g in games), 2)}
    costs["ratio"] = {k: round(costs["new4"][k] / costs["source"][k], 4) for k in ("tokens", "seconds")}
    return output


def verify(root):
    manifest = read(root / "manifest.json")
    require(isinstance(manifest, dict) and {"index.html", "study/evidence.json", "study/analyze.py"} <= set(manifest),
            "研究包清单缺少必要文件")
    for name, sha256 in manifest.items():
        path = (root / name).resolve()
        require(path.is_relative_to(root.resolve()), "目录之外的文件")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == sha256, f"文件变化或不完整 {name}")
    return len(manifest)


def votes(data, files):
    """Count one eligible vote per page instance and pair. A page is not a unique participant."""
    lookup = {}
    for series, group in data["reviews"].items():
        for case in group:
            for version in ("source", series):
                digest = data["games"][version][case]["portable"]
                lookup[digest] = (version, case)
    counts = Counter()
    seen = set()
    for file in files:
        rows = read(file)
        require(type(rows.get("format")) is int and rows["format"] == 1 and isinstance(rows.get("results"), list),
                "记录格式不符")
        ballot = rows.get("ballot")
        require(isinstance(ballot, str) and re.fullmatch("[a-f0-9]{32}", ballot), "选择记录缺少随机编号")
        require(ballot not in seen, f"同一试玩页导出了多份记录，请只保留一份 {file}")
        seen.add(ballot)
        used = set()
        for row in rows["results"]:
            hashes = row.get("hashesAB")
            require(isinstance(hashes, list) and len(hashes) == 2 and
                    all(isinstance(sha, str) and sha in lookup for sha in hashes), "不是本批次的试玩文件")
            pair = [lookup[sha] for sha in hashes]
            require(len(pair) == 2 and pair[0][1] == pair[1][1] and pair[0][0] != pair[1][0], "版本配对不符")
            versions = [v for v, _ in pair]
            require("source" in versions, "缺少对照组")
            series = next(v for v in versions if v != "source")
            case = pair[0][1]
            require(row["title"] == CASES[case] and row["round"] == (2 if series == "new4" else 1), "题面不符")
            require((series, case) not in used, "同一次导出含重复选择")
            used.add((series, case))
            vote = row["preference"]
            require(vote in ("A", "B", "tie"), "选择未知")
            if row["beforeAnyRevealForTitle"] is not True or row["bothOpenedBeforeVote"] is not True:
                vote = "excluded"
            elif vote != "tie":
                vote = versions["AB".index(vote)]
            counts["/".join((series, case, vote))] += 1
    return dict(sorted(counts.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--verify", type=Path, help="研究包解压目录")
    parser.add_argument("--votes", type=Path, nargs="+", help="从本地试玩页导出的 JSON")
    args = parser.parse_args()
    data = read(HERE / "evidence.json")
    result = study(data)
    if args.verify:
        result["verified_files"] = verify(args.verify)
    if args.votes:
        result["votes"] = votes(data, args.votes)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    for key, comparison in result["comparisons"].items():
        print(GROUPS[key], "若境", round(comparison["ruojing"], 2), "Codex", round(comparison["codex"], 2))
    for version, game in result["lighthouse"].items():
        print(version, "读预告比有油就点更好", game["better"], "/", game["orders"], "最优", game["optimal"])
    for version, steps in result["garden"].items():
        print(version, "花田最短步数", *steps)
    for mode, counts in result["replays"].items():
        print(mode, "首测通过", counts["first"], "复核后通过", counts["final"], "总数", counts["routes"])
    print("复验三题用量与耗时比", result["three_title_costs"]["ratio"])
    for key in ("verified_files", "votes"):
        if key in result:
            print(key, result[key])


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
