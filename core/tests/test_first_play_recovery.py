"""First-play eligibility for archived reads and for a changed Web game."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply
from test_verify_context import exchange, available, _versioned_context
from ruojing.runtime.draft_context import compact_verification
from ruojing.runtime.quality_preview import archived_reference
from ruojing.runtime.tools import ToolContext, registry


@pytest.mark.parametrize("case", [
    "synopsis", "excerpt", "nonzero", "wrong_owner", "missing", "modified", "extra_tail", "wrong_path",
    "changed_offset", "changed_limit", "new_source", "wrong_size", "wrong_preview", "missing_footer", "no_receipt",
])
def test_archive_requires_confirmed_page_and_exact_receipt(services, case):
    from ruojing.runtime.tool_receipts import TOOL_RECEIPT_KEY

    body = ("window.onkeydown=e=>{if(e.code==='Space') play()};\n"
            "window.__ruojingInspect=()=>({phase,hits});\n"
            + "".join(f"const value{i} = {i}; // sample line and extra text\n" for i in range(640)))
    ctx = _versioned_context(services, body)
    tool = ToolContext(ctx.services, ctx.project_id, role="agent", state=ctx.state,
                       task_id="owner", run_id="run_page", active_tool="read_file")
    ctx.state["runtime_settings"] = dict(tool_output_synopsis=case != "excerpt", window_scaled_limits=False)
    args = dict(path="src/main.js", offset=10 if case == "nonzero" else 0, limit=400)
    ok, result = asyncio.run(registry.call(tool, "read_file", args, ["read_file"]))
    raw = result.text
    ref = archived_reference(raw)
    assert ok and ref and len(raw) >= 400
    ctx.archived_text = tool.archived_text
    full = tool.archived_text(ref)
    assert "const value180 =" in full and "const value180 =" not in raw
    refs = ctx.state["output_references"]
    archive = ctx.services.storage.project_dir(ctx.project_id) / refs[ref]
    if case == "wrong_owner":
        refs.clear()
    if case == "wrong_path":
        refs[ref] = "runtime/another.txt"
    if case == "missing":
        archive.rename(archive.with_name("missing.txt"))
    if case in ("modified", "extra_tail", "missing_footer"):
        changed = dict(modified=full.replace("value180", "value181"), extra_tail=full + "!",
                       missing_footer=full.rsplit("\n", 1)[0])
        archive.write_bytes(changed[case].encode())
    if case == "changed_offset":
        args["offset"] = 1
    if case == "changed_limit":
        args["limit"] = 399
    if case == "wrong_size":
        raw = raw.replace(f"共 {len(full)} 字符", "共 1 字符")
    if case == "wrong_preview":
        raw = "!" + raw[1:]
    if case == "new_source":
        ctx.services.storage.write_game_bytes(ctx.project_id, "src/main.js", (body + "0").encode())
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "已保存")
    msgs += exchange("read_file", args, raw)
    if case == "no_receipt":
        msgs[-1].pop(TOOL_RECEIPT_KEY)
    tools = available() + [dict(function=dict(name="read_tool_output")), dict(function=dict(name="play_game"))]
    original = deepcopy((msgs, tools))
    sent, shown, _ = compact_verification(msgs, tools, ctx, {}, focus="play_game")
    assert shown == (tools[-1:] if case in ("synopsis", "excerpt", "nonzero") else tools)
    if case in ("synopsis", "excerpt", "nonzero"):
        # Only reader directions change. Both the exact preview and the
        # original archive reference remain available for this play.
        more = len(body.splitlines()) - args["offset"] - args["limit"]
        preview = raw.rsplit("\n", 1)[0].replace(
            f"…（还有 {more} 行，用 offset 继续读取；需要多段时在同一步一起发出）", f"…（还有 {more} 行未展示）")
        expected = f"{preview}\n（共 {len(full)} 字符；完整输出已保存。归档编号 {ref}。）"
        assert sent[-1] == dict(msgs[-1], content=expected)
        assert tool.archived_text(ref) == full
    else:
        assert sent[-1] == msgs[-1]
    assert "const value180 =" not in str(sent)
    assert (msgs, tools) == original


def test_archived_first_read_is_followed_by_real_desktop_and_mobile_input(services):
    from test_free_delivery import GAME, route, run_game

    program = GAME + "".join(f"// line {n} " + "woven thread " * 7 + "\n" for n in range(600))
    turns = []

    def script(messages, tools):
        turns.append({t["function"]["name"] for t in tools or ()})
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=program),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=125000)
            return first
        if len(turns) == 2:
            assert "read_file" in turns[-1]
            return reply("", call("read_file", path="src/main.js", limit=400))
        if len(turns) == 3:
            assert turns[-1] == {"play_game"}
            assert any("完整输出已保存" in m["content"] for m in messages if m["role"] == "tool")
            assert "本次仅可调用 play_game。" in messages[-1]["content"]
            assert all("用 offset 继续读取" not in m["content"] and "用 read_tool_output(" not in m["content"]
                       for m in messages if m["role"] == "tool")
            assert "line 190 " not in str(messages)
            return reply("", route("desktop"))
        if len(turns) == 4:
            assert "read_file" in turns[-1] and "read_tool_output" in turns[-1]
            assert "翻页已暂停" not in messages[-1]["content"]
            assert any("用 read_tool_output(" in m["content"] for m in messages if m["role"] == "tool")
            return reply("", route("mobile"))
        return reply("两端均已点灯和重开。")

    svc = services(script)
    svc.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                             agent=dict(budget_cost_weighted=False)))
    run = run_game(svc, max_run_tokens=200000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert task["termination_reason"] == "verified_delivery"
    assert task["diagnostics"]["first_play_focus"] == dict(step=3, tools=["play_game"])
    assert {p["device"] for p in task["playtests"] if p["ok"] and len(p["checks"]) == 5} == {"desktop", "mobile"}
    assert run["token_budget"]["phase_used"]["repair"] == 0


def test_hidden_read_during_first_play_is_denied_once_then_tools_return(services):
    from test_free_delivery import GAME, route, run_game

    program = GAME + "".join(f"// line {n} " + "woven thread " * 7 + "\n" for n in range(600))
    turns, denied = [], []

    def script(messages, tools):
        turns.append({t["function"]["name"] for t in tools or ()})
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=program),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=125000)
            return first
        if len(turns) == 2:
            return reply("", call("read_file", path="src/main.js", limit=400))
        if len(turns) == 3:
            assert turns[-1] == {"play_game"}
            # The model ignores the notice and asks for the next page anyway.
            return reply("", call("read_file", path="src/main.js", offset=400, limit=400))
        if len(turns) == 4:
            denied.extend(m["content"] for m in messages if m["role"] == "tool" and "read_file" in m["content"]
                          and "不能使用工具" in m["content"])
            # The denied page never reaches the model, and the focus does not repeat.
            assert "line 450 " not in str(messages)
            assert "read_file" in turns[-1] and "翻页已暂停" not in messages[-1]["content"]
            return reply("", route("desktop"))
        if len(turns) == 5:
            return reply("", route("mobile"))
        return reply("两端均已点灯和重开。")

    svc = services(script)
    svc.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                             agent=dict(budget_cost_weighted=False)))
    run = run_game(svc, max_run_tokens=200000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert len(denied) == 1 and "play_game" in denied[0]
    assert task["diagnostics"]["first_play_focus"] == dict(step=3, tools=["play_game"])
    assert {p["device"] for p in task["playtests"] if p["ok"] and len(p["checks"]) == 5} == {"desktop", "mobile"}
    assert run["token_budget"]["phase_used"]["repair"] == 0


@pytest.mark.parametrize("edit", ["exact", "fuzzy"])
def test_edited_new_game_still_focuses_first_play(services, edit):
    """Round eight loom: a full write, one small edit_file, then a verification read."""
    from test_free_delivery import GAME, route, run_game

    program = GAME + "".join(f"// line {n} " + "woven thread " * 7 + "\n" for n in range(240))
    # Extra inner spaces only match through edit_file's lenient line matching.
    # The edit succeeds on disk but cannot be replayed as an exact substring.
    line = ("  if (phase==='ready' || phase==='done') { lights=0; phase='playing'; }\n"
            "  else if (++lights===2) phase='done';")
    old = line if edit == "exact" else line.replace("\n  else", "\n      else")
    turns = []

    def script(messages, tools):
        turns.append({t["function"]["name"] for t in tools or ()})
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=program.replace("++lights===2", "++lights===3")),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60000)
            return first
        if len(turns) == 2:
            fix = reply("", call("edit_file", path="src/main.js", old=old.replace("===2", "===3"), new=old))
            fix.usage = dict(prompt_tokens=4800, completion_tokens=65000)
            return fix
        if len(turns) == 3:
            assert "read_file" in turns[-1]
            return reply("", call("read_file", path="src/main.js", limit=400))
        if len(turns) == 4 and edit == "exact":
            assert turns[-1] == {"play_game"}
            assert "本次仅可调用 play_game。" in messages[-1]["content"]
            assert any("__ruojingInspect 字段 phase lights" in m["content"] for m in messages if m["role"] == "tool")
            return reply("", route("desktop"))
        if len(turns) == 4:
            assert "read_file" in turns[-1]
            return reply("", route("desktop"))
        if len(turns) == 5:
            return reply("", route("mobile"))
        return reply("两端均已点灯和重开。")

    svc = services(script)
    svc.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                             agent=dict(budget_cost_weighted=False)))
    run = run_game(svc, max_run_tokens=200000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    focus = task["diagnostics"].get("first_play_focus")
    if edit == "exact":
        assert focus == dict(step=4, tools=["play_game"])
    else:
        assert focus is None
    assert {p["device"] for p in task["playtests"] if p["ok"] and len(p["checks"]) == 5} == {"desktop", "mobile"}


def test_changed_game_gets_new_play_after_exploring_the_old_version(services):
    from test_candidate_review import execute
    from test_free_delivery import GAME, route

    page = ('<!doctype html><meta charset="utf-8"><title>灯塔</title>'
            '<style>button{margin:30px;padding:25px}</style><body><script>' + GAME + '</script>')

    def prepare(service, pid):
        service.storage.write_game_file(pid, "index.html", page.replace("++lights===2", "++lights===3"))

    turns = []

    def script(messages, tools):
        names = {t["function"]["name"] for t in tools or ()}
        turns.append(names)
        if len(turns) == 1:
            return reply("", call("read_file", path="index.html"))
        if len(turns) == 2:
            return reply("", call("play_game", device="desktop", name="查看旧版", steps=[
                dict(action="click", selector="#go", label="开局", capture=True)]))
        if len(turns) == 3:
            return reply("", call("engine_validate"), call("engine_run"))
        if len(turns) == 4:
            change = reply("", call("write_file", path="index.html", content=page))
            change.usage = dict(prompt_tokens=4800, completion_tokens=125000)
            return change
        if len(turns) == 5:
            assert "write_file" not in names and "read_file" in names
            return reply("", call("read_file", path="index.html"), call("engine_validate"), call("engine_run"))
        if len(turns) == 6:
            assert names == {"play_game"} and "本次改动" in messages[-1]["content"]
            return reply("", route("desktop"))
        assert "read_file" in names
        return reply("已核对点亮两次后结算。")

    svc = services(script)
    svc.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                             agent=dict(budget_cost_weighted=False)))
    run = execute(svc, "调整桌面点灯玩法，开局后点亮两盏就结算。", prepare=prepare, max_run_tokens=200000)
    task, = run["tasks"]
    assert run["maker_plan"]["scope"] == "iteration"
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert task["diagnostics"]["first_play_focus"] == dict(step=6, tools=["play_game"])
    original, revised = task["playtests"]
    assert original["ok"] and not original["checks"] and original["revision"] != revised["revision"]
    assert revised["ok"] and len(revised["checks"]) == 5
    assert [e["id"] for e in task["experience"]["evidence"]] == [revised["id"]]
    assert run["champion"]["best_revision"] == revised["revision"] and not run["champion"]["restores"]
    assert run["token_budget"]["phase_used"]["repair"] == 0


@pytest.mark.parametrize("case", ["fresh", "old", "already", "failed", "source", "contract", "baseline",
                                  "steered", "no_play", "no_version", "unchanged", "edit", "reviewing",
                                  "damaged_version", "old_unknown", "no_grant", "no_change", "project_baseline"])
def test_only_fresh_iteration_without_current_play_can_focus(case):
    from unittest.mock import Mock
    from ruojing.runtime.verification_next import first_play_focus, plan_verification

    version = dict(revision="now" if case == "unchanged" else "old")
    store = SimpleNamespace(game_revision=Mock(return_value="now"), history=SimpleNamespace(get=Mock(return_value=version)))
    state = dict(single_agent=True, file_changes=[dict(path="index.html")], maker_plan=dict(scope="iteration"),
                 maker_base_version="version", acceptance=dict(web_coverage=dict(devices=["desktop", "mobile"])),
                 engine_checks={k: dict(revision="now", ok=True) for k in ("validate", "run")}, playtests={})
    if case in ("old", "already", "failed"):
        state["playtests"]["p"] = dict(revision="old" if case == "old" else "now", ok=case != "failed")
    if case == "no_version":
        store.history.get.side_effect = KeyError("version")
    if case == "damaged_version":
        store.history.get.return_value = {}
    if case == "old_unknown":
        state["playtests"]["p"] = dict(ok=True)
    if case == "no_change":
        state["file_changes"].clear()
    if case == "project_baseline":
        state["project_baselines"] = [dict(id="base")]
    if case == "edit":
        state["maker_plan"]["scope"] = "edit"
    budget = SimpleNamespace(data=dict(limit=200000, version=2),
                             verification_balance=lambda: dict(available=18000, weighted=False))
    ctx = SimpleNamespace(state=state, services=SimpleNamespace(storage=store), run_id="run", project_id="web",
                          project=dict(engine="web"), emit=Mock(), budget_phase="verify", budget_stage_id=None,
                          subagent_id=None, verification_revision=None, token_budget=budget, check_baselines=case == "baseline")
    diag = dict(budget_phases=[dict(step=8, phase="verify")])
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=9, budget_phase="verify"), _scope=SimpleNamespace(scoped_maker=True),
                            result=SimpleNamespace(diagnostics=diag), _has_steering=Mock(return_value=case == "steered"))
    if case == "reviewing":
        agent.execution["candidate_revision"] = "now"
    if case == "no_grant":
        agent._scope.scoped_maker = False
    hints = asyncio.run(plan_verification(agent, [] if case == "no_play" else [dict(function=dict(name="play_game"))]))
    if case == "source":
        store.game_revision.return_value = "edited"
    if case == "contract":
        state["acceptance"]["goal"] = "changed"
    assert bool(hints) == (case in {"fresh", "old", "source", "contract"})
    assert first_play_focus(agent) == ("play_game" if case in {"fresh", "old"} else None)


@pytest.mark.parametrize("case", ["no_checks", "legacy", "mixed", "real_checks", "engine_failed", "route_failed"])
def test_only_checked_routes_can_outrank_otherwise_equal_iteration(case):
    from test_delivery_measurements import attempt, checks, metrics
    from ruojing.runtime.evolution import classify_agent_transition, rank_tuple

    previous = attempt(revision="v1")
    if case != "real_checks":
        previous["checks"] = []
    old = metrics([previous])
    if case == "legacy":
        old.pop("checked_route_count")
    if case == "mixed":
        old = metrics([previous, attempt(revision="v1", seed=11)])
    engine = checks("v2")
    if case == "engine_failed":
        engine["run"].update(ok=False, error_code="RUNTIME_CHECK_FAILED")
    if case == "route_failed":
        new = metrics([attempt("gameplay")])
    elif case == "mixed":
        new = metrics([attempt(seed=11)])
    else:
        from ruojing.runtime.evolution import evaluate_single_agent_checkpoint
        new = evaluate_single_agent_checkpoint(dict(id="r"), SimpleNamespace(game_revision=lambda _: "v2"),
                                               "pid", state=dict(engine_checks=engine))
    transition = classify_agent_transition(old, new, iteration=True)
    assert transition["critical_regression"] == (case in ("engine_failed", "route_failed"))
    assert transition["regressed"] == (case in ("real_checks", "engine_failed", "route_failed"))
    if case in ("no_checks", "legacy", "mixed"):
        assert rank_tuple(old, iteration=True) == rank_tuple(new, iteration=True)
        assert classify_agent_transition(old, new)["regressed"]


@pytest.mark.parametrize("case", ["explored", "legacy", "checked", "broken", "other_scope"])
def test_iteration_finalization_keeps_equal_unverified_change_only(services, monkeypatch, case):
    from unittest.mock import Mock
    from test_delivery_measurements import attempt, checks, metrics
    from ruojing.runtime.team import Team

    svc = services(lambda *_: reply("结束"))
    team = Team(svc)
    storage = svc.storage
    pid = storage.create_project("改版收尾", "web", "2d")["id"]
    previous = attempt(revision=storage.game_revision(pid))
    if case != "checked":
        previous["checks"] = []
    best = metrics([previous])
    if case == "legacy":
        best.pop("checked_route_count")
    storage.write_game_file(pid, "index.html", "<title>新版</title>")
    revision = storage.game_revision(pid)
    engine = checks(revision)
    if case == "broken":
        engine["run"].update(ok=False, error_code="RUNTIME_CHECK_FAILED")
    task = dict(id="author", role="agent", status="incomplete", engine_checks=engine)
    champion = dict(best_id="cp_00_r1", best_revision=previous["revision"], best_metrics=best, checkpoints=[])
    run = dict(id="run_final", project_id=pid, mode="agent", tasks=[task], champion=champion,
               maker_plan=dict(scope="edit" if case == "other_scope" else "iteration"))
    monkeypatch.setattr(team, "_save", lambda *_: None)
    monkeypatch.setattr(team, "_delivery_state", lambda _: ("incomplete", "新版尚未试玩"))
    restore = Mock()
    monkeypatch.setattr(team, "_restore_agent_champion", restore)
    team._finalize_agent_champion(run)
    entry, = champion["checkpoints"]
    assert entry["revision"] == revision and not entry["metrics"]["delivery_passed"]
    assert not entry["promoted"] and champion["best_revision"] == previous["revision"]
    assert entry["critical_regression"] == (case == "broken")
    assert entry["regressed"] == restore.called == (case in {"checked", "broken", "other_scope"})
