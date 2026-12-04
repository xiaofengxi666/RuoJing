import asyncio
import hashlib
import json

import pytest

from conftest import FakeModel, call, reply, role_of, tool_results
from ruojing.benchmark import run_observations
from ruojing.events import now
from ruojing.llm import LLMError
from ruojing.runtime.handoff_review import EXCERPT_CHARS, MAX_SOURCES, PURPOSE, SYSTEM, handoff_advice, review_handoff
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.task_changes import capture, record_change
from scripts.verify_expert_cases import load_scenarios, seed_game


REACH = "短跳最远能跨过 2.8 米。"
GAP = "第一处必经断桥净宽 3.5 米。"
FIXED_GAP = "第一处必经断桥净宽 2.5 米。"
ISSUE = "第一处必经断桥宽 3.5 米，超过短跳上限 2.8 米。"
SPEC = [("motion", "motion_designer", "动作规格", "MOTION.md", "# 动作\n" + REACH),
        ("level", "level_designer", "关卡规格", "LEVEL.md", "# 路线\n\n" + GAP)]


def finding(q1=REACH, q2=GAP, s1=1, s2=2):
    return dict(detail=ISSUE, recommendation="关卡设计师缩短第一处断桥，按相同起跳条件复验。",
                evidence=[dict(source=s1, quote=q1), dict(source=s2, quote=q2)])


def report(*findings):
    return reply(json.dumps(dict(findings=findings), ensure_ascii=False))


def bridge_model(messages, tools):
    if messages[0]["content"] == SYSTEM:
        assert not tools
        sources = json.loads(messages[1]["content"])["sources"]
        ids = {source["path"]: source["source"] for source in sources}
        return report(finding(s1=ids["MOTION.md"], s2=ids["LEVEL.md"]))
    role, done = role_of(messages), tool_results(messages)
    brief = messages[1]["content"]
    repairing = brief.startswith("# 任务：第 1 轮修复")
    crossing = load_scenarios("bridge")[0]
    if role.startswith("制作人"):
        tasks = [dict(id=i, role=r, title=t, instructions=t, required_artifacts=[p]) for i, r, t, p, _ in SPEC]
        tasks += [dict(id="bridge", role="web_engineer", title="接入第一处断桥",
                       instructions="按两份规格接入第一处断桥。可同步修订已核实冲突的桥宽草案，保留 0.3 米落脚余量。",
                       depends_on=["motion", "level"], required_artifacts=["bridge.json"]),
                  dict(id="check", role="qa", title="试玩断桥", instructions="在白盒中从桥沿实际起跳。", depends_on=["bridge"])]
        return reply("", call("submit_plan", summary="从固定起点核对断桥落点", tasks=tasks,
            acceptance=dict(goal="普通短跳能跨过第一处必经断桥", scope="increment",
                            web_coverage=dict(devices=["desktop"], areas=["start", "progress", "ending"]),
                            criteria=[dict(id="cross", method="playtest", description=crossing.name,
                                           procedure=" → ".join(step.label for step in crossing.steps))])))
    if role.startswith(("动作设计", "关卡设计")):
        _, _, _, path, content = SPEC[0 if role.startswith("动作设计") else 1]
        if repairing and not done:
            return reply("", call("read_file", path=path))
        if len(done) == int(repairing):
            return reply("", call("write_file", path=path, content=content.replace(GAP, FIXED_GAP) if repairing else content))
        return reply("规格已写入")
    if role.startswith("HTML5"):
        if not done:
            return reply("", call("read_file", path="MOTION.md"), call("read_file", path="LEVEL.md"),
                         call("read_file", path="bridge.json"))
        advised = ("# 制作人交接复核\n" in brief and ISSUE in brief and REACH in brief and GAP in brief
                   and REACH in done[0] and GAP in done[1])
        if advised and len(done) == 3:
            return reply("", call("edit_file", path="LEVEL.md", edits=[dict(old=GAP, new=FIXED_GAP)]))
        if len(done) == 3 + int(advised):
            gap = 2.5 if advised or FIXED_GAP in done[1] else 3.5
            return reply("", call("write_file", path="bridge.json", content=json.dumps(dict(reach=2.8, gap=gap))),
                         call("engine_validate"))
        return reply("桥宽与路线已接入，可在近岸桥沿按空格短跳。")
    assert role.startswith("QA")
    assert "# 制作人交接复核\n" not in brief
    if not done:
        return reply("", call("play_game", **crossing.model_dump(exclude_defaults=True)))
    observed = json.loads(done[0])
    passed = observed["ok"]
    if passed and len(done) == 1:
        return reply("", call("engine_validate"), call("engine_run"))
    detail = "从桥沿起跳落在对岸。" if passed else "从桥沿起跳后跌落，请按短跳能力缩短必经断桥。"
    return reply("", call("report_qa", passed=passed, summary=detail,
                         issues=[] if passed else [dict(severity="major", owner="level_designer", detail=detail)]))


