import asyncio
import json
import shutil

import pytest

from conftest import call, reply, role_of
from test_api import client
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.quality import quality_snapshot
from ruojing.runtime.team import Team, _is_model_asset_request, _workflow_plan, default_plan

pytestmark = pytest.mark.usefixtures("scripted_playtesting")


@pytest.mark.parametrize("quality,steps,rounds,polish", [
    ("high", 24, 2, True), ("medium", 20, 1, False), ("low", 12, 1, False), ("ultra", 24, 2, True),
])
def test_quality_controls_actual_execution_and_is_snapshotted(services, quality, steps, rounds, polish):
    def model(messages, tools):
        if not tools:
            return reply("交付记录")
        if role_of(messages).startswith("制作人"):
            return reply("", call("submit_plan", summary="制作", tasks=[
                dict(id="game", role="web_engineer", title="实现", instructions="实现玩法"),
                dict(id="test", role="qa", title="验收", instructions="验收", depends_on=["game"]),
            ]))
        if role_of(messages).startswith("QA"):
            return reply("", call("engine_validate"), call("engine_run"),
                         call("report_qa", passed=True, summary="适配器检查通过", issues=[]))
        return reply("已实现")

    svc = services(model)
    project = svc.storage.create_project("分档测试", "web", "2d", quality="low")

    async def build(*args, **kwargs):
        return dict(ok=True, action=args[1], log="测试适配器", artifacts=[])

    svc.build = build

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作一个小游戏", quality=quality)
        svc.settings.update({"creation": {"quality": "medium"}, "agent": {"max_steps": 1, "max_fix_rounds": 0}})
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert run["quality"] == quality
        assert run["production"]["max_steps"] == steps
        assert run["production"]["max_fix_rounds"] == rounds
        assert run["production"]["polish"] is polish
        polish_tasks = [task for task in run["tasks"] if task["id"] == "web_polish"]
        assert len(polish_tasks) == int(polish)
        if focus := run["production"].get("polish_focus"):
            assert focus in polish_tasks[0]["instructions"]
        final = next(task for task in run["tasks"] if task["id"] == run["final_qa_id"])
        assert final["depends_on"] == ["playtest"]
        experience = next(task for task in run["tasks"] if task["id"] == run["final_playtest_id"])
        assert experience["depends_on"] == (["web_polish"] if polish else ["game"])
        assert experience["experience"]["passed"]
        assert svc.storage.find_run(run["id"])["production"] == run["production"]
        assert svc.storage.get_project(project["id"])["quality"] == "low"
        for request in svc.model.requests:
            if request["tools"]:
                assert run["production"]["label"] in request["messages"][0]["content"]
        ctx = team._ctx(run, "game", "web_engineer")
        from ruojing.tools.builtin import read_project, NoArgs
        assert (await read_project(ctx, NoArgs()))["project"]["quality"] == quality

    asyncio.run(main())


