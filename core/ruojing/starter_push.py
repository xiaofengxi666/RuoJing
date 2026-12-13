"""Generate contrasting legal pushes from a small, closed warehouse."""
import ast
import hashlib
import json
import re
from collections import deque

from pydantic import BaseModel, ConfigDict, Field

from .starter_train import train_fork
from .web_rules import RuleSuite, read_rule_file, run_rule_worker


PUSH_KEY = "starter-push:"
BOARD = re.compile(r'''^const yard = (\[[ '#@$.\",]+\]);$''', re.M)
MOVES = {"U": "up", "R": "right", "D": "down", "L": "left"}
PARAMS = {"effort_limit", "move_cost", "push_cost", "strict_corners"}


class PushCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    puzzle: str = Field(pattern=r"^[0-9a-f]{64}$")


def _puzzle(game):
    source = read_rule_file(game, "src/main.js", 32768).replace("\r\n", "\n")
    header, separator, body = source.partition("\n});\n")
    if not separator or "await loadStarter({" not in header or "\nmount({" not in body:
        raise ValueError("Unsupported starter")
    raw, = BOARD.findall(body)
    board = ast.literal_eval(raw)
    if not 5 <= len(board) <= 12 or not all(isinstance(row, str) for row in board):
        raise ValueError("Unsupported board")
    width = len(board[0])
    cells = "".join(board)
    if (not 5 <= width <= 12 or (width - 2) * (len(board) - 2) > 24
            or board[0] != board[-1] or board[0] != "#" * width
            or any(not re.fullmatch(r"#[ @$.]+#", row) or len(row) != width for row in board[1:-1])
            or [cells.count(symbol) for symbol in "@$."] != [1, 2, 2]):
        raise ValueError("Expected a closed two-crate room")
    rows = json.loads(read_rule_file(game, "tuning.json", 8192))["parameters"]
    tuning = {row["id"]: row["value"] for row in rows}
    if (set(tuning) not in (PARAMS, PARAMS | {"train_limit"}) or len(rows) != len(tuning) or tuning["strict_corners"] != 1
            or ("train_limit" in tuning and (tuning["train_limit"] not in (1, 2)
                                            or tuning["move_cost"] != 1 or tuning["push_cost"] != 1))
            or any(type(value) is not int or not 1 <= value <= 48 for value in tuning.values())):
        raise ValueError("Unsupported tuning")
    identity = hashlib.sha256(json.dumps([board, tuning], sort_keys=True).encode()).hexdigest()
    return identity, body, board, tuning


def push_identity(game):
    try:
        identity, _, board, tuning = _puzzle(game)
        fork = (train_fork(board, tuning["effort_limit"], tuning["train_limit"])
                if "train_limit" in tuning else push_fork(board, tuning))
        return identity if fork else None
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, RecursionError):
        return None


def _walls(cells, offsets):
    return {offset: {index for index, symbol in enumerate(cells) if symbol != "#" and cells[index + offset] == "#"}
            for offset in offsets.values()}


def replay_targets(game, puzzle):
    identity, _, board, tuning = _puzzle(game)
    if identity != puzzle:
        return set(), {}
    width = len(board[0])
    cells = "".join(board)
    walls = _walls(cells, dict(U=-width, R=1, D=width, L=-1))
    squares = set().union(*(wall for wall in walls.values() if not any(cells[index] == "." for index in wall)))
    branches = train_fork(board, tuning["effort_limit"], tuning.get("train_limit", 0))
    spent = {path: state[2] for name, path, state, *_ in branches or () if name.endswith("spent")}
    return squares, spent


def _pushes(initial, cells, offsets, tuning, energy):
    pending = deque([(initial, "", 0, energy, ())])
    best = {initial: energy}
    while pending:
        state, path, pushes, remaining, history = pending.popleft()
        position, boxes = state
        for move, offset in offsets.items():
            target = position + offset
            if cells[target] == "#":
                continue
            pushing = target in boxes
            cost = tuning["push_cost" if pushing else "move_cost"]
            if remaining <= cost:
                continue
            moved = boxes
            if pushing:
                beyond = target + offset
                if cells[beyond] == "#" or beyond in boxes:
                    continue
                moved = boxes.difference([target]).union([beyond])
            other = target, moved
            if best.get(other, 0) >= remaining - cost:
                continue
            best[other] = remaining - cost
            visited = history + (boxes,) if pushing else history
            pending.append((other, path + move, pushes + int(pushing), remaining - cost, visited))
            if pushing:
                yield state, other, path + move, pushes + 1, remaining - cost, visited


def _route(name, moves, state, pushes, energy, goals, phase):
    first, second = sorted(state[1])
    expect = {"phase": phase, "steps": len(moves), "position": state[0], "pushes": pushes,
              "parked": len(state[1] & goals), "energy": energy, "crates.0": first, "crates.1": second}
    if len(state) == 3:
        expect["charge"] = state[2]
    return dict(name=name, actions=[MOVES[move] for move in moves], expect=expect)


