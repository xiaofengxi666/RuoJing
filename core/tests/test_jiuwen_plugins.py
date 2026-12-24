"""Exercise native plugin payloads from fresh release ZIPs, with an isolated authenticated Core."""
import asyncio
import io
import json
import os
import re
import runpy
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from conftest import TEST_AUTH_TOKEN
from ruojing.services import Services
from ruojing.workspaces import WorkspaceSkillInput
from scripts.build_jiuwen_plugins import PRODUCTS, VERSION, build_package
from test_failure_patterns import save_fixture
from test_skill_distill_usage import DRAFT, finish_run, scripted
from test_skill_evolution import fields, passing
from test_tuning_impact import studio
from test_workspace_transports import live_core

pytest.importorskip("jsonschema")
from jsonschema import Draft202012Validator


@pytest.fixture(scope="module")
def plugins(tmp_path_factory):
    root = tmp_path_factory.mktemp("plugins")
    result = {}
    for product in PRODUCTS:
        raw = build_package(product)
        slug = f"ruojing-{product}"
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            archive.extractall(root)
        result[product] = (raw, root / f"{slug}-{VERSION}" / slug)
    return result


def load_tools(plugins, product, monkeypatch):
    root = plugins[product][1]
    manifest = json.loads((root / "manifest.json").read_bytes())
    if not os.getenv("RUOJING_TEST_JIUWEN"):
        # Core does not require openJiuwen. Exercise the exact same tool entrypoints in ordinary Core CI.
        class Tool:
            def __init__(self, card):
                self.card = card

        monkeypatch.setitem(sys.modules, "openjiuwen.core.foundation.tool",
                            SimpleNamespace(Tool=Tool, ToolCard=SimpleNamespace))
    module = runpy.run_path(str(root / "tools.py"))
    tools = {}
    for item in manifest["tools"]:
        instance = module[item["class"]]()
        card = instance.card
        Draft202012Validator.check_schema(card.input_params)
        assert card.id == card.name and card.name not in tools
        tools[card.name] = instance
    assert set(tools) == set(module["ENDPOINTS"]) | set(module["OFFLINE"])
    return tools


def invoke(tools, name, **params):
    response = asyncio.run(tools[name].invoke(params))
    assert response["ok"], response
    return response["data"]


def examples(plugins, product):
    root = plugins[product][1]
    text = (root / "skills" / root.name / "references/examples.md").read_text("utf-8")
    return [json.loads(raw) for raw in re.findall(r"\x60{3}json\n(.*?)\n\x60{3}", text, re.S)]


@pytest.mark.parametrize("product", PRODUCTS)
def test_native_plugin_archive(plugins, product, tmp_path, monkeypatch):
    raw, root = plugins[product]
    assert raw == build_package(product)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        paths = {f"{root.parent.name}/{root.name}/{name}" for name in (
            "README.md", "manifest.json", "tools.py", "LICENSE", "NOTICE", "avatars/ruojing.png",
            f"skills/{root.name}/SKILL.md", f"skills/{root.name}/references/examples.md")}
        assert sorted(archive.namelist()) == sorted(paths | {f"{root.parent.name}/plugin.yaml"})
        for info in archive.infolist():
            assert info.file_size <= 50 * info.compress_size
            assert TEST_AUTH_TOKEN.encode() not in archive.read(info)
    hub = yaml.safe_load((root.parent / "plugin.yaml").read_bytes())
    spec = json.loads((root / "manifest.json").read_bytes())
    assert hub["runtime"] == {"type": "agent-plugin"} and spec["package_type"] == "plugin"
    assert hub["name"] == spec["id"] == root.name
    assert hub["version"] == spec["version"] == VERSION
    assert spec["skills"] == [{"dir": f"./skills/{root.name}", "mode": "auto_list"}]
    assert len(spec["tools"]) == {"gamemind": 9, "skilllab": 13}[product]
    assert all(tool["file"] == "./tools.py" for tool in spec["tools"])
    if checkout := os.getenv("RUOJING_TEST_SKILLHUB"):
        monkeypatch.syspath_prepend(str(Path(checkout) / "cli"))
        monkeypatch.syspath_prepend(str(Path(checkout) / "marketplace"))
        from cli_core.plugin import plugin_pack, plugin_validate
        from plugins_market.validation import extract_plugin_metadata

        assert plugin_validate(root.parent).ok
        for payload in (raw, plugin_pack(root.parent, tmp_path / "cli").read_bytes()):
            meta = extract_plugin_metadata(payload)
            assert meta["plugin_type"] == "agent-plugin" and meta["icon_bytes"]
            assert meta["name"] == root.name and meta["version"] == VERSION