@pytest.mark.parametrize("candidate_first", [False, True, False], ids=["pair1", "pair2", "pair3"])
def test_paired_bridge_handoff(services, tmp_path, candidate_first):
    svc = services(bridge_model)
    if not svc.engine_for({"engine": "web"}).browser():
        pytest.skip("断桥操作验收需要本机 Chromium")

    async def trial(enabled):
        svc.settings.update({"agent": {PURPOSE: enabled, "max_run_tokens": 200000}})
        project = svc.storage.create_project("断桥交接", "web", "2d")
        seed_game(svc.storage, project["id"], "bridge")
        svc.storage.write_game_file(project["id"], "bridge.json", '{"reach": 2.8, "gap": 3.5}')
        initial = svc.storage.game_revision(project["id"])
        team = Team(svc)
        run = team.start(project["id"], "按动作和关卡规格交付可跨越的第一处断桥", quality="low",
                         expert_roles=["motion_designer", "level_designer", "web_engineer", "qa"],
                         game_wiki_enabled=False)
        await team.active[run["id"]]
        assert run["status"] == "completed", (run["error"], [(t["id"], t["error"]) for t in run["tasks"]])
        assert FIXED_GAP in svc.storage.read_game_file(project["id"], "LEVEL.md")
        return initial, svc.storage.find_run(run["id"])

    trials = {enabled: asyncio.run(trial(enabled)) for enabled in (candidate_first, not candidate_first)}
    assert trials[False][0] == trials[True][0]
    baseline, candidate = (trials[enabled][1] for enabled in (False, True))
    assert not baseline.get("handoff_reviews")
    [review] = candidate["handoff_reviews"]
    [advice] = review["findings"]
    assert review["status"] == "advice" and review["task_id"] == "bridge" and review["tokens"] == 15
    assert advice["affected_task_ids"] == ["bridge"]
    assert [(e["task_id"], e["role"], e["path"], e["line"], e["quote"], e["revision"]) for e in advice["evidence"]] == [
        (i, r, p, line, quote, hashlib.sha256(content.encode()).hexdigest())
        for (i, r, _, p, content), line, quote in zip(SPEC, [2, 3], [REACH, GAP])]
    assert [(t["id"], t["depends_on"]) for t in baseline["tasks"] if not t.get("recovery_round")] == [
        (t["id"], t["depends_on"]) for t in candidate["tasks"]]
    first_request = [r["messages"] for r in svc.model.requests if r["messages"][0]["content"] != SYSTEM
                     and role_of(r["messages"]).startswith("HTML5") and not tool_results(r["messages"])
                     and r["messages"][1]["content"].startswith("# 任务：接入第一处断桥")]
    assert len(first_request) == 2
    assert [("# 制作人交接复核\n" in messages[1]["content"]) for messages in first_request] == [candidate_first, not candidate_first]
    enabled_brief = next(messages[1]["content"] for messages in first_request if "# 制作人交接复核\n" in messages[1]["content"])
    assert all(source in enabled_brief for source in (ISSUE, REACH, GAP, "motion", "level"))
    observations = {}
    for run in (baseline, candidate):
        qa = [t for t in run["tasks"] if t.get("qa")]
        assert [t["qa"]["passed"] for t in qa] == ([True] if run is candidate else [False, True])
        for task in qa:
            [criterion] = task["qa"]["acceptance_results"]
            assert criterion["method"] == "playtest" and len(criterion["evidence"]) == 1
        metrics = run_observations(run, svc.storage.iter_run_events(run["project_id"], run["id"]))["handoff_metrics"]
        observations["on" if run is candidate else "off"] = dict(run=run["id"], metrics=metrics, usage=run["usage"],
            qa=[t["qa"]["acceptance_results"] for t in qa])
        times = metrics["first_reports"]
        if run is candidate:
            assert metrics["rework_tasks"] == 0 and metrics["advisory_tokens"] == 15
            assert times["producer"]["task_id"] == "bridge"
        else:
            assert metrics["rework_tasks"] == 2 and set(metrics["rework_task_ids"]) == {"fix1_level_designer", "fix1_web_engineer"}
            assert times["qa"]["task_id"] == "check"
            assert metrics["advisory_tokens"] == 0 and "producer" not in times
    assert observations["on"]["metrics"]["first_reports"]["producer"]["seconds"] < observations["off"]["metrics"]["first_reports"]["qa"]["seconds"]
    (tmp_path / "pair.json").write_text(json.dumps(dict(initial=trials[False][0], candidate_first=candidate_first,
        arms=observations), ensure_ascii=False, indent=2), "utf-8")


