"""A bounded, screen-driven player. The policy never receives a game object, solution or DOM."""
import base64
from collections import Counter, deque
from io import BytesIO
from random import Random
from typing import Annotated, Literal

from PIL import Image, ImageFilter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .example_tuning import TuningRevision
from .playtesting import KEYS, PlayStep

WIDTH, HEIGHT = 960, 640
CELLS = 12 * 8
Profile = Literal["curious", "calibrated", "unsteady"]
ACTIONS = set(KEYS) | {f"cell-{i}" for i in range(CELLS)}
DEFAULTS = ["Space", "Enter", "ArrowRight", "ArrowUp", "ArrowLeft", "ArrowDown", "KeyR"]
HOLD = (80, 150, 300, 500, 800)
GAP = (0, 150, 350, 700, 1200)
# Only aggregates cross the API. A complete from-start recording can contain
# more actions than the independent 64-step regression route format.
MAX_SAMPLE_INPUTS = 512


Frequency = Annotated[int, Field(ge=0, le=MAX_SAMPLE_INPUTS, strict=True)]
Buckets = Annotated[list[Frequency], Field(min_length=5, max_length=5)]


class Calibration(TuningRevision):
    # Aggregated on the device. No route, score, position history, text or game state.
    consent: bool = Field(strict=True)
    sample_id: str = Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")
    actions: dict[str, Frequency] = Field(min_length=1, max_length=len(ACTIONS))
    holds: Buckets
    gaps: Buckets
    action_holds: dict[str, Buckets] | None = Field(None, max_length=len(ACTIONS))
    repeats: int = Field(ge=0, le=MAX_SAMPLE_INPUTS - 1, strict=True)

    @model_validator(mode="after")
    def valid_sample(self):
        n = sum(self.actions.values())
        if not self.consent:
            raise ValueError("仅在试玩者同意后，才能保存校准统计。")
        if (not 1 <= n <= MAX_SAMPLE_INPUTS or any(k not in ACTIONS or v <= 0 for k, v in self.actions.items())
                or min(*self.holds, *self.gaps) < 0 or sum(self.holds) != n or sum(self.gaps) != n - 1
                or not 2 * max(self.actions.values()) - n - 1 <= self.repeats <= n - len(self.actions)):
            raise ValueError("操作分布、时长或重复次数不一致。")
        # Check both margins. Older clients only submitted a single pooled histogram.
        rows = self.action_holds
        if rows is not None and (rows.keys() != self.actions.keys()
                or any(sum(row) != self.actions[action] for action, row in rows.items())
                or [sum(column) for column in zip(*rows.values(), strict=True)] != self.holds):
            raise ValueError("分动作时长与操作次数或总时长分布不一致。")
        return self


class TwinRequest(TuningRevision):
    profile: Profile
    steps: int = Field(10, ge=3, le=32, strict=True)
    seed: int = Field(123, ge=0, le=4294967295, strict=True)


class Habits(BaseModel):
    samples: int = 0
    actions: dict[str, int] = {}
    holds: list[int] = [0] * 5
    gaps: list[int] = [0] * 5
    action_holds: dict[str, list[int]] = Field(default_factory=dict)
    repeats: int = 0

    def include(self, sample):
        self.samples += 1
        self.actions = dict(Counter(self.actions) + Counter(sample.actions))
        self.holds = [x + y for x, y in zip(self.holds, sample.holds, strict=True)]
        self.gaps = [x + y for x, y in zip(self.gaps, sample.gaps, strict=True)]
        self.repeats += sample.repeats
        for key, counts in (sample.action_holds or {}).items():
            existing = self.action_holds.get(key, [0] * len(HOLD))
            self.action_holds[key] = [x + y for x, y in zip(existing, counts, strict=True)]

    def sample_action(self, rng: Random, previous: str | None):
        # Independent draws already repeat with probability sum(p_i ** 2).
        # Mix that sampler with a persistent or maximally switching transition
        # to match the requested repeat rate without skewing key frequencies.
        actions, counts = list(self.actions), list(self.actions.values())
        transitions = sum(self.gaps)
        if previous in self.actions and transitions and len(actions) > 1:
            total = sum(counts)
            independent = sum((count / total) ** 2 for count in counts)
            target = self.repeats / transitions
            if target > independent and rng.random() < (target - independent) / (1 - independent):
                return previous
            minimum = max(0, 2 * max(counts) / total - 1)
            if target < independent and rng.random() < (independent - target) / (independent - minimum):
                # Rotate a random point of the previous key's interval by half
                # the probability mass. Only a majority key can overlap itself.
                rng.shuffle(actions)
                offset = sum(self.actions[k] for k in actions[:actions.index(previous)])
                point = (offset + rng.random() * self.actions[previous] + total / 2) % total
                for action in actions:
                    point -= self.actions[action]
                    if point < 0:
                        return action
        return rng.choices(actions, [self.actions[k] for k in actions])[0]