def test_world_formulas_state_and_stream(plugins, monkeypatch):
    tools = load_tools(plugins, "gamemind", monkeypatch)
    monkeypatch.delenv("RUOJING_AUTH_TOKEN", raising=False)
    combat, trace = examples(plugins, "gamemind")
    result = invoke(tools, "mind_simulate", **combat)
    assert [result[arm]["time_ms"] for arm in ("before", "after")] == [1600, 1100]
    combat["variant"]["power"] = 1
    assert invoke(tools, "mind_simulate", **combat)["after"]["hits"] is None
    jump = dict(lift=400, gravity=800, vx=200)
    result = invoke(tools, "mind_simulate", baseline=jump, variant=dict(jump, gravity=400))
    assert result["before"]["max_height"] == 100 and result["after"]["same_level_range"] == 400
    stock = dict(stock=4, cost=3, uses=2)
    result = invoke(tools, "mind_simulate", baseline=stock, variant=dict(stock, cost=0))
    assert result["before"]["remaining"] == -2 and result["after"]["max_uses"] is None
    steps = invoke(tools, "mind_trace", **trace)["transitions"]
    assert steps[1]["changes"]["hp"]["delta"] == -1
    assert steps[1]["changes"]["phase"]["after"] == "lost"

    async def stream():
        args = dict(initial={"a": 0, "b": 1}, steps=[dict(action="test", state={"a": False, "c": 2})])
        return [output async for output in tools["mind_trace"].stream(args)]

    item, = asyncio.run(stream())
    step, = item["data"]["transitions"]
    assert step["missing"] == ["b"] and step["new"] == ["c"] and "delta" not in step["changes"]["a"]


def test_portable_comparison_and_preconditions(plugins, monkeypatch):
    tools = load_tools(plugins, "skilllab", monkeypatch)
    monkeypatch.delenv("RUOJING_AUTH_TOKEN", raising=False)
    data, = examples(plugins, "skilllab")
    result = invoke(tools, "lab_compare", **data)
    assert result["total"] == 3 and result["comparable"] == 2
    assert result["pairs_with_gains"] == 2 and result["pairs_with_regressions"] == 1
    assert result["pairs"][1]["regressed"] == ["invoice_id"] and result["inconclusive"] == 1
    duplicate = data["pairs"][0]
    assert not asyncio.run(tools["lab_compare"].invoke({"pairs": [duplicate, duplicate]}))["ok"]
    args = {"project_id": "prj_example"}
    assert "RUOJING_AUTH_TOKEN" in asyncio.run(tools["lab_skills"].invoke(args))["error"]
    monkeypatch.setenv("RUOJING_CORE_URL", "http://example.org:8765")
    assert "RUOJING_CORE_URL" in asyncio.run(tools["lab_skills"].invoke(args))["error"]
    assert not asyncio.run(tools["lab_skills"].invoke({"project_id": "invalid"}))["ok"]


@pytest.fixture
def core_service(services, monkeypatch):
    svc = services(scripted(json.dumps(DRAFT, ensure_ascii=False)))
    monkeypatch.setattr(Services, "create", lambda: svc)
    monkeypatch.setenv("RUOJING_HOME", str(svc.storage.root.parent))
    return svc