@pytest.fixture
def handoff(services):
    svc = services(lambda messages, tools: report(finding()))
    team = Team(svc)
    pid = svc.storage.create_project("交接边界", "web", "2d")["id"]
    authors = [team._task(i, r, title, title) for i, r, title, _, _ in SPEC]
    task = team._task("bridge", "web_engineer", "接入断桥", "比较规格", ["motion", "level"])
    run = dict(id="run_handoff", project_id=pid, mode="team", prompt="跨过断桥", status="running", created_at=now(),
               runtime_settings={PURPOSE: True}, tasks=[*authors, task], usage={})
    for author, (_, _, _, path, content) in zip(authors, SPEC):
        author["status"] = "completed"
        ctx = ToolContext(svc, pid, run_id=run["id"], task_id=author["id"], role=author["role"])
        with capture(lambda *args: record_change(ctx, *args)):
            svc.storage.write_game_file(pid, path, content)
    return team, run, task


@pytest.mark.parametrize("response,status", [
    (report(), "no_finding"),
    (report(finding(q1="根本不存在的原文")), "unverified"),
    (report(finding(q2=REACH, s2=1)), "unverified"),
    (reply('{"findings":[]} trailing error'), "unverified"),
    (reply('{"findings":[]} ', call("write_file", path="wrong.md", content="no")), "unverified"),
])
def test_only_supported_citations_reach_the_card(handoff, response, status):
    team, run, task = handoff
    team.services.model.script = lambda *_: response
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    assert review["status"] == status and review["findings"] == [] and review["tokens"] == 15


@pytest.mark.parametrize("change", ["rewrite", "delete"])
def test_file_changes_during_review_invalidate_citations(handoff, change):
    team, run, task = handoff
    storage, pid = team.services.storage, run["project_id"]

    def respond(*_):
        if change == "delete":
            (storage.game_dir(pid) / "LEVEL.md").unlink()
        else:
            storage.write_game_file(pid, "LEVEL.md", FIXED_GAP)
        return report(finding())

    team.services.model.script = respond
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    assert review["status"] == "stale" and review["findings"] == [] and review["tokens"] == 15


def test_advice_is_delivered_only_while_both_sources_are_current(handoff):
    team, run, task = handoff
    storage = team.services.storage
    asyncio.run(review_handoff(team, run, task))
    [advice] = handoff_advice(storage, run, task)
    assert advice["detail"] == ISSUE
    assert not handoff_advice(storage, run, dict(task, role="qa"))
    assert not handoff_advice(storage, run, dict(task, id="unrelated"))
    assert not handoff_advice(storage, {**run, "acceptance": {"goal": "另一项验收"}}, task)
    storage.write_game_file(run["project_id"], "LEVEL.md", FIXED_GAP)
    assert not handoff_advice(storage, run, task)


