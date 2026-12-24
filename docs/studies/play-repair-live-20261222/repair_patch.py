"""Add only the play-repair handoff and replay to a copy of the round-eight frozen modules."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / ".validation/f22c/after/core/ruojing"
CURRENT = ROOT / "core/ruojing"
FILES = ("runtime/agent.py", "runtime/agent_delivery.py")
NEW = "runtime/play_repair.py"


def sub(texts, path, old, new):
    assert texts[path].count(old) == 1, (path, old[:80])
    texts[path] = texts[path].replace(old, new)


def grab(text, name):
    start = text.index(f"def {name}(")
    end = text.index("\ndef ", start + 1)
    return text[start:end].rstrip("\n") + "\n\n\n"


def patched():
    texts = {f: (FROZEN / f).read_text("utf8") for f in FILES}
    sub(texts, "runtime/agent.py",
        "                can_verify = not steered and not self.jobs and not self._has_steering(interrupt_only=False)\n",
        "                can_verify = not steered and not self.jobs and not self._has_steering(interrupt_only=False)\n"
        '                if can_verify and self.free_creation and self.ctx.budget_phase in {"verify", "repair"}:\n'
        "                    from .play_repair import assist_repair\n"
        "                    if await assist_repair(self) or self._has_steering(interrupt_only=False):\n"
        "                        continue\n")
    sub(texts, "runtime/agent.py",
        "        delivery = verify_session_delivery(ctx, run, results=quality_results, candidate=candidate)\n",
        "        delivery = verify_session_delivery(ctx, run, results=quality_results, candidate=candidate,\n"
        '                                           play_repair=self.result.diagnostics.get("play_repair"))\n')
    sub(texts, "runtime/agent.py",
        '            if purpose == self.model_purpose and self.ctx.budget_phase == "verify":\n'
        "                from .draft_context import compact_verification\n",
        '            if (purpose == self.model_purpose and self.ctx.budget_phase == "repair"\n'
        '                    and result.diagnostics.get("play_repair")):\n'
        "                from .play_repair import repair_messages\n"
        "                outbound = await asyncio.to_thread(repair_messages, self, outbound, tools)\n"
        '            if purpose == self.model_purpose and self.ctx.budget_phase == "verify":\n'
        "                from .draft_context import compact_verification\n")
    sub(texts, "runtime/agent_delivery.py",
        "def verify_session_delivery(ctx, run, *, results=None, candidate=None):\n",
        "def verify_session_delivery(ctx, run, *, results=None, candidate=None, play_repair=None):\n")
    sub(texts, "runtime/agent_delivery.py",
        '    task = dict(id=ctx.task_id, engine_checks=ctx.state.get("engine_checks", {}),\n',
        '    task = dict(id=ctx.task_id, diagnostics=dict(play_repair=play_repair), engine_checks=ctx.state.get("engine_checks", {}),\n')
    sub(texts, "runtime/agent_delivery.py",
        "    records, verified, invalid = verified_attempts(storage, run[\"project_id\"], attempts)\n"
        "    problems.extend(invalid)\n",
        "    records, verified, invalid = verified_attempts(storage, run[\"project_id\"], attempts)\n"
        "    problems.extend(invalid)\n"
        "    for task in tasks:\n"
        '        if repair := (task.get("diagnostics") or {}).get("play_repair"):\n'
        "            from .play_repair import replay_problem\n"
        '            if issue := replay_problem(repair, run["id"], checksum, verified):\n'
        "                problems.append(issue)\n")
    # The frozen draft_context lacks _omit_write. Inline the same helper instead of changing that module.
    repair = (CURRENT / NEW).read_text("utf8")
    helper = grab((CURRENT / "runtime/draft_context.py").read_text("utf8"), "_omit_write")
    assert repair.count("from .draft_context import _confirmed, _file_args, _omit_write\n") == 1
    assert repair.count("\n\ndef _key(report):") == 1
    repair = repair.replace("from .draft_context import _confirmed, _file_args, _omit_write\n",
                            "from .draft_context import _confirmed, _file_args\n")
    repair = repair.replace("\n\ndef _key(report):", "\n\n" + helper + "def _key(report):", 1)
    texts[NEW] = repair
    for f, text in texts.items():
        compile(text, f, "exec")
    return texts
