import asyncio

import pytest
from pydantic import ValidationError

from conftest import reply
from ruojing.library import LibraryConflict, SkillInput
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


def submission(**changes):
    return RunInput.model_validate({
        "prompt": "交付角色方案", "mode": "expert", "role": "artist", "permission_mode": "ask",
        "skill_ids": ["game-art"], "skill_inputs": [{"skill_id": "game-art", "version": 4,
                                                     "values": {"visual_style": "水彩", "perspective": "侧视"}}],
        **changes,
    })


def test_form_values_reach_only_matching_tasks_as_user_input(services):
    svc = services(lambda *_: reply("已交付角色方案"))
    pid = svc.storage.create_project("表单验收", "web", "2d")["id"]
    team = Team(svc)

    async def scenario():
        run = team.gateway.submit(pid, submission(), request_id="skill-form")
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        messages = svc.model.requests[0]["messages"]
        assert any(m["role"] == "user" and "水彩" in m["content"] and "侧视" in m["content"] for m in messages)
        assert all("水彩" not in m["content"] for m in messages if m["role"] == "system")
        assert run["permission_mode"] == "ask"
        frozen = team.get(run["id"])["context"]["skills"][0]
        assert frozen["version"] == 4 and frozen["input_values"]["perspective"] == "侧视"
        assert "input_values" not in next(s for s in svc.library.skills() if s["id"] == "game-art")
        assert "水彩" not in team._brief(run, {**run["tasks"][0], "role": "web_engineer"})
        assert "水彩" not in team._brief(run, {**run["tasks"][0], "skill_ids": ["game-design"]})
        assert team.gateway.submit(pid, submission(), request_id="skill-form")["id"] == run["id"]
        changed = submission(skill_inputs=[dict(skill_id="game-art", version=4, values={"visual_style": "像素"})])
        with pytest.raises(LibraryConflict):
            team.gateway.submit(pid, changed, request_id="skill-form")

    asyncio.run(scenario())


@pytest.mark.parametrize("overrides,reason", [
    ({"skill_ids": None}, "先选择"),
    ({"role": "web_engineer"}, "不适用于当前专家"),
    ({"skill_inputs": [dict(skill_id="game-art", version=3, values={"visual_style": "水彩"})]}, "版本已变化"),
    ({"skill_inputs": [dict(skill_id="game-art", version=4, values={"perspective": "无效"})]}, "可选范围"),
    ({"skill_inputs": [dict(skill_id="game-art", version=4, values={"tools": "额外工具"})]}, "没有参数"),
])
def test_rejects_unbound_or_invalid_inputs_before_scheduling(services, overrides, reason):
    svc = services(lambda *_: pytest.fail("invalid submission reached the model"))
    pid = svc.storage.create_project("参数校验", "web", "2d")["id"]
    with pytest.raises(ValueError, match=reason):
        Team(svc).gateway.submit(pid, submission(**overrides), request_id="invalid-form")
    assert svc.storage.list_runs(pid) == []


def test_skill_parameter_declarations_are_optional_and_versionable(services):
    svc = services(lambda *_: reply("done"))
    fields = dict(name="镜头", description="构图方法", instructions="按镜头构图")
    skill = svc.library.save("skills", SkillInput(**fields))
    assert not skill["parameters"]
    field = dict(key="angle", label="视角", options=["俯视", "侧视"])
    next_version = svc.library.save("skills", SkillInput(**fields, expected_version=1, parameters=[field]), skill["id"])
    assert next_version["parameters"] == [field] and next_version["version"] == 2
    with pytest.raises(ValidationError, match="不能重复"):
        SkillInput(**fields, parameters=[field, field])
    with pytest.raises(ValidationError):
        submission(skill_inputs=[dict(skill_id="game-art", version=4, values={"visual_style": "a" * 501})])
