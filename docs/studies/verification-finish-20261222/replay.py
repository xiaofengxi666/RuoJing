"""Restore the final maker checkpoint from the stamp trial in a disposable project.

No provider is configured. Measure local admission first, then separately exercise
the candidate and publication checks with a fixed text response.
"""
import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LIVE = HERE.parent / "flash-recovery-live-20261221"
FOLDER = ROOT / ".validation/f21d/runs/stamp/after"
sys.path[:0] = [str(ROOT / "core"), str(HERE.parent / "verification-budget-20261221")]

import measure
from ruojing.llm import ChatResult
from ruojing.runtime.budget import PhaseBudgetExceeded
from ruojing.runtime.candidate_review import verify_increment


class OfflineMaker:
    def __init__(self, scripted):
        self.scripted = scripted
        self.calls = 0

    async def chat(self, messages, tools=None, **options):
        self.calls += 1
        assert self.scripted and self.calls == 1 and not tools and "简短交稿" in messages[-1]["content"]
        return ChatResult(content="已试玩桌面和手机的撤回、结算和重开。画面未获独立评审。",
                          finish_reason="stop", usage=dict(prompt_tokens=self.estimate, completion_tokens=40))


class PowerLoss(Exception):
    """Interrupt after checkpointing the offer, before any spending on it."""


class Trace(measure.RunTokenBudget):
    async def chat(self, provider, messages, tools=None, **options):
        kind = ("review" if options["identity"][1] == "tool" else
                "finish" if options.get("verification_finish") else "regular")
        images = [p["image_url"]["url"] for m in messages if isinstance(m.get("content"), list)
                  for p in m["content"] if p.get("type") == "image_url"]
        estimate = measure.estimate_tokens(messages, tools, factor=options.get("factor", 1))
        row = dict(kind=kind, input_estimate=estimate, tools=len(tools or []), images=len(images),
                   thinking=options.get("reasoning_effort"))
        self.attempts.append(row)
        if kind == "regular":
            self.frames = [hashlib.sha256(url.encode()).digest() for url in images]
        if kind == "finish":
            assert not tools and len(images) == 2 and options.get("reasoning_effort") == "off"
            assert [hashlib.sha256(url.encode()).digest() for url in images] == self.frames
            assert self.latest in [m.get("content") for m in messages if m["role"] == "tool"]
            if self.interrupt:
                row.update(status="stopped_before_reservation")
                self.interrupt = False
                raise PowerLoss
            provider.estimate = estimate

        admitted = options.get("on_admitted", lambda output: None)

        def observe(output):
            row.update(status="admitted", output_limit=output)
            if not provider.scripted:
                raise measure.Admitted
            admitted(output)

        try:
            return await super().chat(provider, messages, tools, **dict(options, on_admitted=observe))
        except PhaseBudgetExceeded as error:
            assert error.phase == "verify"
            row.update(status="phase_refused")
            raise