class Sensation(BaseModel):
    action: str
    hold_ms: int
    gap_ms: int
    screen: int
    changed: bool
    novel: bool
    sound: bool
    via_memory: bool = False


class Session(BaseModel):
    profile: Profile
    seed: int
    steps: list[Sensation]
    outcome: Literal["won", "lost", "unknown"]
    stop: Literal["budget", "stuck"]
    samples: int
    picture: str = Field(max_length=100000)


class TwinResult(BaseModel):
    revision: str
    habits: Habits = Habits()
    rounds: int = 0
    screens: int = 0
    trials: list[Session] = Field(default_factory=list, max_length=6)


class Transition(BaseModel):
    """A visual transition observed during simulation. Never populated from a human recording."""
    screen: int = Field(ge=0, lt=160)
    hold: int
    x: int
    y: int


class Memory(TwinResult):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(default_factory=list, max_length=300)
    # Low-resolution luminance impressions and visit counts, scoped to one game revision.
    impressions: list[str] = Field(default_factory=list, max_length=160)
    visits: dict[str, dict[str, int]] = {}
    effects: dict[str, int] = {}
    links: dict[str, dict[str, Transition]] = {}
    salient: dict[str, list[str]] = {}

    def point_towards_untried(self, screen, remaining):
        # Prefer a short, observed path, leaving at least one input for exploration.
        # Re-plan after every frame instead of assuming an action always works.
        seen = {screen}
        queue = deque([(screen, None, 0)])
        while queue:
            here, first, depth = queue.popleft()
            if depth + 1 >= remaining:
                continue
            for action, edge in self.links.get(str(here), {}).items():
                if edge.screen in seen:
                    continue
                seen.add(edge.screen)
                start = first or (action, edge)
                tried = self.visits.get(f"curious:{edge.screen}", {})
                options = (*DEFAULTS, *self.habits.actions, *self.salient.get(str(edge.screen), []))
                if any(not tried.get(option) for option in options):
                    return start
                queue.append((edge.screen, start, depth + 1))
        return None

    def connect(self, before, after, action, step):
        edges = self.links.setdefault(str(before), {})
        # Forget a stale prediction, including a now unresponsive button.
        edges.pop(action, None)
        if before != after:
            if len(edges) >= 12:
                edges.pop(next(iter(edges)))
            edges[action] = Transition(screen=after, hold=step.duration_ms, x=int(step.x), y=int(step.y))

    def migrate(self, revision):
        if self.revision != revision:
            return Memory(revision=revision, habits=self.habits, ids=self.ids)
        return self

    def add(self, sample):
        if sample.sample_id not in self.ids:
            if len(self.ids) >= 300:
                raise ValueError("校准已达 300 段，请清除旧统计后再校准。")
            self.ids.append(sample.sample_id)
            self.habits.include(sample)

    def register(self, raw):
        # Ignore subpixel animation and compression noise. The code is a visual
        # cluster, not a claim that every distinct game state was reached.
        best = None
        for i, encoded in enumerate(self.impressions):
            data = base64.b64decode(encoded)
            differences = [abs(x - y) for x, y in zip(data, raw, strict=True)]
            # Local HUD changes (a small timer or an ending caption) can be
            # invisible in the frame average. Also compare the strongest cells.
            delta = max(sum(differences), sum(sorted(differences, reverse=True)[:6]) * 40)
            if best is None or delta < best[0]:
                best = (delta, i)
        if best and (best[0] <= len(raw) * 1.25 or len(self.impressions) >= 160):
            return best[1], False
        self.impressions.append(base64.b64encode(raw).decode())
        self.screens = len(self.impressions)
        return self.screens - 1, True


def perception(png):
    with Image.open(BytesIO(png)) as image:
        if image.size != (WIDTH, HEIGHT):
            raise ValueError("探索视口发生变化，无法核对画面。")
        # Salient regions are derived from painted edges, including canvas.
        grey = image.convert("L")
        edges = grey.resize((240, 160)).filter(ImageFilter.FIND_EDGES)
        edge_map = edges.crop((1, 1, 239, 159)).resize((12, 8), Image.Resampling.BOX)
        scores = edge_map.tobytes()
        cells = sorted(range(CELLS), key=lambda i: -scores[i])[:6]
        return grey.resize((32, 20), Image.Resampling.BOX).tobytes(), [f"cell-{i}" for i in cells if scores[i] > 4]