def test_ambiguous_quote_outside_excerpt_is_rejected(handoff):
    team, run, task = handoff
    pid = run["project_id"]
    ctx = ToolContext(team.services, pid, run_id=run["id"], task_id="level", role="level_designer")
    with capture(lambda *args: record_change(ctx, *args)):
        team.services.storage.write_game_file(pid, "LEVEL.md", GAP + "\n" + "x" * EXCERPT_CHARS + "\n" + GAP)
    asyncio.run(review_handoff(team, run, task))
    assert run["handoff_reviews"][0]["status"] == "unverified"


def test_many_tasks_from_one_role_leave_room_for_another_role(handoff):
    team, run, task = handoff
    for number in range(MAX_SOURCES):
        duplicate_role = team._task(f"extra{number}", "motion_designer", "动作细节", "补充动作")
        duplicate_role["status"] = "completed"
        run["tasks"].insert(1, duplicate_role)
        task["depends_on"].append(duplicate_role["id"])
        ctx = ToolContext(team.services, run["project_id"], run_id=run["id"],
                          role=duplicate_role["role"], task_id=duplicate_role["id"])
        with capture(lambda *args: record_change(ctx, *args)):
            team.services.storage.write_game_file(run["project_id"], f"extra{number}.md", "动作细节")
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    assert review["status"] == "advice"
    payload = json.loads(team.services.model.requests[0]["messages"][1]["content"])
    assert len(payload["sources"]) == MAX_SOURCES
    assert {s["role"] for s in payload["sources"]} == {"motion_designer", "level_designer"}


@pytest.mark.parametrize("scenario", ["one_role", "agent", "expert", "qa", "playtester", "verification", "missing", "legacy"])
def test_no_model_cost_outside_the_experiment(handoff, scenario):
    team, run, task = handoff
    if scenario == "one_role":
        run["tasks"][1]["role"] = run["tasks"][0]["role"]
    elif scenario in {"qa", "playtester"}:
        task["role"] = scenario
    elif scenario in {"agent", "expert"}:
        run["mode"] = scenario
    elif scenario == "verification":
        run["purpose"] = scenario
    elif scenario == "missing":
        (team.services.storage.game_dir(run["project_id"]) / "MOTION.md").unlink()
    else:
        del run["runtime_settings"]
    asyncio.run(review_handoff(team, run, task))
    assert not team.services.model.requests and not run.get("handoff_reviews")


@pytest.mark.parametrize("scenario,status", [("transport_error", "unverified"), ("adapter_error", "unverified"),
    ("missing_usage", "no_finding"), ("retried", "no_finding"),
    ("budget", "budget_skipped"), ("stage_budget", "budget_skipped")])
def test_optional_failure_and_usage_accounting(handoff, scenario, status):
    team, run, task = handoff

    def respond(*_):
        if scenario == "transport_error":
            raise LLMError("连接中断", transport_error="ReadTimeout")
        if scenario == "adapter_error":
            raise RuntimeError("fixture provider unavailable")
        result = report()
        if scenario == "retried":
            result.retries = 1
        else:
            result.usage = {"prompt_tokens": 10}
        return result

    team.services.model.script = respond
    run["runtime_settings"]["max_run_tokens"] = 1000 if scenario == "budget" else 20000
    if scenario == "stage_budget":
        task["max_stage_tokens"] = 1000
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    skipped = status == "budget_skipped"
    assert review["status"] == status and len(team.services.model.requests) == int(not skipped)
    assert not run["token_budget"]["blocked"] and not team._pausing
    assert run_observations(run, [])["handoff_metrics"]["advisory_tokens"] == (0 if skipped else None)