async def replay(root, scenario, sample):
    info = measure.read(FOLDER / "generation.json")
    source = (FOLDER / info["game"]).resolve().parent
    assert source.is_relative_to(FOLDER) and info["final"] == sample["final"]
    dest = root / "projects" / source.name
    shutil.copytree(source, dest)
    run = measure.read(dest / "runs" / (info["run_id"] + ".json"))
    task, = run["tasks"]
    assert run["status"] == "incomplete" and task["termination_reason"] == "build_budget"
    assert run["maker_plan"]["scope"] == "iteration" and not run["maker_plan"]["require_visual"]
    log, = (dest / "runtime/rollouts").glob("*/*.jsonl")
    history, checkpoint = list(measure.snapshots(log))[-1]
    assert checkpoint["execution"]["budget_phase"] == "verify" and checkpoint["execution"]["step"] == 9
    # Keep the original checksums and sequence numbers. Omit the later stop record only in the copy.
    lines = log.read_bytes().splitlines(keepends=True)
    end = max(i for i, line in enumerate(lines) if json.loads(line)["type"] == "checkpoint"
              and json.loads(line)["data"]["execution"]["phase"] == "sample")
    log.write_bytes(b"".join(lines[:end + 1]))

    def damage_mobile():
        mobile, = [r for r in task["playtests"] if r["device"] == "mobile"]
        shot = (dest / mobile["directory"] / mobile["screenshots"][0]["file"]).resolve()
        assert shot.is_relative_to(dest) and shot.is_file()
        shot.write_bytes(b"damaged test copy")

    if scenario == "damaged_mobile":
        damage_mobile()
    budget = Trace(log.parent, 0)
    budget.attempts, budget.latest = [], history[-1]["content"]
    budget.interrupt = scenario == "damaged_on_resume"
    before = budget.snapshot()
    assert before["used"] == sample["raw"] and before["remaining"] == sample["remaining"]
    assert before["limit"] == 200000 and before["repair_reserve"] == 30000
    assert budget.verification_balance()["available"] == sample["denied"]["available"]
    model = info["model"]
    maker = OfflineMaker(scenario == "scripted")
    service = measure.Services.create(root, model=maker)
    try:
        service.settings.update(dict(llm=dict(base_url="https://api.modelarts-maas.com/v2", protocol="openai",
            model=model, vision_model=model, max_tokens=32768, temperature=.2,
            model_limits=[dict(pattern=model, vision=True, context_window=1048576, max_output=32768)])))
        team = measure.Team(service)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        agent = measure.Agent(team._roles(run)["agent"], maker, measure.registry, ctx, system=history[0]["content"])
        estimates = [r["estimate"] for r in measure.rows(FOLDER / "requests.jsonl") if r["event"] == "request"]
        for original, entry in zip(estimates, budget.data["entries"], strict=True):
            assert entry["status"] == "completed"
            if json.loads(entry["session"])[-1] != "tool":
                ratio = entry["prompt_tokens"] / original
                assert original >= 200 and .25 <= ratio <= 4
                agent.token_factor = round(.7 * agent.token_factor + .3 * max(.5, min(2., ratio)), 3)
        agent._route_token_factors[model] = agent.token_factor
        result = dict(attempts=budget.attempts, calibration=agent.token_factor)
        try:
            response = await agent.run(task["instructions"])
        except PowerLoss:
            assert scenario == "damaged_on_resume" and agent.execution.get("verification_finish")
            damage_mobile()
            resumed = team._ctx(run, task["id"], "agent")
            resumed.report_usage = None
            restored = measure.Agent(team._roles(run)["agent"], maker, measure.registry, resumed,
                                     system=history[0]["content"])
            response = await restored.run(task["instructions"])
            assert not maker.calls and not response.diagnostics.get("candidates") and len(budget.attempts) == 2
            assert response.status == "incomplete" and response.termination_reason == "verification_finish"
            result.update(stop=response.termination_reason, resumed=response.diagnostics["resumptions"])
        except measure.Admitted:
            assert scenario == "admission" and not maker.calls and not agent.result.diagnostics.get("candidates")
            assert budget.data["entries"][-1].get("verification_finish")
            result.update(stop="before_model")
        else:
            result.update(stop=response.termination_reason)
            if scenario == "scripted":
                assert maker.calls == 1 and response.termination_reason == "verified_delivery"
                task.update(diagnostics=response.diagnostics, playtests=list(ctx.state["playtests"].values()),
                            engine_checks=ctx.state["engine_checks"])
                assert verify_increment(service.storage, run, task)[0] == "completed"
                result.update(checked_reports=len(task["experience"]["evidence_ids"]),
                              simulated_output=40, simulated_input=maker.estimate)
            else:
                assert scenario == "damaged_mobile" and not maker.calls and response.termination_reason == "build_budget"
                assert not response.diagnostics.get("verification_finish") and not response.diagnostics.get("candidates")
        assert service.storage.game_revision(source.name, verify_content=True) == info["final"]
        assert budget.attempts[0]["status"] == "phase_refused"
        assert all("status" in row for row in budget.attempts), budget.attempts
        assert budget.snapshot()["remaining"] >= 30000 and not budget.snapshot()["phase_used"]["repair"]
        result.update(remaining=budget.snapshot()["remaining"])
        return result
    finally:
        service.preview.close()


async def main():
    sample = measure.read(LIVE / "evidence.json")["samples"]["stamp"]
    result = dict(revision=sample["final"], original_status=sample["status"], recorded=sample["denied"])
    for scenario in ("admission", "damaged_mobile", "damaged_on_resume", "scripted"):
        with TemporaryDirectory(dir=ROOT / ".validation") as data:
            result[scenario] = await replay(Path(data), scenario, sample)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    opts = parser.parse_args()
    report = asyncio.run(main())
    path = HERE / "evidence.json"
    if opts.save:
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        assert report == measure.read(path)