def test_quality_keeps_explicit_resource_limits(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    settings.update({"agent": {"max_steps": 3, "max_fix_rounds": 0}})
    for quality in ("medium", "high", "very_high", "maximum", "ultra", "low"):
        assert quality_snapshot(quality, settings)["max_steps"] == 3
        assert quality_snapshot(quality, settings)["max_fix_rounds"] == 0
    with pytest.raises(ValueError):
        quality_snapshot("invalid", settings)


@pytest.mark.parametrize("quality", ["maximum", "ultra"])
def test_3d_reference_respects_dimension_and_prototype_scope(tmp_path, quality):
    settings = Settings(tmp_path / "settings.json")
    for key in ("target", "polish_focus"):
        assert "《Saltline》" in quality_snapshot(quality, settings, dimension="3d")[key]
        assert "《Saltline》" not in quality_snapshot(quality, settings, dimension="2d")[key]
    prototype = quality_snapshot(quality, settings, dimension="3d", stage="prototype")
    assert prototype["id"] == quality
    assert not prototype["polish"] and "polish_focus" not in prototype
    assert "最小可玩范围" in prototype["target"] and "《Saltline》" not in prototype["target"]


def test_project_and_run_quality_api_defaults_overrides_and_validation(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        assert http.get("/api/settings").json()["creation"]["quality"] == "high"
        base = {"name": "质量测试", "engine": "web", "dimension": "2d"}
        high = http.post("/api/projects", json=base).json()
        assert high["quality"] == "high"
        assert http.put("/api/settings", json={"creation": {"quality": "low"}}).status_code == 200
        assert http.post("/api/projects", json=base).json()["quality"] == "low"
        medium = http.post("/api/projects", json={**base, "quality": "medium"}).json()
        assert http.get(f"/api/projects/{medium['id']}").json()["quality"] == "medium"
        assert http.put("/api/settings", json={"creation": {"quality": "ultra"}}).status_code == 200
        ultra = http.post("/api/projects", json={**base, "name": "Ultra 质量测试", "dimension": "3d",
                                                "creation_stage": "deliver"}).json()
        assert ultra["quality"] == "ultra"
        # Hold execution so this API test never requests a model or changes the project.
        async def hold(_):
            await asyncio.Event().wait()
        http.app.state.team._execute = hold
        for quality in (None, "high", "medium", "very_high", "maximum", "ultra", "low"):
            body = {"prompt": "测试质量", **({"quality": quality} if quality else {})}
            run = http.post(f"/api/projects/{medium['id']}/runs", json=body).json()
            assert run["quality"] == (quality or "medium")
            http.post(f"/api/runs/{run['id']}/cancel")
        run = http.post(f"/api/projects/{ultra['id']}/runs", json={"prompt": "测试 Ultra 继承"}).json()
        snapshot = http.get(f"/api/runs/{run['id']}").json()["production"]
        assert snapshot["id"] == "ultra" and "《Saltline》" in snapshot["target"]
        http.post(f"/api/runs/{run['id']}/cancel")
        for invalid in ("invalid", "", 1):
            assert http.post("/api/projects", json={**base, "quality": invalid}).status_code == 422
            assert http.post(f"/api/projects/{medium['id']}/runs", json={"prompt": "测试", "quality": invalid}).status_code == 422
            assert http.put("/api/settings", json={"creation": {"quality": invalid}}).status_code == 422


def test_legacy_project_defaults_high_and_other_engines_keep_original_flow(services):
    svc = services(lambda *_: reply("完成"))
    project = svc.storage.create_project("旧项目", "web", "2d")
    legacy = {k: v for k, v in project.items() if k != "quality"}
    (svc.storage.project_dir(project["id"]) / "project.json").write_text(json.dumps(legacy), "utf-8")
    other = svc.storage.create_project("其他引擎", "godot", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "继续制作")
        assert run["quality"] == "high"
        await team.cancel(run["id"])
        run = team.start(other["id"], "继续制作", quality="low")
        assert "production" not in run
        await team.cancel(run["id"])
    asyncio.run(main())
    plan = default_plan(project, "制作小游戏")
    assert not any(task["role"] in {"artist", "modeler"} for task in plan["tasks"])


def test_model_viewer_request_uses_asset_flow_without_audio():
    project = {"engine": "web", "dimension": "3d"}
    plan = default_plan(project, "请用 HTML 制作终末地洛茜这个人物 3D 建模并展示")

    assert [task["role"] for task in plan["tasks"]] == ["modeler", "web_engineer"]
    assert not any(task["role"] == "sound_designer" for task in plan["tasks"])
    assert plan["acceptance"]["scope"] == "presentation"
    assert plan["tasks"][1]["depends_on"] == ["model"]


def test_custom_workflow_can_deliver_viewer_without_model_task():
    plan = _workflow_plan({"engine": "web", "dimension": "3d"}, "展示洛茜的 3D 模型网页", ["viewer"])
    assert [task["id"] for task in plan["tasks"]] == ["viewer"]
    assert plan["tasks"][0]["depends_on"] == []
    assert plan["acceptance"]["scope"] == "presentation"


def test_custom_workflow_preserves_only_selected_dependencies():
    plan = _workflow_plan({"engine": "web", "dimension": "3d"}, "展示洛茜", ["design", "viewer"])
    assert [task["id"] for task in plan["tasks"]] == ["design", "viewer"]
    assert plan["tasks"][1]["depends_on"] == ["design"]


def test_negated_game_terms_do_not_turn_a_model_viewer_into_a_game_request():
    prompt = "展示洛茜的 3D 模型，一个 Web 页面，可以旋转缩放；不需要游戏玩法、不需要音效、不需要敌人。"
    assert _is_model_asset_request(prompt)


def test_web_game_request_keeps_audio_flow():
    project = {"engine": "web", "dimension": "3d"}
    plan = default_plan(project, "制作一个 HTML 3D 游戏，包含角色战斗和关卡")

    assert any(task["role"] == "sound_designer" for task in plan["tasks"])
    assert any(task["role"] == "web_engineer" for task in plan["tasks"])


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_validation_checks_inline_code_css_resources_and_versioned_urls(tmp_path):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    engine.scaffold(tmp_path, {"name": "测试", "dimension": "2d"})
    page = tmp_path / "index.html"
    original = page.read_text("utf-8")
    page.write_text(original.replace('src="src/main.js"', 'src="src/main.js?v=2#ready"') +
                    '<!-- <img src="comment-only.png"> --><a href="#start">开始</a>' +
                    '<script type="application/ld+json">{"name":"test"}</script>', "utf-8")
    assert asyncio.run(engine.validate(tmp_path)).ok
    page.write_text(original + '<script>function broken( {</script>', "utf-8")
    failed = asyncio.run(engine.validate(tmp_path))
    assert not failed.ok and "内联脚本" in failed.log
    page.write_text(original + '<script type="module">import "./absent.js";</script>', "utf-8")
    assert "absent.js" in asyncio.run(engine.validate(tmp_path)).log
    page.write_text(original, "utf-8")
    (tmp_path / "style.css").write_text('body {background: url("./assets/missing.png?v=1")} /* url(ignored.png) */', "utf-8")
    failed = asyncio.run(engine.validate(tmp_path))
    assert not failed.ok and "missing.png" in failed.log and "ignored.png" not in failed.log
    (tmp_path / "assets/missing.png").write_bytes(b"placeholder")
    assert asyncio.run(engine.validate(tmp_path)).ok
