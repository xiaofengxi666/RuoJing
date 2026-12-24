"""Replay verification admissions in isolated copies without sending a request."""
import asyncio
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STUDY = ROOT / "docs/studies/fresh-delivery-20261221"
ARCHIVE = ROOT / ".validation/f21b"
REVISED = ROOT / ".validation/f21c/after"
FROZEN = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--frozen" else None
if FROZEN not in (None, "before", "after"):
    raise SystemExit("Unknown arm")
if __name__ == "__main__":
    # Later changes to the working tree must not silently change this study's estimates.
    sys.path.insert(0, str((ARCHIVE / FROZEN if FROZEN else REVISED) / "core"))

from ruojing.llm import LLMError
from ruojing.model_policy import estimate_tokens
from ruojing.runtime.agent import Agent, AgentResult
from ruojing.runtime.budget import RunTokenBudget, RunBudgetPause
from ruojing.runtime.rollout import restore_state
from ruojing.runtime.session_history import drop_stale_reasoning
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.services import Services
from ruojing.web_quality_benchmark import source_hash
from ruojing.tools.playtest import VisualReviewArgs, review_playtest


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def snapshots(path):
    history = []
    for row in rows(path):
        if row["type"] != "checkpoint":
            continue
        data = row["data"]
        history = history[:data["base"]] + data["tail"]
        if data["execution"]["phase"] == "sample":
            yield history, data


class Admitted(Exception):
    pass


class Offline:
    async def chat(self, messages, tools=None, **options):
        raise AssertionError("Unexpected provider invocation")


class Probe(RunTokenBudget):
    async def chat(self, provider, messages, tools=None, **opts):
        self.tools = [s["function"]["name"] for s in tools or ()]
        images = [part["image_url"]["url"] for m in messages if isinstance(m.get("content"), list)
                  for part in m["content"] if part.get("type") == "image_url"]
        self.images = [hashlib.sha256(url.encode()).hexdigest() for url in images]
        if opts.get("review_eligible") is not None:
            assert not tools and images
        opts["on_admitted"] = self.stop
        self.factor = opts.get("factor", 1)
        self.prompt = estimate_tokens(messages, tools, factor=self.factor)
        self.minimum = min(256, opts["max_tokens"])
        return await super().chat(provider, messages, tools, **opts)

    def stop(self, output):
        # The reservation is durable in the disposable copy. No response or usage is fabricated.
        self.cap = output
        raise Admitted