def test_world_forecast_revisions_and_auth(plugins, core_service, monkeypatch):
    from ruojing.web_navigation import _runtime

    svc = core_service
    if not _runtime(svc.settings):
        pytest.skip("需要 Node.js 和 TypeScript")
    pid = studio(svc.storage)
    tools = load_tools(plugins, "gamemind", monkeypatch)
    with live_core(monkeypatch) as url:
        monkeypatch.setenv("RUOJING_CORE_URL", url)
        monkeypatch.setenv("RUOJING_AUTH_TOKEN", "x" * 40)
        denied = asyncio.run(tools["mind_world"].invoke({"project_id": pid}))
        assert denied["http_status"] == 401 and "x" * 40 not in str(denied)
        monkeypatch.setenv("RUOJING_AUTH_TOKEN", TEST_AUTH_TOKEN)
        world = invoke(tools, "mind_world", project_id=pid)
        rev = dict(project_id=pid, expected_revision=world["revision"], expected_canvas_revision=world["canvas_revision"])
        rules = invoke(tools, "mind_rules", **rev)
        assert rules["revision"] == world["revision"] and rules["sources"]
        impact = invoke(tools, "mind_impact", **rev, parameter="jump_speed", value=500)
        assert impact["proposed"] == 500 and impact["reads"]
        prediction = invoke(tools, "mind_forecast", **rev, values={"jump_speed": 500, "gravity": 800})
        statuses = {row["line"]: row["status"] for row in prediction["rows"]}
        assert statuses[42] == "changed" and statuses[34] == "unknown"
        stale = asyncio.run(tools["mind_rules"].invoke(dict(rev, expected_revision="0" * 64)))
        assert stale["http_status"] == 409
        assert svc.storage.game_revision(pid) == world["revision"] and not svc.storage.list_runs(pid)


def test_world_real_seeded_experiment(plugins, core_service, monkeypatch):
    from ruojing.web_navigation import _runtime

    svc = core_service
    if not svc.engines["web"].browser() or not _runtime(svc.settings):
        pytest.skip("需要 Edge 或 Chrome、Node.js 和 TypeScript")
    pid = svc.storage.create_project("近身攻击", "web", "2d")["id"]
    # Source location analyzes standalone scripts only, not inline HTML.
    svc.storage.write_game_file(pid, "index.html",
                                '<!doctype html><output>8</output><script type="module" src="src/main.js"></script>')
    svc.storage.write_game_file(pid, "src/main.js", """const enemy = {dist: 2};
let hp = 8;
function swing() {
  const near = 2 >= enemy.dist;
  if (near) hp--;
  document.querySelector('output').textContent = hp;
}
addEventListener('keydown', e => { if (e.code === 'Space') swing() });
window.__ruojingInspect = () => ({hp, target: enemy});
""")
    revision = svc.storage.game_revision(pid)
    tools = load_tools(plugins, "gamemind", monkeypatch)
    with live_core(monkeypatch) as url:
        monkeypatch.setenv("RUOJING_CORE_URL", url)
        with httpx.Client(base_url=url, headers={"Authorization": "Bearer " + TEST_AUTH_TOKEN},
                          trust_env=False, timeout=90) as http:
            record = http.post(f"/api/projects/{pid}/playtest-baselines/record", json=dict(
                name="近身命中", expected_revision=revision, seed=0,
                events=[dict(kind="key", code="Space", duration_ms=90)],
                expect=dict(area="progress", path="hp", value=7)))
            assert record.status_code == 201, record.text
        world = invoke(tools, "mind_world", project_id=pid, node_id="state:hp")
        assert world["links"] and world["action_stats"]
        source = invoke(tools, "mind_source", project_id=pid, expected_revision=revision,
                        route_id=world["routes"][0]["id"], step=1, field="hp")
        assert source["status"] == "matched" and source["before"] == 8 and source["after"] == 7
        assert "before_frame" not in source and any(c["symbol"] == "swing" for c in source["candidates"])
        base = dict(project_id=pid, expected_revision=revision, expected_canvas_revision=None, node_id="state:hp")
        plan, = invoke(tools, "mind_bindings", **base)["experiments"]
        args = dict(base, plan_id=plan["id"])
        assert not asyncio.run(tools["mind_experiment"].invoke(args))["ok"]
        result = invoke(tools, "mind_experiment", **args, confirmed=True)
        assert result["status"] == "changed"
        assert [row["after"] for row in result["control"]] == [7, 7]
        assert [row["after"] for row in result["variant"]] == [8, 8]
        assert svc.storage.game_revision(pid) == revision


