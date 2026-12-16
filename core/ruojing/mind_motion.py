"""Schedule the existing last two GameMind burst samples during an idle wait.

Times are screenshot request offsets from sample one. A nearby animation is a
clock hint only. It cannot tell us which object moved or whether a handoff worked.
"""
import asyncio
import time


# Do not transport page text, selectors or keyframes. Infinite loops, suspended
# players and reverse animations cannot provide a useful end for this action.
_ANIMATIONS = """(() => {
  try {
    return document.getAnimations().slice(0,64).flatMap(a => {
      const rate = a.playbackRate, now = a.currentTime, end = a.effect?.getComputedTiming()?.endTime;
      if (a.playState !== 'running' || !Number.isFinite(now) || !Number.isFinite(end)
          || !(rate > 0) || now < 0 || now >= end) return [];
      return [[Math.round(now/rate), Math.round(end/rate)]];
    });
  } catch { return []; }
})()"""


def idle_window(steps, index, reload_before):
    """No holds, intervening actions, page resets or extra steps."""
    if index + 1 < len(steps):
        wait = steps[index + 1]
        return (wait.action == "wait" and not wait.hold and wait.at_ms is None
                and wait.label != reload_before and wait.duration_ms >= 400)
    return False


def _plan(animations, now, wait_ms):
    # Only use a finite animation that could have started with this press or
    # release. Leave room for the screenshot to return before the next action.
    end_limit = now + wait_ms - 100
    candidates = []
    for pair in animations[:64] if isinstance(animations, list) else ():
        if not (isinstance(pair, list) and len(pair) == 2 and all(
                type(n) in (int, float) and 0 <= n <= 10000 for n in pair)):
            continue
        age, duration = pair
        start = now - age
        if (400 <= duration <= 2400 and age < duration and -80 <= start <= 300
                and start + duration + 60 <= end_limit):
            candidates.append((start + duration, duration))
    if candidates:
        end, duration = max(candidates)
        # Third shot near the late handoff, fourth just after the predicted end.
        return "animation", [round(end - .28 * duration), round(end + 60)]
    length = min(2400, wait_ms)
    return "wait", [round(.60 * length), round(.93 * length)]


async def capture_tail(cdp, frames, wait_ms, started, capture):
    """Begin after release, finish by the adjacent wait. Never dispatch another input."""
    origin = frames[0]["elapsed_ms"]

    def now():
        return round(1000 * (time.monotonic() - started)) - origin

    frames.append(await capture(2))
    begin = now()
    try:
        animations = await cdp.evaluate(_ANIMATIONS)
    except ValueError:
        animations = []
    source, targets = _plan(animations, round((begin + now()) / 2), wait_ms)
    for number, target in enumerate(targets, start=3):
        await asyncio.sleep(max(0, target - now()) / 1000)
        frames.append(await capture(number))
    samples = [frame["elapsed_ms"] - origin for frame in frames]
    drift = max(abs(actual - target) for actual, target in zip(samples[2:], targets))
    coverage = "sampled" if source == "animation" else "estimated"
    gaps = [b - a for a, b in zip(samples[1:], samples[2:])]
    if drift > 90 or min(gaps) < 60 or now() > begin + wait_ms:
        coverage = "missed"
    return dict(source=source, coverage=coverage, targets_ms=targets, samples_ms=samples)


def review_note(sampling):
    """Do not infer success, latency, or single-target rules from four pictures."""
    level = sampling.get("coverage")
    cue = {"sampled": "后两帧按附近动画推算时机", "estimated": "后两帧按等待时长估算，交接时机未核实"}
    return (cue.get(level, "未覆盖预期交接时机") + "。对照原目标、交接与落点，核对同一角色的提示有无矛盾。"
            "允许多目标。未拍到的变化保留待确认。")
