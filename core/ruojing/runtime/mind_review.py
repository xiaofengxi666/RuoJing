"""Schedule one additional GameMind review when a new route shows the missing feedback."""
from ..game_production import RUBRIC, captured_input, feedback_frames, gameplay_frames, gameplay_rubric
from ..playtesting import DEVICE_INPUTS, is_controlled_visual
from ..playtest_evidence import gameplay_key
from ..production_audio import confirmed_change


def only_visual_evidence_missing(rows, revision):
    """Keep verification open only if all other mandatory checks have actually passed."""
    pending = [row for row in rows if row.get("required", True) and row.get("status") != "passed"]
    if len(pending) != 1:
        return False
    visual = pending[0]
    if (visual.get("revision") != revision or visual.get("id") != "production_visual"
            or visual.get("status") != "unverified"):
        return False
    scores = visual.get("scores", {})
    if not isinstance(scores, dict):
        return False
    for rubric in scores.values():
        # A missing score on one viewport must not hide a real defect on the other.
        if not isinstance(rubric, dict) or set(rubric) != set(RUBRIC):
            return False
        upper = 0
        for key, item in rubric.items():
            if not isinstance(item, dict) or "score" not in item:
                return False
            value = item["score"]
            if value is None and key == "feedback":
                upper += 2
            elif type(value) is int and value in (1, 2):
                upper += value
            else:
                return False
        if upper < 8:
            return False
    return True


def _contrast(report):
    """Two photographed outcomes separated by a checked restart, or a blocked/success pair."""
    if pair := feedback_frames(report):
        return pair
    frames = {s["step_index"]: s for s in report["screenshots"] if not s.get("sequence")}
    first, restarted = None, False
    for index, step in enumerate(report["steps"]):
        check = step.get("check") or {}
        if not check.get("passed") or step.get("blocked_input"):
            continue
        if (first and check.get("area") == "restart" and check.get("source") == "state"
                and step["action"]["action"] in DEVICE_INPUTS[report["device"]] and confirmed_change(check)):
            restarted = True
        if check.get("area") != "ending" or index not in frames:
            continue
        frame = frames[index]
        state = frame.get("state")
        phase = state.get("phase") if isinstance(state, dict) else None
        if not isinstance(phase, str) or not phase.strip():
            continue
        if first and restarted and phase != first[0]:
            return first[1], frame["file"]
        if not restarted:
            first = phase, frame["file"]


def feedback_retake(options, attempts):
    """Options are verified, chronological, current-device gameplay reports only."""
    prior = [i for i, report in enumerate(options) if report["id"] in attempts or gameplay_rubric(report)]
    if len(prior) != 1:
        return
    original = options[prior[0]]
    rubric = gameplay_rubric(original)
    identity = ("run_id", "contract_hash", "revision", "device", "entry")
    if (not rubric or rubric["feedback"]["score"] is not None
            or any(not original.get(key) for key in identity)
            or not original.get("ok") or original.get("standalone") or is_controlled_visual(original)
            or original.get("evidence_scope") or original.get("blocked_requests") or original.get("blocked_inputs")
            or original.get("control_settle_timeouts")):
        return
    seen = {s.get("sha256") for s in original["screenshots"]}
    for report in reversed(options[prior[0] + 1:]):
        if (not report.get("ok") or report.get("standalone") or is_controlled_visual(report)
                or any(report.get(key) != original[key] for key in identity)
                or report.get("control_settle_timeouts")
                or report.get("visual_review") or report.get("blocked_requests") or report.get("blocked_inputs")
                or any(row.get("reloaded") or row.get("error") for row in report["steps"])
                or report.get("evidence_scope") or not any(gameplay_frames(report)) or not captured_input(report)):
            continue
        if original.get("scenario") and gameplay_key(original) == gameplay_key(report) and _contrast(original):
            continue
        pair = _contrast(report)
        if not pair:
            continue
        hashes = {s["sha256"] for s in report["screenshots"] if s["file"] in pair and s.get("sha256")}
        if len(hashes) == 2 and hashes - seen:
            return report, pair
