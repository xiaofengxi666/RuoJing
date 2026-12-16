"""Exercise the default path with a scripted maker and genuine browser input and files."""
import asyncio
import base64
import hashlib
import io
import json
from copy import deepcopy

import pytest
from PIL import Image

from conftest import call, reply
from ruojing.delivery import current_delivery
from ruojing.llm import LLMError
from ruojing.quality import FREE_GATES, HIGH_GATES
from ruojing.runtime.agent_delivery import verify_agent_delivery
from ruojing.runtime.playtest_images import _contact_sheet, playtest_panels
from ruojing.runtime.team import Team


GAME = """
document.body.innerHTML = '<button id="go">点亮第一盏灯</button><p id="score">0</p>';
const lamp = document.querySelector('#go');
let lights=0, phase='ready';
lamp.onclick = () => {
  if (phase==='ready' || phase==='done') { lights=0; phase='playing'; }
  else if (++lights===2) phase='done';
  lamp.textContent = phase==='done' ? '再来一局' : '点灯';
  document.querySelector('#score').textContent=String(lights);
};
window.__ruojingInspect=()=>({phase,lights});
"""


def route(device, *, target=2):
    act = dict(action="touch" if device == "mobile" else "click", selector="#go")
    return call("play_game", name="灯塔重开", device=device, steps=[
        dict(**act, label="开局", expect=dict(area="start", value="playing")),
        dict(**act, label="点亮一盏", expect=dict(area="controls", path="lights", value=1)),
        dict(**act, label="再点一盏", expect=dict(area="progress", path="lights", value=target)),
        dict(action="inspect", label="检查结束", expect=dict(area="ending", value="done")),
        dict(**act, label="重开", expect=dict(area="restart", value="playing")),
    ])