def push_fork(board, tuning):
    width = len(board[0])
    cells = "".join(board)
    offsets = dict(U=-width, R=1, D=width, L=-1)
    goals = {index for index, symbol in enumerate(cells) if symbol == "."}
    initial = cells.index("@"), frozenset(index for index, symbol in enumerate(cells) if symbol == "$")
    walls = _walls(cells, offsets)
    attempts = 0
    starts = _pushes(initial, cells, offsets, tuning, tuning["effort_limit"])
    for parent, dead, path, pushes, left, before in starts:
        wall = walls[offsets[path[-1]]]
        if (not dead[1] <= wall or wall & goals
                or any(sum(box in edge for edge in walls.values()) != 1 for box in dead[1])):
            continue
        attempts += 1
        if attempts > 8:
            break
        available = left + tuning["push_cost"]
        for _, win, suffix, more, energy, after in _pushes(parent, cells, offsets, tuning, available):
            if (len(goals & win[1]) != 1 or not (new := win[1] & wall) or new & parent[1]
                    or win[1] in before or win[1] in after):
                continue
            added, = new
            removed, = goals - win[1]
            if cells[added] != " " or added % width == removed % width or added // width == removed // width:
                continue
            variant = list(cells)
            variant[removed], variant[added] = " ", "."
            contrast = ["".join(variant[start:start + width]) for start in range(0, len(cells), width)]
            return contrast, [removed, added], [
                _route("approach", path[:-1], parent, pushes - 1, available, win[1], "playing"),
                _route("joint", path, dead, pushes, left, win[1], "lost"),
                _route("recover", path[:-1] + suffix, win, pushes - 1 + more, energy, win[1], "won"),
                _route("disabled", path, dead, pushes, left, win[1], "playing"),
            ]


_ADAPTER = """
let current;
export function createState() { current = mounted.create(); return {}; }
export function step(previous, action) {
  if (previous.phase && previous.phase !== 'playing') return previous;
  current = mounted.step(current, action);
  return {...mounted.inspect(current), phase: current.phase || 'playing',
          crates: [...current.crates].sort((left, right) => left - right)};
}
"""


async def _replay(body, tuning, routes):
    source = "let mounted; const production = null; function mount(api) { mounted = api; }\n"
    source += "const tuning = " + json.dumps(tuning) + ";\n" + body + _ADAPTER
    suite = RuleSuite(seed=0, routes=routes).model_dump(exclude_none=True)
    response = await run_rule_worker(dict(source=source, suite=suite))
    return response["routes"]


async def probe_pushes(game, puzzle):
    identity, body, board, tuning = _puzzle(game)
    if identity != puzzle:
        raise ValueError("Board or tuning changed")
    if "train_limit" in tuning:
        limit = tuning["effort_limit"]
        if not (branches := train_fork(board, limit, tuning["train_limit"])):
            return dict(status="unsupported")
        goals = {index for index, cell in enumerate("".join(board)) if cell == "."}
        routes = [_route(name, path, state, count, limit - len(path), goals, phase)
                  for name, path, state, count, phase in branches]
        details = dict(kind="train")
    else:
        if not (fork := push_fork(board, tuning)):
            return dict(status="unsupported")
        variant, change, routes = fork
        body = BOARD.sub(lambda _: "const yard = " + json.dumps(variant) + ";", body)
        details = dict(dock=change)
    enabled = [route for route in routes if not route["name"].endswith("disabled")]
    disabled = [route for route in routes if route["name"].endswith("disabled")]
    results = await _replay(body, tuning, enabled)
    results.extend(await _replay(body, dict(tuning, strict_corners=0), disabled))
    failures = []
    for route, result in zip(enabled + disabled, results, strict=True):
        if not result.get("repeatable") or result.get("name") != route["name"]:
            raise ValueError("Non-repeatable puzzle replay")
        if not result["passed"]:
            check = next(item for item in result["checks"] if not item["passed"])
            actual = check.get("actual")
            if type(actual) is not int and actual not in ("playing", "lost", "won"):
                actual = "unknown"
            failures.append(dict(case=route["name"], field=check["path"], expected=check["expected"], actual=actual))
    paths = {route["name"]: "".join(action[0].upper() for action in route["actions"]) for route in routes}
    return dict(status="failed" if failures else "passed", **details, paths=paths, failures=failures)


async def check_pushes(ctx, args):
    store = ctx.services.storage
    async with ctx.lane("engine"):
        if ctx.project["engine"] != "web" or store.game_revision(ctx.project_id) != args.revision:
            raise ValueError("Puzzle revision changed")
        report = await probe_pushes(store.game_dir(ctx.project_id), args.puzzle)
        if store.game_revision(ctx.project_id) != args.revision:
            raise ValueError("Puzzle revision changed")
        return dict(report, revision=args.revision, puzzle=args.puzzle)
