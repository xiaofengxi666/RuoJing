"""Find equal warehouse positions separated by one decisive tandem push."""
from collections import deque


def _branches(start, offsets, floor, goals, limit):
    queue = deque([(start, "", 0)])
    visited = {start}
    while queue:
        state, path, pushes = queue.popleft()
        worker, crates, charge = state
        if crates == goals or len(path) == limit:
            continue
        for move, offset in offsets.items():
            target = worker + offset
            if target not in floor:
                continue
            moved = crates
            tandem = False
            if target in crates:
                tandem = target + offset in crates
                if tandem and not charge:
                    continue
                moved = frozenset(box + offset if tandem or box == target else box for box in crates)
                if not moved <= floor:
                    continue
            other = target, moved, charge - int(tandem)
            if other in visited:
                continue
            visited.add(other)
            count = pushes + int(moved != crates)
            queue.append((other, path + move, count))
            yield other, path + move, count, state


def train_fork(board, limit, train_limit=1):
    """Prove the loss geometrically and both escape routes by actual forward search."""
    if train_limit not in (1, 2) or limit < 2:
        return None
    cells = "".join(board)
    width = len(board[0])
    offsets = dict(U=-width, R=1, D=width, L=-1)
    floor = {index for index, cell in enumerate(cells) if cell != "#"}
    goals = {index for index in floor if cells[index] == "."}
    start = cells.index("@"), frozenset(index for index in floor if cells[index] == "$"), train_limit
    reached = {state: (path, pushes, parent) for state, path, pushes, parent in
               _branches(start, offsets, floor, goals, limit - 1)}

    def win_from(state, remaining):
        return next(((end, suffix, count) for end, suffix, count, _ in
                     _branches(state, offsets, floor, goals, remaining) if end[1] == goals), None)

    primary = _contrast(reached, floor, goals, width, limit, win_from, train_limit)
    if train_limit == 1 or not primary:
        return primary
    last = _contrast(reached, floor, goals, width, limit, win_from, 1)
    return primary + [("last_" + name, *details) for name, *details in last or ()]


def _contrast(reached, floor, goals, width, limit, win_from, required):
    attempts = 0
    for spent, (path, count, parent) in reached.items():
        worker, crates, charge = spent
        fresh = worker, crates, required
        if charge != required - 1 or crates == goals or crates == parent[1] or fresh not in reached:
            continue
        left, right = sorted(crates)
        if right - left not in (1, width):
            continue
        across = width if right - left == 1 else 1
        band = {box + shift * (right - left) for box in crates for shift in range(-charge, charge + 1)} & floor
        if not any(all(box + side not in floor for box in band) for side in (across, -across)):
            continue
        if not any({box + required * shift for box in crates} == goals for shift in (right - left, left - right)):
            continue
        attempts += 1
        if attempts > 12:
            break
        other, pushes, _ = reached[fresh]
        rescue = win_from(fresh, limit - len(other))
        escape = win_from(parent, limit - len(path) + 1) if rescue else None
        if rescue and escape:
            return [
                ("approach", path[:-1], parent, count - 1, "playing"),
                ("spent", path, spent, count, "lost"),
                ("fresh", other, fresh, pushes, "playing"),
                ("rescue", other + rescue[1], rescue[0], pushes + rescue[2], "won"),
                ("escape", path[:-1] + escape[1], escape[0], count - 1 + escape[2], "won"),
                ("disabled", path, spent, count, "playing"),
            ]
