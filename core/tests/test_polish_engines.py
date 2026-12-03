"""The polish pass runs for every engine, with verification each engine can actually perform."""
import pytest

from ruojing.capabilities import engineer_for
from ruojing.runtime.plan_tasks import ensure_polish, new_task


def plan(engine: str, scope: str = "game", polish: bool = True):
    engineer = engineer_for(engine)
    tasks = [new_task("game", engineer, "实现", "实现玩法"),
             new_task("test", "qa", "验收", "验收", ["game"])]
    run = {"production": {"polish": polish, "polish_focus": "核对音画同步。"},
           "acceptance": {"scope": scope}, "final_qa_id": "test"}
    return run, tasks, engineer


@pytest.mark.parametrize("engine,task_id", [
    ("web", "web_polish"), ("dsl", "web_polish"), ("godot", "polish"),
    ("unity", "polish"), ("wechat", "polish"), ("android", "polish"),
])
def test_polish_is_inserted_before_final_qa_for_every_engine(engine, task_id):
    run, tasks, engineer = plan(engine)
    ensure_polish(run, tasks, engineer, engine)
    polish = next(task for task in tasks if task["id"] == task_id)
    assert polish["role"] == engineer
    assert polish["depends_on"] == ["game"]
    assert tasks[-1]["depends_on"] == [task_id]
    assert "核对音画同步。" in polish["instructions"]
    assert "engine_validate" in polish["instructions"]


@pytest.mark.parametrize("engine", ["godot", "unity", "aot", "cocos", "unreal"])
def test_non_browser_polish_never_asks_for_browser_playtests(engine):
    run, tasks, engineer = plan(engine)
    ensure_polish(run, tasks, engineer, engine)
    text = tasks[-2]["instructions"]
    assert "play_game" not in text and "review_playtest" not in text
    assert "交给 QA 复验" in text and "未" in text


def test_godot_polish_does_not_treat_headless_run_as_feel_check():
    run, tasks, engineer = plan("godot")
    ensure_polish(run, tasks, engineer, "godot")
    text = tasks[-2]["instructions"]
    assert "engine_run" in text and "headless 运行只证明本次启动" in text
    assert "engine_detect" not in text


def test_native_polish_checks_toolchain_and_separates_export_from_device():
    run, tasks, engineer = plan("unity")
    ensure_polish(run, tasks, engineer, "unity")
    text = tasks[-2]["instructions"]
    assert "engine_detect" in text and "导出成功不等于已在设备上操作" in text
    assert "目标设备的输入方式" in text


def test_web_polish_keeps_browser_replay():
    run, tasks, engineer = plan("web")
    ensure_polish(run, tasks, engineer, "web")
    text = tasks[-2]["instructions"]
    assert "play_game" in text and "同一设备、操作路径和截图标签复测" in text
    assert "手机触控与安全区" in text


@pytest.mark.parametrize("scope,polish", [("asset", True), ("presentation", True), ("game", False)])
def test_polish_skipped_outside_full_quality_games(scope, polish):
    run, tasks, engineer = plan("godot", scope, polish)
    ensure_polish(run, tasks, engineer, "godot")
    assert [task["id"] for task in tasks] == ["game", "test"]
