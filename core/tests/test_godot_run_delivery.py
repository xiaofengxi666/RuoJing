import asyncio

import pytest

from conftest import call, reply, tool_results
from ruojing.engines.base import BuildResult
from ruojing.runtime.harness import HarnessSnapshot, load_harness
from ruojing.runtime.team import Team


@pytest.fixture
def publication_harness():
    """Exercise validation and approval in the host's Godot publication step."""
    content = load_harness().content
    content["hooks"] = [hook for hook in content["hooks"] if hook["id"] != "engineer-validate-before-finish"]
    return HarnessSnapshot.create("godot-publication", content)


@pytest.mark.parametrize("implement_reset", [False, True], ids=["missing-method", "matching-scripts"])
def test_expert_edits_become_playable_together(services, tmp_path_factory, monkeypatch, implement_reset,
                                               publication_harness):
    live = tmp_path_factory.mktemp("published")
    (live / "project.godot").write_text("config_version=5\n")
    main = live / "main.gd"
    interface = live / "interface.gd"
    old_main = "extends Node\n"
    old_interface = "extends Control\n"
    new_main = old_main + "func play():\n\t$Interface.reset_touch()\n"
    new_interface = old_interface + "func reset_touch():\n\tpass\n"
    main.write_text(old_main)
    interface.write_text(old_interface)
    seen_while_editing = []
    checked = []

    def engineer(messages, tools):
        steps = len(tool_results(messages))
        if steps == 0:
            return reply("", call("read_file", path="main.gd"), call("read_file", path="interface.gd"))
        if steps == 2:
            return reply("", call("write_file", path="main.gd", content=new_main))
        if steps == 3:
            seen_while_editing.append((main.read_text(), interface.read_text()))
            if implement_reset:
                return reply("", call("write_file", path="interface.gd", content=new_interface))
        return reply("已更新脚本")

    svc = services(engineer)
    project = svc.storage.create_project("熔灯", "godot", "2d", source_directory=str(live))

    async def check(game_dir):
        pair = ((game_dir / "main.gd").read_text(), (game_dir / "interface.gd").read_text())
        checked.append(pair)
        seen_while_editing.append((main.read_text(), interface.read_text()))
        ok = pair == (new_main, new_interface)
        return BuildResult(ok, "validate", "进入战斗" if ok else "缺少 reset_touch()")

    monkeypatch.setattr(svc.engine_for(project), "validate_playable", check)

    async def generate():
        team = Team(svc)
        run = team.start(project["id"], "同步战斗入口与界面脚本", mode="expert", role="godot_engineer",
                         permission_mode="full", full_access_confirmed=True,
                         harness_id=publication_harness.id, harness_snapshot=publication_harness)
        await team.active[run["id"]]
        return run

    run = asyncio.run(generate())
    assert checked == [(new_main, new_interface if implement_reset else old_interface)], run["error"]
    assert seen_while_editing == [(old_main, old_interface)] * 2
    if implement_reset:
        assert run["status"] == "completed", run["error"]
        assert (main.read_text(), interface.read_text()) == (new_main, new_interface)
    else:
        assert run["status"] == "incomplete"
        assert "reset_touch" in run["error"]
        assert (main.read_text(), interface.read_text()) == (old_main, old_interface)


@pytest.mark.parametrize("decision", ["retry", "skip"])
def test_native_gate_resumes_saved_candidate_after_user_decision(services, tmp_path_factory, monkeypatch, decision,
                                                                 publication_harness):
    live = tmp_path_factory.mktemp("published")
    (live / "project.godot").write_text("config_version=5\n")
    name = "interface.gd"
    source = "extends Control\nfunc reset_touch():\n\tpass\n"
    svc = services(lambda messages, _: reply("已更新") if tool_results(messages)
                   else reply("", call("write_file", path=name, content=source)))
    project = svc.storage.create_project("确认试玩", "godot", "2d", source_directory=str(live))
    checks = []

    async def check(directory):
        checks.append((directory / name).read_text())
        return BuildResult(True, "validate", "已进入战斗")

    monkeypatch.setattr(svc.engine_for(project), "validate_playable", check)

    async def generate():
        team = Team(svc)
        run = team.start(project["id"], "更新界面脚本", mode="expert", role="godot_engineer",
                         harness_id=publication_harness.id, harness_snapshot=publication_harness)
        rid = run["id"]
        await team.active[rid]
        assert run["status"] == "interrupted", run["error"]
        assert not checks and not (live / name).exists()
        [pending] = run["pending_calls"]
        assert pending["tool"] == "engine_validate"
        restarted = Team(svc)
        resumed = restarted.resume(rid, [dict(session_id=pending["session_id"], key=pending["key"], decision=decision)])
        await restarted.active[rid]
        return resumed

    run = asyncio.run(generate())
    if decision == "retry":
        assert run["status"] == "completed", run["error"]
        assert checks == [source] and (live / name).read_text() == source
    else:
        assert run["status"] == "incomplete", run["error"]
        assert not checks and not (live / name).exists()
