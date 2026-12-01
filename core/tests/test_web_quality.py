import asyncio
import json
import shutil

import pytest

from conftest import call, reply, role_of
from test_api import client
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.game_templates import MEADOW_TEMPLATE_ID
from ruojing.quality import quality_snapshot
from ruojing.runtime.team import Team, _is_model_asset_request, _workflow_plan, default_plan
from ruojing.runtime.tools import ToolContext
from ruojing.tools.builtin import ReadFileArgs, read_file

pytestmark = pytest.mark.usefixtures("scripted_playtesting")


@pytest.mark.parametrize("engine,quality,steps,rounds,polish", [
    ("web", "high", 40, 2, True), ("web", "medium", 20, 1, False),
    ("web", "low", 12, 1, False), ("web", "ultra", 64, 2, True), ("dsl", "high", 24, 2, True),
])
def test_quality_controls_actual_execution_and_is_snapshotted(services, engine, quality, steps, rounds, polish):
    engineer = f"{engine}_engineer"

    def model(messages, tools):
        if not tools:
            return reply("交付记录")
        if role_of(messages).startswith("制作人"):
            return reply("", call("submit_plan", summary="制作",
                acceptance=dict(goal="制作一个小游戏", scope="game", criteria=[
                    dict(id="validate", description="工程可校验", method="engine_validate", procedure="运行校验"),
                    dict(id="run", description="游戏可运行", method="engine_run", procedure="运行游戏"),
                ]),
                tasks=[
                    dict(id="game", role=engineer, title="实现", instructions="实现玩法"),
                    dict(id="test", role="qa", title="验收", instructions="验收", depends_on=["game"]),
                ]))
        if role_of(messages).startswith("QA"):
            return reply("", call("engine_validate"), call("engine_run"),
                         call("report_qa", passed=True, summary="适配器检查通过", issues=[]))
        return reply("已实现")

    svc = services(model)
    project = svc.storage.create_project("分档测试", engine, "2d", quality="low")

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
        if polish:
            task = polish_tasks[0]
            assert task["role"] == engineer
            if focus := run["production"].get("polish_focus"):
                assert focus in task["instructions"]
            assert "play_game" in task["instructions"] and "review_playtest" in task["instructions"]
            assert "同一设备、操作路径和截图标签复测" in task["instructions"]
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
                assert ("# 完整游戏的制作基准" in request["messages"][0]["content"]) is polish
                if quality == "ultra":
                    assert 'read_file(source="quality", path="README.md")' in request["messages"][0]["content"]
        ctx = team._ctx(run, "game", engineer)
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


@pytest.mark.parametrize("quality,reference", [("maximum", "《Saltline》"), ("ultra", "3D 画面以《Small Magic》")])
def test_3d_reference_respects_dimension_and_prototype_scope(tmp_path, quality, reference):
    settings = Settings(tmp_path / "settings.json")
    for key in ("target", "polish_focus"):
        assert reference in quality_snapshot(quality, settings, dimension="3d")[key]
        assert reference not in quality_snapshot(quality, settings, dimension="2d")[key]
    prototype = quality_snapshot(quality, settings, dimension="3d", stage="prototype")
    assert prototype["id"] == quality
    assert not prototype["polish"] and "polish_focus" not in prototype
    assert "最小可玩范围" in prototype["target"] and "《" not in prototype["target"]


def test_only_ultra_benchmarks_small_magic(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    for dimension in ("2d", "3d"):
        ultra = quality_snapshot("ultra", settings, dimension=dimension)
        for key in ("target", "polish_focus"):
            assert "《Small Magic》" in ultra[key] and "《Saltline》" not in ultra[key]
        assert "原创" in ultra["target"]
        for quality in ("low", "medium", "high", "very_high", "maximum"):
            assert "Small Magic" not in json.dumps(quality_snapshot(quality, settings, dimension=dimension), ensure_ascii=False)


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
        services = http.app.state.services
        game = services.storage.game_dir(ultra["id"])
        assert (game / "vendor/ruojing-meadow.js").is_file()
        assert (game / "vendor/ruojing-spellfx.js").is_file()
        assert not (game / "src/audio.js").exists()
        # Hold execution so this API test never requests a model or changes the project.
        async def hold(_):
            await asyncio.Event().wait()
        http.app.state.team._execute = hold
        for quality in (None, "high", "medium", "very_high", "maximum", "ultra", "low"):
            body = {"prompt": "测试质量", **({"quality": quality} if quality else {})}
            run = http.post(f"/api/projects/{medium['id']}/runs", json=body).json()
            assert run["quality"] == (quality or "medium")
            uses_reference = quality in {"high", "very_high", "maximum", "ultra"}
            assert ("reference" in run["production"]) == uses_reference
            if uses_reference:
                assert run["production"]["reference"]["id"] == "meteor-dodge"
            if quality == "high":
                context = ToolContext(services, medium["id"], state={"production": run["production"]})
                index = asyncio.run(read_file(context, ReadFileArgs(path=".", source="quality")))
                assert "assets/horizon.webp" in index and "src/flight.js" in index
                article = asyncio.run(read_file(context, ReadFileArgs(path="README.md", source="quality", limit=2)))
                assert "流星闪避" in article and "file_revisions" not in context.state
            http.post(f"/api/runs/{run['id']}/cancel")
        run = http.post(f"/api/projects/{ultra['id']}/runs", json={"prompt": "测试 Ultra 继承"}).json()
        snapshot = http.get(f"/api/runs/{run['id']}").json()["production"]
        assert snapshot["id"] == "ultra" and "3D 画面以《Small Magic》" in snapshot["target"]
        assert snapshot["reference"]["id"] == MEADOW_TEMPLATE_ID
        context = ToolContext(services, ultra["id"], state={"production": snapshot})
        index = asyncio.run(read_file(context, ReadFileArgs(path=".", source="quality")))
        assert "src/audio.js" in index and "vendor/ruojing-spellfx.js" in index
        article = asyncio.run(read_file(context, ReadFileArgs(path="README.md", source="quality", limit=2)))
        assert "风吟草甸" in article
        assert "file_revisions" not in context.state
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
    build = next(task for task in plan["tasks"] if task["id"] == "build")
    assert "素材库" in build["instructions"] and "原因" in build["instructions"]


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