async def replay(key, evidence, root, *, visual=False, archive=ARCHIVE):
    folder = archive / "runs" / key
    info = read(folder / "generation.json")
    model = info["model"]
    game = (folder / info["game"]).resolve()
    assert game.is_relative_to(folder)
    project = game.parent
    run = read(project / "runs" / (info["run_id"] + ".json"))
    task, = run["tasks"]
    log, = (project / "runtime/rollouts").glob("*/*.jsonl")
    history, snap = list(snapshots(log))[-1]
    dest = root / "projects" / project.name
    dest.mkdir(parents=True)
    for filename in ("project.json", "assets.json"):
        shutil.copyfile(project / filename, dest / filename)
    for name in ("game", "runtime/visual", "runtime/playtests"):
        if (project / name).exists():
            shutil.copytree(project / name, dest / name)
    shutil.copyfile(log.parent / "budget.json", root / "budget.json")
    budget = Probe(root, 0)
    assert budget.snapshot()["used"] == evidence["raw"] and budget.data["limit"] == 200000
    # A total-budget pause persists the blocked flag. Reconstruct the instant before
    # refusal on the temporary copy, without changing the limit or any usage.
    if budget.data["blocked"]:
        assert key == "loom/before" and evidence["stop"] == "run_token_budget"
        budget.data.update(blocked=False, required=0)
    n = len(budget.data["entries"])
    assert n == info["calls"] == len(evidence["usage"])
    assert all(e["status"] == "completed" for e in budget.data["entries"])
    svc = Services.create(root, model=Offline())
    try:
        svc.settings.update(dict(llm=dict(model=model, vision_model=model, max_tokens=32768, temperature=.2,
            model_limits=[dict(pattern=model, vision=True, context_window=1048576, max_output=32768)])))
        assert svc.storage.game_revision(project.name) == info["final"] == evidence["final"]
        team = Team(svc)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        restore_state(ctx, snap["state"])
        role = team._roles(run)["agent"]
        agent = Agent(role, svc.model, registry, ctx, system=history[0]["content"])
        agent._transcript = SimpleNamespace(messages=history)
        agent.execution = snap["execution"]
        agent.result = AgentResult(**snap["result"])
        agent._started, agent._elapsed_base = time.monotonic(), agent.execution["elapsed_seconds"]
        agent._enter_budget_phase(agent.execution["budget_phase"], announce=False)
        if agent.execution["budget_phase"] == "verify":
            assert set(snap["allowed_tools"]) <= ctx.tool_ceiling
        agent.allowed_tools = snap["allowed_tools"]
        agent.max_steps = snap["max_steps"]
        estimates = [r["estimate"] for r in rows(folder / "requests.jsonl") if r["event"] == "request"]
        for orig, (used, _, _), entry in zip(estimates, evidence["usage"], budget.data["entries"], strict=True):
            # Tool calls spend the same budget but never update Agent._route_token_factors.
            if json.loads(entry["session"])[-1] == "tool":
                continue
            assert orig >= 200 and .25 <= used / orig <= 4
            agent.token_factor = round(.7 * agent.token_factor + .3 * max(.5, min(2., used / orig)), 3)
        agent._route_token_factors[model] = agent.token_factor
        tools = agent._tool_specs()
        drop_stale_reasoning(history)
        original = json.dumps(history, ensure_ascii=False)
        try:
            if visual:
                call, = history[-2]["tool_calls"]
                assert call["function"]["name"] == "review_playtest"
                ctx.active_call_key, = [r["data"]["key"] for r in rows(log) if r["type"] == "tool.completed"
                                        and r["data"]["call"]["id"] == call["id"]
                                        and r["data"]["call"]["name"] == "review_playtest"]
                ctx.active_call_id, ctx.active_tool = call["id"], "review_playtest"
                await review_playtest(ctx, VisualReviewArgs.model_validate_json(call["function"]["arguments"]))
            else:
                await agent._chat(history, tools, agent.result, "task")
        except (RunBudgetPause, LLMError, Admitted) as e:
            status = getattr(e, "code", type(e).__name__)
        else:
            raise AssertionError("Unexpected replay")
        assert svc.storage.game_revision(project.name) == info["final"]
        assert original == json.dumps(history, ensure_ascii=False)
        assert status in {"build_budget", "RunBudgetPause", "Admitted"}
        approved = status == "Admitted"
        assert len(budget.data["entries"]) == n + int(approved)
        entry = budget.data["entries"][-1] if approved else {}
        if approved:
            assert entry["output_limit"] == budget.cap and entry["status"] == "inflight"
            protected = 15000 if entry.get("verified_review") else 30000
            assert budget.snapshot()["remaining"] >= protected and entry["phase"] == "verify"
            assert budget.cap >= budget.minimum and entry["prompt_tokens"] == budget.prompt
        return dict(phase=ctx.budget_phase, remaining=evidence["remaining"], input_estimate=budget.prompt,
                    calibration=budget.factor, minimum_output=budget.minimum, admission=status,
                    output_limit=entry.get("output_limit", 0), verified_review=bool(entry.get("verified_review")),
                    files_folded=agent.result.diagnostics.get("verification_files_folded", 0),
                    tools=budget.tools, images=budget.images)
    finally:
        svc.preview.close()


async def collect():
    book = read(STUDY / "evidence.json")
    if FROZEN:
        assert source_hash(ARCHIVE / FROZEN) == book["sources"][FROZEN]
    results = {}
    for key, evidence in book["samples"].items():
        if FROZEN and key.split("/")[1] != FROZEN:
            continue
        for visual in ([True, False] if evidence["review_denials"] else [False]):
            with TemporaryDirectory(dir=ROOT / ".validation") as tmp:
                name = key + ("/review" if visual else "/maker")
                results[name] = await replay(key, evidence, Path(tmp), visual=visual)
    return results


def compare():
    reference = read(HERE.parent / "verification-flash-20261221/evidence.json")
    assert source_hash(REVISED) == reference["source"]
    assert Path(sys.modules[Agent.__module__].__file__).resolve().is_relative_to(REVISED)
    # Import each frozen runtime in its own interpreter to avoid mixed module caches.
    baseline = {}
    for arm in ("before", "after"):
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--frozen", arm]
        baseline.update(json.loads(subprocess.check_output(command, cwd=ROOT)))
    revised = asyncio.run(collect())
    assert baseline.keys() == revised.keys() and len(revised) == 9
    pairs = {}
    for key, old in baseline.items():
        new = revised[key]
        assert old["admission"] != "Admitted"
        common = ("phase", "remaining", "calibration", "minimum_output", "tools", "images")
        assert all(old[k] == new[k] for k in common), key
        assert new["input_estimate"] <= old["input_estimate"], key
        pairs[key] = {k: old[k] for k in common}
        for name, row in (("original", old), ("revised", new)):
            pairs[key][name] = {k: v for k, v in row.items() if k not in common}
        print(key, old["input_estimate"], new["input_estimate"], new["admission"], new["output_limit"])
    return pairs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen", choices=("before", "after"), help=argparse.SUPPRESS)
    parser.add_argument("--write", action="store_true", help="Create the first snapshot without overwriting a prior one")
    args = parser.parse_args()
    if args.frozen:
        print(json.dumps(asyncio.run(collect())))
    else:
        pairs = compare()
        path = HERE / "evidence.json"
        if args.write:
            with path.open("x", encoding="utf8", newline="\n") as stream:
                json.dump(pairs, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
        else:
            assert pairs == read(path), "Replay changed"
