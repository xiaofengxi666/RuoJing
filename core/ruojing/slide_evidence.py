"""Browser evidence for a turn spent waiting versus an immediate first slide."""
import asyncio
import hashlib
import json
import time

from PIL import Image, ImageChops


SLIDE_INSTRUCTIONS = (
    "两路同一开局首次向右滑行。A 在 choice-result 紧前用真实等待键或按钮（label=wait-turn），B 直接滑。"
    "__ruojingInspect() 从开局起返回 mapId（同一底图固定）、tileId、非负整数 turn 和 slides、布尔 sliding。"
    "等待只推进一回合且原地不滑，滑行也推进一回合，停稳才置 sliding=false。"
    "在真实可见的每个格子标 data-rj-tile=该格固定ID，在实际角色元素标 data-rj-player；"
    "角色中心落在所在格内，棋盘布局固定。运行时将自动保留选择前及等待后的帧。"
)


def slide_contract(requirement):
    return requirement.get("wait_turn") is True and requirement.get("metric") == "tileId"


def slide_frames(steps):
    marker = next((index for index, step in enumerate(steps) if step.label == "choice-result"), None)
    if marker is None:
        return set()
    waiting = marker > 0 and steps[marker - 1].label == "wait-turn"
    return set(range(marker - 1 - int(waiting), marker + 1))


def validate_slide_steps(scenario, branch, index):
    steps = scenario.steps
    waits = [number for number, step in enumerate(steps) if step.label == "wait-turn"]
    if waits != ([index - 1] if branch == "A" else []):
        raise ValueError(f"{scenario.name} 仅 A 在首次右滑紧前需要一次 wait-turn")
    for number in [*waits, index]:
        step = steps[number]
        if step.action not in {"key", "click", "touch"} or step.hold or step.allow_blocked:
            raise ValueError(f"{scenario.name} {step.label} 需要单次真实按键、点击或触屏输入")
    if steps[index].expect.operator == "unchanged":
        raise ValueError(f"{scenario.name} 首次向右滑行必须改变所在格")
    reserved = slide_frames(steps) | {len(steps) - 1} | {pos for pos, step in enumerate(steps) if step.capture}
    if len(reserved - {-1}) > 7:
        raise ValueError(f"{scenario.name} 请为选择前和等待后的画面预留关键帧（共最多七张）")


BOARD = """(() => {
  const players = document.querySelectorAll('[data-rj-player]');
  const tiles = document.querySelectorAll('[data-rj-tile]');
  const visible = node => node.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}) &&
    !node.closest('[data-rj-hud]');
  if (players.length !== 1 || !visible(players[0]) || tiles.length < 2 || tiles.length > 1024) return null;
  const player = players[0].getBoundingClientRect();
  const centerX = player.x + player.width / 2, centerY = player.y + player.height / 2;
  if (player.width < 4 || player.height < 4 || centerX < 0 || centerY < 0 ||
      centerX >= innerWidth || centerY >= innerHeight) return null;
  const layout = new Map();
  let tile = null;
  for (const cell of tiles) {
    const id = cell.dataset.rjTile, rect = cell.getBoundingClientRect();
    if (!id || id.length > 120 || layout.has(id) || rect.width < 4 || rect.height < 4) return null;
    layout.set(id, [rect.left, rect.top, rect.right, rect.bottom].map(Math.round));
    if (rect.left <= centerX && centerX < rect.right && rect.top <= centerY && centerY < rect.bottom) {
      if (tile !== null || !visible(cell)) return null;
      tile = id;
    }
  }
  if (tile === null) return null;
  return {tile, box:layout.get(tile), layout:[...layout].sort()};
})()"""


def _changed(before, after, box):
    left, top, right, bottom = box
    region = (max(0, left), max(0, top), min(after.width, right), min(after.height, bottom))
    if region[0] >= region[2] or region[1] >= region[3]:
        return False
    delta = ImageChops.difference(before.crop(region).convert("RGB"), after.crop(region).convert("RGB"))
    return sum(delta.convert("L").histogram()[16:]) >= max(4, delta.width * delta.height * .01)


async def capture_board(cdp, output, frames):
    frame = frames[-1]
    board = await cdp.evaluate(BOARD)
    if not board:
        return
    layout = board.pop("layout")
    board["layout"] = hashlib.sha256(json.dumps(layout).encode()).hexdigest()
    frame["slide_board"] = board
    if frame["label"] not in {"choice-result", "strategy-move"} or len(frames) < 2:
        return
    previous = frames[-2]
    if not (origin := previous.get("slide_board")):
        return
    with Image.open(output / previous["file"]) as before, Image.open(output / frame["file"]) as after:
        board["changed"] = all(_changed(before, after, cell["box"]) for cell in (origin, board))