def test_skill_candidate_evaluation_resume_publish_and_restore(plugins, core_service, monkeypatch):
    svc = core_service
    svc.settings.update({"llm": {"base_url": "http://localhost:9999/v1"}})
    pid = svc.storage.create_project("技能进化", "web", "2d")["id"]
    run = finish_run(svc, pid)
    skill = svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields("original")))
    save_fixture(svc, pid, "01")
    save_fixture(svc, pid, "02")
    seen = []

    async def controlled_trial(case, spec, folder, browser, cfg, limits, *, skill, **callbacks):
        seen.append(skill["instructions"])
        if len(seen) == 2:
            raise asyncio.CancelledError()
        return passing(case["id"], spec=spec)

    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "test-browser")
    monkeypatch.setattr("ruojing.benchmark.run_case", controlled_trial)
    tools = load_tools(plugins, "skilllab", monkeypatch)

    async def exercise():
        async def use(name, **args):
            result = await tools["lab_" + name].invoke(dict(project_id=pid, **args))
            assert result["ok"], result
            return result["data"]

        async def poll(cid):
            async with asyncio.timeout(30):
                while True:
                    result = await use("candidates", candidate_id=cid)
                    if result["status"] != "evaluating":
                        return result
                    await asyncio.sleep(.2)

        assert (await use("skills"))[0]["id"] == skill["id"]
        draft = await use("distill", run_id=run["id"], confirmed=True)
        assert draft["draft"]["name"] == DRAFT["skill"]["name"]
        failures = await use("failures")
        pattern = next(p for p in failures["patterns"] if p["run_count"] == 2)
        assert "RAW_EVIDENCE_MARKER" not in json.dumps(failures)
        args = dict(pattern_id=pattern["id"], expected_digest=pattern["digest"], confirmed=True)
        candidate = await use("from_failure", **args)
        assert candidate["id"] == (await use("from_failure", **args))["id"]
        assert len(await use("candidates")) == 1
        created = await use("create", skill=fields("candidate"), target_id=skill["id"], expected_version=1,
                            confirmed=True)
        cid = created["id"]
        initial = dict(project_id=pid, candidate_id=cid, expected_version=1)
        assert not (await tools["lab_publish"].invoke(initial))["ok"]
        assert not (await tools["lab_publish"].invoke(dict(initial, confirmed=True)))["ok"]
        assert not (await tools["lab_evaluate"].invoke(dict(initial, confirmed=True)))["ok"]
        start = await use("evaluate", candidate_id=cid, expected_version=1, confirmed=True,
                          max_requests=2, max_run_tokens=10000, timeout=180, repeat=1)
        paused = await poll(cid)
        assert paused["status"] == "interrupted" and paused["can_resume"]
        resumed = await use("resume", candidate_id=cid, expected_version=paused["version"], confirmed=True)
        assert resumed["active_evaluation"] == start["active_evaluation"]
        done = await poll(cid)
        assert done["status"] == "evaluated" and done["gate"]["eligible"]
        report = await use("report", candidate_id=cid, evaluation_id=start["active_evaluation"])
        assert len(report["trials"]) == 10 and report["gate"]["eligible"] and "records" not in report
        assert len(seen) == 11 and svc.workspaces.get(pid)["skills"][0]["instructions"] == "original"
        adopted = await use("publish", candidate_id=cid, expected_version=done["version"], confirmed=True)
        assert adopted["instructions"] == "candidate" and adopted["version"] == 2
        restore = dict(skill_id=skill["id"], version=1, confirmed=True)
        stale = await tools["lab_restore"].invoke(dict(restore, project_id=pid, expected_version=1))
        assert stale["http_status"] == 409
        restored = await use("restore", **restore, expected_version=2)
        assert restored["version"] == 3 and restored["instructions"] == "original"
        versions = await use("versions", skill_id=skill["id"])
        assert [v["instructions"] for v in versions] == ["original", "candidate", "original"]

    with live_core(monkeypatch) as url:
        monkeypatch.setenv("RUOJING_CORE_URL", url)
        asyncio.run(exercise())
