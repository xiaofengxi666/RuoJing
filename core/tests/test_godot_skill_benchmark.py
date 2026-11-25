import asyncio
import json
from types import SimpleNamespace

import pytest

from conftest import reply
from ruojing import godot_skill_benchmark as benchmark
from ruojing.benchmark import run_case
from ruojing.llm import ChatResult
from ruojing.failure_patterns import analyze
from ruojing.skilldev import EvaluationInput, gate
from test_failure_patterns import save_fixture
from test_skill_evolution import passing


@pytest.mark.parametrize("case", benchmark.suite()["cases"], ids=lambda case: case["id"])
def test_godot_oracle_observes_the_seed_defect_and_repaired_control(services, tmp_path, case):
    engine = services(lambda *_: reply("unused")).engines["godot"]
    executable = engine.executable()
    if not executable:
        pytest.skip("Godot 4 executable unavailable")
    root = tmp_path / "game"
    root.mkdir()
    engine.scaffold(root, dict(name="input", dimension="2d"))
    # A project-authored assertion cannot override the independent checks.
    (root / "ruojing-playtest.json").write_text('{"steps":[]}', encoding="utf-8")
    for variant in (case["seed"], "control"):
        benchmark.seed(root, variant)
        output = tmp_path / variant
        result = asyncio.run(benchmark.evaluate(executable, root, output, case))
        assert result["checks"]["runtime"], (output / "godot.log").read_text("utf-8")
        assert {key for key, passed in result["checks"].items() if not passed} == (
            set() if variant == "control" else set(case["expected_seed_failures"]))
        assert result["passed"] == (variant == "control")
        assert all(len(row) == 4 for row in json.loads((output / "input.json").read_text()))


def test_godot_failure_candidate_runs_both_arms_and_publishes(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    project = svc.storage.create_project("输入回归", "godot", "2d")
    pid = project["id"]
    save_fixture(svc, pid, "01", tasks=[dict(id="input", role="godot_engineer", status="failed",
        termination_reason="repeated_tool_errors", error="重开后没有返回起点")])
    pattern = analyze(svc.storage, pid)["patterns"][0]
    candidate = svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])
    assert candidate["skill"]["engines"] == ["godot"] and not svc.workspaces.get(pid)["skills"]
    svc.settings.update({"llm": {"base_url": "http://localhost:9999/v1"}})
    monkeypatch.setattr(svc.engines["godot"], "executable", lambda: "godot-test")
    seen = []

    async def runner(case, spec, folder, executable, cfg, args, *, skill, **callbacks):
        assert spec["engine"] == "godot" and executable == "godot-test"
        assert folder not in seen and not folder.is_relative_to(svc.storage.game_dir(pid))
        seen.append(folder)
        result = passing(case["id"], spec=spec)
        result["after"]["checks"] = {step[0]: True for step in case["steps"]}
        result["after"]["checks"]["runtime"] = True
        result.update(engine="godot", suite_sha=spec["sha256"])
        if not skill:
            result["success"] = False
            result["after"]["checks"][case["expected_seed_failures"][0]] = False
        return result

    monkeypatch.setattr("ruojing.benchmark.run_case", runner)

    async def evaluate():
        svc.skilldev.start(pid, candidate["id"], EvaluationInput(expected_version=1))
        await asyncio.gather(*svc.skilldev.jobs.values())

    asyncio.run(evaluate())
    item = svc.skilldev.list(pid)[0]
    report = svc.skilldev.report(pid, candidate["id"])
    assert len(seen) == 6 and item["evaluation_scope"]["engine"] == "godot"
    assert report["harness"]["holdout"] == ["godot-finish", "godot-pause"]
    assert report["engine"] == "godot" and report["gate"]["eligible"]
    assert len(report["records"]) == len(report["expected"]) == 6
    assert not gate(report["records"][:-1], [tuple(k) for k in report["expected"]])["eligible"]
    forged = [{**r, "after": {"checks": {"runtime": True}}} for r in report["records"]]
    assert not gate(forged, [tuple(k) for k in report["expected"]], spec=benchmark.suite())["eligible"]
    published = svc.skilldev.publish(pid, item["id"], item["version"])
    assert published["engines"] == ["godot"] and published["origin"]["evaluation_id"] == report["id"]


def test_godot_model_claim_alone_does_not_pass_real_input_checks(services, tmp_path, monkeypatch):
    executable = services(lambda *_: reply("unused")).engines["godot"].executable()
    if not executable:
        pytest.skip("Godot 4 executable unavailable")

    async def claim(*args, **kwargs):
        return ChatResult(content="已完成修复", usage={"prompt_tokens": 18, "completion_tokens": 4})

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", claim)
    spec = benchmark.suite()
    args = SimpleNamespace(max_requests=6, max_run_tokens=10000, timeout=60, currency="unknown",
                           input_price=None, output_price=None, execution_mode="expert")
    skill = dict(name="重开检查", description="输入验证", instructions="核对重开后的第一步",
                 roles=["godot_engineer"], engines=["godot"], activation="always")
    calls = []
    result = asyncio.run(run_case(spec["cases"][0], spec, tmp_path, executable, {"model": "test"}, args,
                                  skill=skill, on_model_call=calls.append))
    assert not result.get("error_type"), result
    assert calls and result["skill_used"] and result["engine"] == "godot"
    assert result["after"]["checks"]["runtime"] and not result["after"]["checks"]["restart-position"]
    assert not result["success"]