@pytest.mark.parametrize("fusion", [False, True])
def test_review_uses_the_selected_producer_model_and_its_endpoint_price(handoff, fusion):
    team, run, task = handoff
    svc = team.services
    primary = svc.settings.get("llm.base_url")
    secondary = "https://producer.test/v1"
    prices = [dict(base_url=endpoint, model=model, currency="CNY", input=rate, output=rate)
              for endpoint, model, rate in [(primary, "custom", 1), (secondary, "custom", 2), (primary, "lead", 3)]]
    svc.settings.update({"llm": {"model_prices": prices, "expert_connections": [
        dict(role="producer", base_url=secondary, model="custom", api_key="review-fixture-key")]}})
    bound = FakeModel(lambda *_: report())

    def bind(config):
        assert config["base_url"] == secondary and config["api_key"] == "review-fixture-key"
        return bound

    svc.model.for_connection = bind
    if fusion:
        run["team_fusion"] = dict(lead_model="lead", executor_model="worker")
    run["runtime_settings"]["max_run_tokens"] = 20000
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    [record] = run["session_model_calls"]["handoff:" + review["id"]]
    assert review["tokens"] == 15 and record["purpose"] == PURPOSE
    requests = svc.model.requests if fusion else bound.requests
    assert record["model"] == requests[0]["model"] == ("lead" if fusion else "custom")
    assert not (bound.requests if fusion else svc.model.requests)
    assert record["pricing"]["input"] == (3 if fusion else 2)
    assert record["pricing"]["base_url"] == (primary if fusion else secondary)
    assert "review-fixture-key" not in json.dumps(record)


@pytest.mark.parametrize("runtime,source", [("codex", "codex_app_server"), ("claude_code", "claude_code_cli")])
def test_handoff_bridges_the_cli_and_accounts_for_its_review(handoff, team_cli_peer, runtime, source):
    team, run, task = handoff
    run["runtime"] = runtime
    asyncio.run(review_handoff(team, run, task))
    [review] = run["handoff_reviews"]
    assert (review["status"], review["tokens"]) == ("advice", 16), review
    [finding] = review["findings"]
    assert finding["affected_task_ids"] == [task["id"]]
    assert {item["quote"] for item in finding["evidence"]} == {REACH, GAP}
    [record] = run["session_model_calls"]["handoff:" + review["id"]]
    assert (record["source"], record["purpose"], record["role"]) == (source, PURPOSE, "producer")
    assert not team.services.model.requests


def test_forwarded_playtest_issues_do_not_count_as_a_qa_report():
    run = dict(created_at="2026-01-01T00:00:00+00:00", tasks=[])
    report = {"issues": [{"detail": ISSUE}]}
    events = [
        dict(ts="2026-01-01T00:00:02+00:00", type="task.status", task_id="play", data={"experience": report}),
        dict(ts="2026-01-01T00:00:03+00:00", type="task.status", task_id="gate",
             data={"qa": report, "termination_reason": "experience_gate"}),
        dict(ts="2026-01-01T00:00:08+00:00", type="task.status", task_id="qa", data={"qa": report}),
    ]
    before = run_observations(run, events[:2])["handoff_metrics"]["first_reports"]
    assert before == {"experience": {"seconds": 2, "task_id": "play"}}
    after = run_observations(run, events)["handoff_metrics"]["first_reports"]
    assert after == {**before, "qa": {"seconds": 8, "task_id": "qa"}}


def test_concurrent_consumer_and_restart_share_a_durable_review(handoff):
    team, run, task = handoff
    sibling = dict(task, id="other", title="复用断桥配置")
    run["tasks"].append(sibling)

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        original = team.services.model.chat

        async def slow(*args, **kwargs):
            started.set()
            await release.wait()
            return await original(*args, **kwargs)

        team.services.model.chat = slow
        first = asyncio.create_task(review_handoff(team, run, task))
        await asyncio.wait_for(started.wait(), 5)
        async def consume():
            await review_handoff(team, run, sibling)
            assert run["handoff_reviews"][0]["status"] == "advice"

        second = asyncio.create_task(consume())
        try:
            saved = team.services.storage.find_run(run["id"])
            await review_handoff(Team(team.services), saved, sibling)
            assert run_observations(saved, [])["handoff_metrics"]["advisory_tokens"] is None
            assert not second.done()
        finally:
            release.set()
            await asyncio.gather(first, second)
        await review_handoff(Team(team.services), team.services.storage.find_run(run["id"]), task)

    asyncio.run(scenario())
    assert len(team.services.model.requests) == len(run["handoff_reviews"]) == 1
    assert run["handoff_reviews"][0]["findings"][0]["affected_task_ids"] == ["bridge", "other"]
