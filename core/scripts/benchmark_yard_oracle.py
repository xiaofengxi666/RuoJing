"""Independent reachability checks for the two-crate Salt Yard starter."""
import ast
import json
import re
from collections import defaultdict, deque

from ruojing.rule_worker import load_rule_module

MOVES = {"U": "up", "R": "right", "D": "down", "L": "left"}
YARD = re.compile(r"^const yard = (\[.*?\]);$", re.M)
HOLDOUT = ["#######", "#   . #", "# $   #", "# $ . #", "#@    #", "#######"]
LIMIT = 30


def layout(source):
    match, = YARD.findall(source)
    return ast.literal_eval(match)


def change_map(source, board):
    layout(source)
    return YARD.sub(lambda match: f"const yard = {json.dumps(board)};", source)


class Yard:
    def __init__(self, board, *, train_limit=None):
        self.board = board
        width = len(board[0])
        cells = ''.join(board)
        self.offsets = dict(U=-width, R=1, D=width, L=-1)
        self.floor = {index for index, cell in enumerate(cells) if cell != '#'}
        self.goals = frozenset(index for index, cell in enumerate(cells) if cell == '.')
        self.initial = (cells.index('@'), frozenset(index for index, cell in enumerate(cells) if cell == '$'))
        if train_limit is not None:
            self.initial += (train_limit,)
        self.paths = {self.initial: ''}
        previous = defaultdict(list)
        pending = deque([self.initial])
        while pending:
            state = pending.popleft()
            if state[1] == self.goals:
                continue
            for move in MOVES:
                other = self.step(state, move)
                if state == other:
                    continue
                previous[other].append(state)
                if other not in self.paths:
                    self.paths[other] = self.paths[state] + move
                    pending.append(other)
        self.distance = {state: 0 for state in self.paths if state[1] == self.goals}
        pending = deque(self.distance)
        while pending:
            state = pending.popleft()
            for parent in previous[state]:
                if parent not in self.distance:
                    self.distance[parent] = self.distance[state] + 1
                    pending.append(parent)
        if self.initial not in self.distance:
            raise ValueError('Unsolvable starting board')

    def step(self, state, move):
        position, boxes, *charge = state
        offset = self.offsets[move]
        target = position + offset
        if target not in self.floor:
            return state
        if target in boxes:
            beyond = target + offset
            if beyond in boxes:
                if not charge or not charge[0]:
                    return state
                charge[0] -= 1
                beyond += offset
            if beyond not in self.floor:
                return state
            boxes = boxes.difference([target]).union([beyond])
        return (target, boxes, *charge)

    def counters(self, state):
        return dict(charge=state[2]) if len(state) == 3 else {}

    def solve(self, state):
        suffix = ''
        while self.distance[state]:
            move = next(move for move in MOVES if self.distance.get(self.step(state, move)) == self.distance[state] - 1)
            suffix += move
            state = self.step(state, move)
        return suffix

    def pushes(self):
        """One shortest legal prefix per solvable player/box position, then every possible push."""
        for state, path in self.paths.items():
            if state not in self.distance or state[1] == self.goals or len(path) + self.distance[state] > LIMIT:
                continue
            for move in MOVES:
                other = self.step(state, move)
                if other[1] == state[1] or len(path) + 1 >= LIMIT:
                    continue
                if other not in self.distance:
                    yield path + move, 'lost', other
                elif len(path) + 1 + self.distance[other] <= LIMIT:
                    yield path + move, 'won' if other[1] == self.goals else 'playing', other

    def trace(self, path, *, strict=True):
        state = self.initial
        steps = pushes = 0
        for move in path:
            other = self.step(state, move)
            steps += int(other != state)
            pushes += int(other[1] != state[1])
            state = other
            phase = 'won' if state[1] == self.goals else 'lost' if steps >= LIMIT or strict and state not in self.distance else 'playing'
            yield dict(position=state[0], crates=sorted(state[1]), steps=steps, pushes=pushes,
                       parked=len(state[1] & self.goals), energy=LIMIT - steps, phase=phase, **self.counters(state))
            if phase != 'playing':
                break


def simulator(source, tuning):
    """Run the mounted create/step functions unchanged, without the browser-only loader."""
    _, separator, body = source.partition('\n});\n')
    if not separator or not YARD.search(body):
        raise ValueError('Unsupported Salt Yard module')
    module = 'let game; const production = null; function mount(spec) {game = spec;}\n'
    module += 'const tuning = ' + json.dumps(tuning) + ';\n' + body + '''
export function replay(inputs, strict) {
  tuning.strict_corners = strict;
  let state = game.create();
  const observations = [];
  for (const action of JSON.parse(inputs)) {
    state = game.step(state, action);
    const phase = state.phase || 'playing';
    observations.push({...game.inspect(state), crates:[...state.crates].sort((left,right) => left-right), phase});
    if (phase !== 'playing') break;
  }
  return JSON.stringify(observations);
}
'''
    context, _ = load_rule_module(module)
    replay = context.eval('__bindRules.replay')

    def play(path, *, strict=True):
        return json.loads(replay(json.dumps([MOVES[move] for move in path]), int(strict)))

    return play


def mismatch(expected, actual):
    for index, (goal, seen) in enumerate(zip(expected, actual), 1):
        for key, value in goal.items():
            if type(seen.get(key)) is not type(value) or seen[key] != value:
                return dict(step=index, field=key, expected=value, actual=seen.get(key))
    if len(expected) != len(actual):
        return dict(step=min(len(expected), len(actual)) + 1, field='length', expected=len(expected), actual=len(actual))


def audit_rules(source, tuning):
    yard = Yard(layout(source), train_limit=tuning.get('train_limit'))
    play = simulator(source, tuning)
    counts = dict(lost=0, playing=0, won=0)
    failures = []
    for path, phase, state in yard.pushes():
        counts[phase] += 1
        if issue := mismatch(list(yard.trace(path)), play(path)):
            failures.append(dict(path=path, phase=phase, **issue))
    guards = [('UD' * 15, True), ('LL' + yard.solve(yard.initial), True),
              (next(path for path, phase, state in yard.pushes() if phase == 'lost'), False)]
    if 'train_limit' in tuning:
        blocked = next(path + move for state, path in yard.paths.items() for move, offset in yard.offsets.items()
                       if not state[2] and state in yard.distance and state[1] != yard.goals
                       and state[0] + offset in state[1] and state[0] + 2 * offset in state[1]
                       and state[0] + 3 * offset in yard.floor)
        guards.append((blocked, True))
    for path, strict in guards:
        if issue := mismatch(list(yard.trace(path, strict=strict)), play(path, strict=strict)):
            failures.append(dict(path=path, phase='guard', strict=strict, **issue))
    extra = 0
    if 'train_limit' in tuning:
        for charge in range(3):
            if charge == tuning['train_limit']:
                continue
            variant = Yard(yard.board, train_limit=charge)
            route = variant.solve(variant.initial)
            replay = simulator(source, dict(tuning, train_limit=charge))
            if issue := mismatch(list(variant.trace(route)), replay(route)):
                failures.append(dict(path=route, phase='guard', train_limit=charge, **issue))
            extra += 1
    return dict(states=len(yard.paths), solvable=len(yard.distance), pushes=counts, guards=len(guards) + extra,
                failures=failures, passed=not failures)