def run_game(service, **options):
    project = service.storage.create_project("灯塔", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")

    async def run_agent():
        team = Team(service)
        run = team.start(project["id"], "从零做一款点灯游戏。", mode="agent", creation_stage="deliver",
                         quality="high", game_wiki_enabled=False, knowledge_enabled=False, **options)
        await team.active[run["id"]]
        return run

    return asyncio.run(run_agent())


@pytest.mark.parametrize("vision", ["direct", "review", "unavailable", "early", "rejected", "same_model"])
def test_maker_plays_and_submits_without_production_documents(services, vision):
    turns = []
    refused = []
    reviews = []

    def script(messages, tools):
        if not tools:
            assert vision in {"direct", "review", "early", "rejected"} and "data:image/" in str(messages)
            reviews.append(len(turns))
            assert "点灯后可重开。" not in str(messages)
            assert "production_rubric" not in messages[0]["content"][0]["text"]
            return reply(json.dumps(dict(observations="局内显示点灯按钮和灯数。", limitations="无法判断音效。",
                                         issues=[dict(kind="suggestion", severity="minor", detail="偏好蓝色",
                                                      frame="frame-00.png")])))
        if vision in {"rejected", "same_model"} and "data:image/" in str(messages):
            refused.append(len(turns))
            raise LLMError("This model does not support image input", status=400)
        turns.append(messages)
        if len(turns) == 1:
            return reply("", call("write_file", path="src/main.js", content=GAME),
                         call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
        if len(turns) == 2:
            return reply("", route("desktop"), route("mobile"))
        if len(turns) == 3 and vision == "direct":
            return reply("", call("edit_file", path="style.css", edits=[dict(old="25px", new="35px")]))
        return reply("点灯后可重开。")

    service = services(script)
    assert service.settings.get("agent.native_image_input") is True
    primary = "qwen-plus" if vision in {"early", "unavailable"} else "gpt-4o-mini"
    reviewer = {"unavailable": "", "same_model": primary}.get(vision, "qwen-vl-max")
    service.settings.update(dict(llm=dict(model=primary, vision_model=reviewer, model_limits=[])))
    if vision == "review":
        service.settings.update({"agent": {"native_image_input": False}})
    run = run_game(service)
    task = run["tasks"][0]
    diag = task["diagnostics"]
    assert run["status"] == "completed", (run.get("error"), task.get("error"), diag.get("free_checks"))
    assert run["production"]["gates"] == list(FREE_GATES)
    assert not {"art_direction", "delivery_polish", "decision_probe", "component_plan"} & run["game_production"].keys()
    assert current_delivery(service.storage, run["project_id"])["accepted"]
    assert {item["id"] for item in run["quality_results"]} == {"production_scaffold", "production_input"}
    assert task["termination_reason"] == "verified_delivery"
    candidate, = diag["candidates"]
    assert candidate["status"] == "completed" and candidate["evidence"] == task["experience"]["evidence_ids"]
    if reviews:
        assert candidate["findings"][0]["level"] == "P2"
        assert task["experience"]["suggestions"] == ["偏好蓝色"]
    assert all(task["engine_checks"][key]["ok"] for key in ("validate", "run"))
    assert all("偏好蓝色" not in str(turn) for turn in turns)
    assert ("data:image/" in str(turns[2])) is (vision == "direct")
    assert ("free_visual_notice" in diag) is (vision in {"unavailable", "same_model"})
    if vision in {"rejected", "same_model"}:
        assert refused == [2]
        assert "拒收图片" in str(turns[2])
        assert not diag.get("free_images")
        assert len(task["playtests"]) == 2
        assert not any("data:image/" in str(turn) for turn in turns)
    if vision == "unavailable":
        assert "未获模型复核" in str(turns[2])
    if vision == "early":
        assert "局内显示点灯按钮和灯数" in str(turns[2])
        assert reviews == [2, 3]
    elif vision == "direct":
        assert reviews == [5, 5]
        assert [bool(p.get("visual_review")) for p in task["playtests"]] == [False, False, True, True]
    else:
        assert reviews == ([3, 3] if vision in {"review", "rejected"} else [])
    assert {p["device"] for p in task["playtests"]} == {"desktop", "mobile"}
    if vision == "direct":
        assert len(task["playtests"]) == 4
        delivered = set()
        for turn in turns:
            for message in turn:
                if not isinstance(message["content"], list):
                    continue
                for part in message["content"]:
                    if part["type"] == "image_url":
                        raw = base64.b64decode(part["image_url"]["url"].split(",", 1)[1])
                        with Image.open(io.BytesIO(raw)) as sheet:
                            delivered.add(hashlib.sha256(sheet.convert("RGB").tobytes()).digest())
        for report in task["playtests"]:
            panels = playtest_panels(report, autonomous=True)
            assert len(panels) == 4
            assert {0, 1} <= {index for index, _, _, _ in panels}
            folder = service.storage.project_dir(run["project_id"]) / report["directory"]
            expected = _contact_sheet(folder, panels)
            assert hashlib.sha256(expected.tobytes()).digest() in delivered, report["id"]
        assert len({item["revision"] for item in task["playtests"]}) == 2
        assert set(diag["free_images"]) == {item["id"] for item in task["playtests"]}
        assert "原路线复玩" in str(turns[-1]) and "data:image/" in str(turns[-1])
    elif vision in {"review", "rejected", "early"}:
        assert all(p.get("visual_review") for p in task["playtests"])
        assert "局内显示点灯按钮和灯数" in str(turns[-1])
    if vision == "direct":
        for field, value in (("status", "checking"), ("revision", "old"), ("contract_hash", "old")):
            tasks = deepcopy(run["tasks"])
            tasks[0]["diagnostics"]["candidates"][-1][field] = value
            status, message = verify_agent_delivery(service.storage, deepcopy(run), tasks)
            assert status == "incomplete" and "候选版本" in message
    # Neither a stale route nor a changed image can pass by retaining the summary.
    tasks = deepcopy(run["tasks"])
    tasks[0]["playtests"][-1]["screenshots"][0]["sha256"] = "0" * 64
    assert verify_agent_delivery(service.storage, deepcopy(run), tasks)[0] == "incomplete"


def test_failed_assertion_is_not_a_missing_check_or_a_pass(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return reply("", call("write_file", path="src/main.js", content=GAME),
                         call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
        if len(turns) == 2:
            return reply("", route("desktop", target=3))
        return reply("交稿")

    service = services(script)
    run = run_game(service)
    assert run["status"] == "incomplete"
    assert "实测未通过" in str(turns[-1]) and "实际 2" in str(turns[-1])
    assert "未验证" in str(turns[-1]) and "mobile" in str(turns[-1])
    assert len(run["tasks"][0]["playtests"]) == 1
    report, = run["tasks"][0]["playtests"]
    assert "fail" in {tag for _, _, tag, _ in playtest_panels(report, autonomous=True)}
    assert not current_delivery(service.storage, run["project_id"])["accepted"]


def test_explicit_visual_requirement_preserves_full_contract(services):
    service = services(lambda *_: reply("未交稿"))
    run = run_game(service, require_visual_review=True)
    assert not run["game_production"].get("autonomous")
    assert run["production"]["gates"] == list(HIGH_GATES)
    assert run["status"] != "completed"


def test_early_submission_gets_a_real_frame_and_continuation_stays_free(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return reply("", call("write_file", path="src/main.js", content=GAME))
        return reply("交稿")

    service = services(script)
    run = run_game(service)
    assert run["status"] == "incomplete"
    assert "首屏检查" in str(turns[2])
    frame, = run["tasks"][0]["playtests"]
    assert frame["ok"] and frame["screenshots"] and not frame["input_actions"]
    assert not current_delivery(service.storage, run["project_id"])["accepted"]

    async def resume():
        team = Team(service)
        again = team.start(run["project_id"], "继续制作", mode="agent", creation_stage="deliver",
                           quality="high", game_wiki_enabled=False, knowledge_enabled=False)
        await team.active[again["id"]]
        return again

    retry = asyncio.run(resume())
    assert retry["game_production"].get("autonomous")
    assert retry["status"] == "incomplete"
    assert retry["acceptance"] == run["acceptance"]


def test_failure_returns_to_same_maker_for_repair_and_retest(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        match len(turns):
            case 1:
                return reply("", call("write_file", path="src/main.js", content=GAME.replace("++lights", "lights")),
                             call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            case 2:
                return reply("", route("mobile"))
            case 4:
                return reply("", call("edit_file", path="src/main.js",
                                      edits=[dict(old="if (lights===2)", new="if (++lights===2)")]))
            case 5:
                return reply("", route("desktop"), route("mobile"))
            case _:
                return reply("已检查")

    service = services(script)
    service.settings.update({"llm": {"vision_model": ""}})
    run = run_game(service)
    assert "实测未通过" in str(turns[3]) and "实际 0" in str(turns[3])
    assert run["status"] == "completed", run.get("error")
    task, = run["tasks"]
    assert [row["ok"] for row in task["playtests"]] == [False, True, True]
    final = service.storage.game_revision(run["project_id"])
    assert all(row["revision"] == final for row in task["experience"]["evidence"])
    assert "未获模型复核" in run["summary"]