def thumbnail(png):
    with Image.open(BytesIO(png)) as image, BytesIO() as out:
        image.convert("RGB").resize((360, 240)).save(out, "JPEG", quality=70)
        return base64.b64encode(out.getvalue()).decode()


class Player:
    def __init__(self, memory: Memory, request: TwinRequest):
        self.memory = memory
        self.profile = request.profile
        if self.profile == "calibrated" and not memory.habits.samples:
            raise ValueError("还没有经授权的校准样本，请先录制一段试玩。")
        self.seed = (request.seed + memory.rounds) % 2**32
        self.random = Random(self.seed)
        self.steps = []
        self.idle = 0
        self.limit = request.steps
        self.via_memory = False

    def choose(self, screen, cells):
        habits = self.memory.habits
        self.via_memory = False
        self.memory.salient[str(screen)] = cells[:6]
        history = self.memory.visits.setdefault(f"{self.profile}:{screen}", {})
        candidates = list(dict.fromkeys([*DEFAULTS, *cells, *habits.actions]))
        if self.profile == "curious":
            # Prefer untried actions in this screen before exploiting earlier changes.
            def utility(action):
                changed = self.memory.effects.get(action, 0)
                return (1 + min(1.5, changed * .15)) / (1 + history.get(action, 0)) ** 1.5
            fresh = [a for a in candidates if not history.get(a)]
            known = not fresh and self.memory.point_towards_untried(screen, self.limit - len(self.steps))
            if known:
                action, edge = known
                self.via_memory = True
                history[action] = min(1_000_000, history.get(action, 0) + 1)
                click = action.startswith("cell-")
                step = PlayStep(label=action, action="click" if click else "key", key="Enter" if click else action,
                                duration_ms=edge.hold, x=edge.x, y=edge.y)
                return action, step, 0
            candidates = fresh or candidates
            weights = [utility(a) for a in candidates]
            action = self.random.choices(candidates, weights)[0]
        else:
            if habits.samples and (self.profile == "calibrated" or self.random.random() < .58):
                action = habits.sample_action(self.random, self.steps[-1].action if self.steps else None)
            else:
                action = self.random.choice(candidates)
        if self.profile == "unsteady" and self.random.random() < .28:
            action = self.random.choice(candidates)
        learned = self.profile != "curious" and habits.samples
        # A held jump and a tap on the start button often have very different timings.
        weights = habits.action_holds.get(action, habits.holds)
        hold = self.random.choices(HOLD, weights)[0] if learned else self.random.choice(HOLD[:3])
        gap = self.random.choices(GAP, habits.gaps)[0] if learned and self.steps and sum(habits.gaps) else 0
        if self.profile == "unsteady":
            gap += self.random.randint(90, 350)
            hold = max(60, hold + self.random.randint(-80, 140))
        history[action] = min(1_000_000, history.get(action, 0) + 1)
        if action.startswith("cell-"):
            cell = int(action[5:])
            x, y = cell % 12, cell // 12
            # Try different points within a region on subsequent visits.
            radius = min(30, 6 * (history[action] - 1))
            step = PlayStep(label=action, action="click", x=x * 80 + 40 + self.random.randint(-radius, radius),
                            y=y * 80 + 40 + self.random.randint(-radius, radius), duration_ms=hold if learned else 100)
        else:
            step = PlayStep(label=action, action="key", key=action, duration_ms=hold)
        return action, step, gap

    def record(self, choice, before, after, novel, sound):
        action, step, gap = choice
        self.memory.connect(before, after, action, step)
        changed = before != after or sound
        self.idle = 0 if changed else self.idle + 1
        if changed:
            self.memory.effects[action] = min(1_000_000, self.memory.effects.get(action, 0) + 1)
        self.steps.append(Sensation(action=action, hold_ms=step.duration_ms, gap_ms=gap,
                                     screen=after, changed=changed, novel=novel, sound=sound, via_memory=self.via_memory))

    def finish(self, png, outcome):
        item = Session(profile=self.profile, seed=self.seed, steps=self.steps, outcome=outcome,
                       stop="stuck" if self.idle >= 8 else "budget", samples=self.memory.habits.samples, picture=thumbnail(png))
        self.memory.rounds += 1
        self.memory.trials = [item, *self.memory.trials[:5]]