async def settle_slide(cdp, observe):
    deadline = time.monotonic() + 2
    previous = None
    while True:
        observation = await cdp.evaluate(observe)
        state = observation.get("state")
        if not isinstance(state, dict) or "sliding" not in state:
            return observation
        landed = state.get("sliding") is False and state.get("slides") != 0
        sample = (state.get("tileId"), state.get("turn"), state.get("slides")) if landed else None
        if sample is not None and previous == sample:
            return observation
        if time.monotonic() >= deadline:
            observation["slide_timeout"] = True
            return observation
        previous = sample
        await asyncio.sleep(.1)


def _snapshot(state):
    if not isinstance(state, dict) or state.get("sliding") is not False:
        return None
    for key in ("mapId", "tileId"):
        value = state.get(key)
        if type(value) is not int and not (isinstance(value, str) and value.strip()):
            return None
    if any(type(state.get(key)) is not int or state[key] < 0 for key in ("turn", "slides")):
        return None
    return {key: state[key] for key in ("mapId", "tileId", "turn", "slides")}


def slide_problem(record, branch, marker):
    steps = record.get("steps", [])
    index = marker.get("step")
    waiting = branch == "A"
    if type(index) is not int or not int(waiting) <= index < len(steps):
        return "缺少首次滑行的完整操作记录"
    seed = record.get("capture_environment", {}).get("seed")
    if type(seed) is not int or seed != record.get("scenario", {}).get("seed"):
        return "实际回放种子与保存路线不符"
    start = index - 1 - int(waiting)
    frames = {frame.get("step_index"): frame for frame in record.get("screenshots", []) if not frame.get("sequence")}
    states, boards = [], []
    for number in range(start, index + 1):
        frame = frames.get(number, {})
        entry = steps[number] if number >= 0 else {}
        observation = (record.get("initial") if number < 0 else entry.get("observation")) or {}
        state = _snapshot(observation.get("state"))
        if not state or observation.get("slide_timeout") or state != _snapshot(frame.get("state")):
            return f"步骤 {number} 缺少稳定且与截图一致的 mapId、tileId、turn、slides 和 sliding=false"
        board = frame.get("slide_board") or {}
        if board.get("tile") != str(state["tileId"]) or not board.get("layout") or len(board.get("box", [])) != 4:
            return f"步骤 {number} 画面中 data-rj-player 所在的 data-rj-tile 与 tileId 不符或不可见"
        if states:
            if entry.get("blocked_input") or _snapshot(entry.get("before_slide_input")) != states[-1]:
                return f"步骤 {number} 输入被阻止或操作前局面已改变"
            if state["mapId"] != states[0]["mapId"] or board["layout"] != boards[0]["layout"]:
                return f"步骤 {number} 底图或格子布局改变，不能比较滑行落点"
        states.append(state)
        boards.append(board)
    first, origin, landing = states[0], states[-2], states[-1]
    if first["slides"] != 0:
        return "选择前已经滑行，必须从首次滑行开始比较"
    if waiting and (frames[index - 1].get("label") != "wait-turn" or origin != dict(first, turn=first["turn"] + 1)):
        return "wait-turn 必须原地推进一回合，不能移动、滑行或只改变 HUD"
    if (landing["slides"] != 1 or landing["turn"] != origin["turn"] + 1 or landing["tileId"] == origin["tileId"]
            or marker.get("previous") != origin["tileId"] or marker.get("actual") != landing["tileId"]):
        return "choice-result 必须记录第一次滑行结束后的真实落点和回合变化"
    _, top, right, bottom = boards[-2]["box"]
    dest_left, dest_top, _, dest_bottom = boards[-1]["box"]
    if dest_left < right or not top <= (dest_top + dest_bottom) / 2 < bottom:
        return "首次滑行必须在同一行向右移动"
    if boards[-1].get("changed") is not True:
        return "滑行起点和落点的截图未同时发生可见变化"
    return ""


def slide_pair_problem(records):
    if len(records) != 2:
        return "缺少双路线开局证据"
    openings = []
    for record, offset in zip(records, (2, 1)):
        frames = record.get("screenshots", [])
        marker = next((frame.get("step_index") for frame in frames if frame.get("label") == "choice-result"), None)
        if type(marker) is not int:
            return "缺少首次滑行关键帧"
        opening = next((frame for frame in frames if frame.get("step_index") == marker - offset), {})
        seed = record.get("capture_environment", {}).get("seed")
        state = _snapshot(opening.get("state"))
        layout = opening.get("slide_board", {}).get("layout")
        if type(seed) is not int or not state or not layout:
            return "缺少开局种子、棋盘或角色状态"
        openings.append((seed, state, layout))
    if openings[0] != openings[1]:
        return "A/B 必须从相同种子、底图、回合和起点开始选择"
    return ""
