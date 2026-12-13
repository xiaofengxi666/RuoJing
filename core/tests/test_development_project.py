"""Project conversion checks using isolated, explicitly synthetic game records."""
import asyncio
import copy
import json

import pytest

from conftest import reply
from test_api import client
from ruojing.capabilities import BROWSER_ENGINES, ENGINE_IDS, engineer_for
from ruojing.development import DraftFromProject, DraftGenerate, DraftVersion
from ruojing.events import now
from ruojing.library import LibraryConflict
from ruojing.storage import _write_json, new_id


def source_project(svc, engine="web"):
    project = svc.storage.create_project("合成测试 · 触控跑酷", engine, "2d", "合成项目目标：触控移动、暂停、重开与分数复位。")
    run = dict(id=new_id("run"), project_id=project["id"], prompt="合成任务：实现暂停与重新开始。", mode="team", role=None,
               status="completed", created_at=now(), finished_at=now(), plan_summary="先实现输入，再检查状态复位。",
               summary="合成记录：工程实现完成，体验验收仍需核对。", error="", usage={"prompt_tokens": 0, "completion_tokens": 0},
               tasks=[dict(id="synthetic_engineering", role=engineer_for(engine), title="实现暂停和重开", status="completed",
                           instructions="状态集中管理，重开时复位计时、分数和输入状态。"),
                      dict(id="synthetic_art", role="artist", title="绘制触控图标", status="failed",
                           instructions="为手机按钮制作统一尺寸的可读图标。")],
               acceptance={"criteria": [{"description": "重开后分数归零且输入可用", "method": "play_game", "procedure": "重开后观察状态。"}]},
               context={"team": {"members": [{"role": engineer_for(engine), "instructions": "先交付可运行工程，再交接状态表。"},
                                             {"role": "playtester", "instructions": "试玩触控重开并记录分数。"}]}})
    svc.storage.save_run(run)
    _write_json(svc.storage.project_dir(project["id"]) / "canvas.json", dict(version=1, edges=[], nodes=[
        dict(id="synthetic_params", type="params", name="触控参数", x=0, y=0,
             data={"items": [dict(id="synthetic_speed", key="speed", label="移动速度", kind="number", value=120,
                                  binding={"file": "src/main.js", "anchor": "speed = 120"})]}),
        dict(id="synthetic_rule", type="rule", name="开始时初始化", x=300, y=0, exec={"role": "qa", "skill_ids": ["synthetic-local-skill"]},
             data={"when": "", "then": "", "structure": {"event": {"kind": "start", "subject": "角色"}, "conditions": [],
                   "actions": [{"id": "synthetic_set", "kind": "set", "target": "移动速度", "target_ref": {"node_id": "synthetic_params", "item_id": "synthetic_speed"}, "value": "120"}]}}),
    ]))
    return project, run


@pytest.mark.parametrize("engine", sorted(ENGINE_IDS))
@pytest.mark.parametrize("kind", ["skill", "expert", "plugin"])
def test_project_converts_to_valid_resource_for_each_engine(services, engine, kind):
    svc = services(lambda *_: reply())
    project, run = source_project(svc, engine)
    tracked = [svc.storage.project_dir(project["id"]) / "project.json", svc.storage.project_dir(project["id"]) / "canvas.json",
               svc.storage.project_dir(project["id"]) / "runs" / f"{run['id']}.json"]
    before = {path: path.read_bytes() for path in tracked}
    doc = svc.development.from_project(DraftFromProject(project_id=project["id"], kind=kind, focus="重点整理状态复位和专家交接。", request_id="synthetic-conversion"))
    assert doc["kind"] == kind
    assert doc["source_project"]["project_id"] == project["id"]
    assert doc["source_project"]["run_ids"] == [run["id"]]
    assert doc["source_project"]["canvas_count"] == 2
    assert doc["source_project"]["available"] is True
    assert doc["calls"] == [] and doc["installations"] == [] and doc["trials"] == []
    assert svc.development.normalize(kind, doc["artifact"]) == doc["artifact"]
    if kind == "expert":
        members = {member["role"]: member["instructions"] for member in doc["artifact"]["members"]}
        assert {"producer", engineer_for(engine), "qa", "artist"} <= members.keys()
        assert members[engineer_for(engine)] == "先交付可运行工程，再交接状态表。"
        assert ("playtester" in members) == (engine in BROWSER_ENGINES)
        if engine in BROWSER_ENGINES:
            assert members["playtester"] == "试玩触控重开并记录分数。"
        assert doc["artifact"]["skill_ids"] == []
    elif kind == "plugin":
        assert len(doc["artifact"]["skills"]) == 2
        assert all(("playtester" in skill["roles"]) == (engine in BROWSER_ENGINES) for skill in doc["artifact"]["skills"])
        templates = {preset["name"]: preset for preset in doc["artifact"]["canvas"]}
        assert templates["触控参数"]["data"]["items"][0]["binding"] is None
        assert "structure" not in templates["开始时初始化"]["data"]
        assert templates["开始时初始化"]["data"]["then"]
        assert all(preset["skill_ids"] == [] for preset in templates.values())
    else:
        assert doc["artifact"]["engines"] == [engine]
        assert ("playtester" in doc["artifact"]["roles"]) == (engine in BROWSER_ENGINES)
        assert "状态复位和专家交接" in doc["artifact"]["instructions"]
        assert "failed" in doc["artifact"]["instructions"], "unsuccessful source tasks must remain identifiable"
    assert {path: path.read_bytes() for path in tracked} == before
    assert len(svc.storage.list_projects()) == 1


def test_conversion_retries_reuse_the_draft_and_source_snapshot_survives_removal(services):
    svc = services(lambda *_: reply())
    project, _ = source_project(svc)
    body = DraftFromProject(project_id=project["id"], kind="skill", request_id="synthetic-retry")
    doc = svc.development.from_project(body)
    assert svc.development.from_project(body)["id"] == doc["id"]
    assert len(svc.development.list()) == 1
    with pytest.raises(LibraryConflict):
        svc.development.from_project(body.model_copy(update={"kind": "plugin"}))
    # Removing only the isolated fixture's metadata simulates an unavailable source project.
    (svc.storage.project_dir(project["id"]) / "project.json").unlink()
    recovered = svc.development.from_project(body)
    assert recovered["id"] == doc["id"] and recovered["source_project"]["available"] is False
    assert recovered["source_project"]["context"] == doc["source_project"]["context"]


def test_empty_project_conversion_is_editable_and_plugin_has_a_fallback_template(services):
    svc = services(lambda *_: reply())
    project = svc.storage.create_project("合成空白工程", "godot", "2d")
    preview = svc.development.project_source(project["id"])
    assert preview["run_count"] == preview["task_count"] == preview["canvas_count"] == 0
    doc = svc.development.from_project(DraftFromProject(project_id=project["id"], kind="plugin", name="自定义合成转换", request_id="synthetic-empty"))
    assert doc["name"] == "自定义合成转换"
    assert "尚无任务记录" in doc["source_project"]["context"]
    assert len(doc["artifact"]["canvas"]) == 1
    installed = svc.development.install(doc["id"], DraftVersion(expected_version=doc["version"]))
    assert installed["installations"][0]["available"]


def test_conversion_uses_only_five_recent_runs_and_eight_portable_nodes(services):
    svc = services(lambda *_: reply())
    project, run = source_project(svc)
    for index in range(7):
        another = {**copy.deepcopy(run), "id": new_id("run"), "created_at": f"2026-11-0{index + 1}T00:00:00Z"}
        svc.storage.save_run(another)
    path = svc.storage.project_dir(project["id"]) / "canvas.json"
    doc = json.loads(path.read_text("utf-8"))
    base = doc["nodes"][0]
    doc["nodes"] = [{**copy.deepcopy(base), "id": f"synthetic_node_{index}", "name": f"合成模板 {index}"} for index in range(12)]
    _write_json(path, doc)
    snapshot = svc.development.project_source(project["id"])
    assert snapshot["run_count"] == 5 and snapshot["canvas_count"] == 8
    assert len(snapshot["context"]) <= 6500


@pytest.mark.parametrize("kind", ["skill", "expert", "plugin"])
def test_ai_refinement_uses_the_frozen_project_snapshot(services, kind):
    seen = []

    def respond(messages, _):
        seen.append(messages[-1]["content"])
        artifact = json.loads(messages[-1]["content"].split("当前草稿：\n", 1)[1].split("\n本次需求：\n", 1)[0])
        return reply(json.dumps({"artifact": artifact, "summary": "合成模型已整理项目方法。"}, ensure_ascii=False))

    svc = services(respond)
    project, _ = source_project(svc)
    doc = svc.development.from_project(DraftFromProject(project_id=project["id"], kind=kind, request_id="synthetic-ai"))
    svc.storage.update_project(project["id"], description="之后修改的合成项目目标，不属于旧快照。")

    async def refine():
        svc.development.generate(doc["id"], DraftGenerate(expected_version=doc["version"], prompt="提炼可复用的状态管理方法。", request_id="synthetic-ai-call"))
        await svc.development._jobs[doc["id"]]

    asyncio.run(refine())
    completed = svc.development.get(doc["id"])
    assert completed["calls"][0]["status"] == "completed"
    assert "触控移动、暂停、重开" in seen[0]
    assert "之后修改的合成项目目标" not in seen[0]
    assert completed["source_project"]["context"] == doc["source_project"]["context"]


def test_project_conversion_api_preview_create_and_retry(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        project = http.post("/api/projects", json={"name": "合成 API 转换工程", "engine": "web", "dimension": "2d", "description": "复用暂停流程"}).json()
        preview = http.get(f"/api/development/projects/{project['id']}/source")
        assert preview.status_code == 200 and preview.json()["name"] == project["name"]
        body = dict(project_id=project["id"], kind="expert", focus="制作人与 QA 的交接", request_id="synthetic-api-convert")
        first = http.post("/api/development/from-project", json=body)
        assert first.status_code == 201
        again = http.post("/api/development/from-project", json=body)
        assert again.status_code == 201 and again.json()["id"] == first.json()["id"]
        assert len(http.get("/api/projects").json()) == 1
        assert http.get(f"/api/projects/{project['id']}/runs").json() == []
        assert http.get("/api/development/projects/prj_missing_synthetic/source").status_code == 404
