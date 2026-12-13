import json
import os
from pathlib import Path

import pytest

from conftest import FakeModel, call, creator_client, reply
from ruojing import asset_lineage
from ruojing.asset_delivery import snapshot
from ruojing.engines.godot import GodotEngine, model_observations, playtest_details, route_check
from ruojing.godot_slots import LIBRARY, _route_failure_step
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.storage import content_revision

TEMPLATE = "tpl_00000000a31e"


def test_godot_playtest_reports_completed_route_steps_and_slot_failures():
    observation = {"target": "assets/scout.glb", "slot": "scout", "step": 2, "ok": False}
    log = "\n".join((
        "RUOJING_MODEL_PROBE=" + json.dumps(observation),
        "RUOJING_ROUTE_CHECK=" + json.dumps({
            "passed": 1, "total": 24, "failed_step": 2, "reason": "Walking_A 动画未推进",
        }),
        "试玩路线的其他日志",
    ))

    assert model_observations(log) == [observation]
    assert route_check(log)["failed_step"] == 2
    assert playtest_details(log) == {
        "model_observations": [observation],
        "route_check": {"passed": 1, "total": 24, "failed_step": 2, "reason": "Walking_A 动画未推进"},
    }
    assert route_check('RUOJING_ROUTE_CHECK={"passed":25,"total":24}') is None


def test_godot_repair_accepts_legacy_failure_logs_only_for_the_exact_action_step():
    report = {
        "sha256": "a" * 64,
        "observations": [{
            "slot": "scout", "sha256": "a" * 64, "step": 2, "clip": "Walking_A", "ok": False,
        }],
        "log": "步骤 1 通过：visible = true\n步骤 2 · 巡岛员：Walking_A 动画未推进",
    }

    assert _route_failure_step(report, "scout")["step"] == 2
    report["log"] = "步骤 1 通过：visible = true\n步骤 3 通过：visible = true"
    with pytest.raises(ValueError, match="缺少动作失败前的试玩步骤"):
        _route_failure_step(report, "scout")


@pytest.mark.skipif(os.environ.get("RUOJING_RENDER_TESTS") != "1", reason="requires a rendered Godot viewport")
def test_record_route_without_slots(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        pid = client.post(f"/api/templates/{TEMPLATE}/remix", json={"name": "时序试玩"}).json()["project"]["id"]
        store = client.app.state.services.storage
        route = json.loads(store.read_game_file(pid, "ruojing-playtest.json"))
        route.pop("model_slots")
        for step in route["steps"]:
            for field in ("clip", "model_slot", "expect_forward_motion"):
                step.pop(field, None)
        store.write_game_file(pid, "ruojing-playtest.json", json.dumps(route, ensure_ascii=False))
        url = f"/api/projects/{pid}/godot-slots"
        state = client.get(url).json()
        assert state["has_route"] and not state["slots"]
        response = client.post(url, json={"expected_revision": state["revision"], "record": True})
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["ok"] and report["revision"] == state["revision"], report["log"]
        sequence = report["recording"]
        assert 8 < len(sequence["frames"]) <= sequence["sampled_frames"] <= 200
        assert len(sequence["steps"]) == len(route["steps"]) and sequence["duration_ms"] > 4000
        assert sequence["facts"]["frame_count"] == len(sequence["frames"]) and not sequence["truncated"]
        assert sequence["frames"][1]["url"] != sequence["frames"][0]["url"]
        from ruojing.trailer import media_tools
        if all(media_tools(client.app.state.services.settings)):
            assert sequence.get("video_url", "").endswith("/playtest.mp4"), sequence.get("video_error")
        print("Godot recording:", sequence["sampled_frames"], len(sequence["frames"]), sequence["duration_ms"], "ms")


def freeze_walk(data):
    document, buffer = read_glb(data)
    binary = bytearray(buffer)
    animation = next(item for item in document["animations"] if item["name"] == "Walking_A")
    for sampler in animation["samplers"]:
        accessor = document["accessors"][sampler["output"]]
        view = document["bufferViews"][accessor["bufferView"]]
        offset = view["byteOffset"] + accessor.get("byteOffset", 0)
        width = {"VEC3": 12, "VEC4": 16}[accessor["type"]]
        first = bytes(binary[offset:offset + width])
        stride = view.get("byteStride", width)
        for i in range(1, accessor["count"]):
            position = offset + i * stride
            binary[position:position + width] = first
    return write_glb(document, bytes(binary))


def test_remix_swap_and_reject_frozen_bones(tmp_path, monkeypatch):
    if not GodotEngine({}).executable():
        pytest.skip("requires the Godot 4 executable")
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        assert any(row["id"] == TEMPLATE for row in client.get("/api/templates").json())
        response = client.post(f"/api/templates/{TEMPLATE}/remix", json={"name": "潮汐信标试玩"})
        assert response.status_code == 201, response.text
        pid = response.json()["project"]["id"]
        store = client.app.state.services.storage
        url = f"/api/projects/{pid}/godot-slots"
        base = client.get(url).json()

        def replay(revision, asset=None):
            response = client.post(url, json=dict(expected_revision=revision, slot="scout", asset_id=asset))
            assert response.status_code == 200, response.text
            return response.json()

        target = base["slots"]["scout"]["target"]
        original, _ = store.read_game_bytes_snapshot(pid, target)
        healthy = replay(base["revision"])
        assert healthy["ok"] and "步骤 18 通过" in healthy["log"]
        assert {sample["slot"] for sample in healthy["observations"]} == {"scout", "lens", "gate"}
        changed = replay(base["revision"], "kaykit-mage")
        assert changed["ok"], changed["log"]
        walk = next(row for row in changed["observations"] if row["slot"] == "scout")
        assert walk["facing"]["forward_axis"] == "+Z" and walk["facing"]["moving_frames"] > 0
        assert walk["facing"]["min_dot"] == pytest.approx(1) and walk["facing"]["ok"]
        assert all("facing" not in row for row in changed["observations"] if row["slot"] != "scout")
        assert len([candidate for candidate in client.get(url).json()["candidates"]
                    if candidate["name"] == "KayKit 法师"]) == 1
        assert changed["revision"] != base["revision"] and changed["sha256"] == store.game_file_digest(pid, target)[0]
        assert client.post(url, json=dict(expected_revision=base["revision"], slot="scout")).status_code == 409

        scene, _ = store.read_game_bytes_snapshot(pid, "main.tscn")
        avatar = '[node name="Avatar" parent="Player" instance=ExtResource("2")]'
        original_scene = scene.decode("utf-8")
        assert original_scene.count(avatar) == 1
        store.write_game_file(pid, "main.tscn", original_scene.replace(avatar, avatar + "\nrotation = Vector3(0, 3.14159265, 0)"))
        before = store.game_revision(pid)
        backwards = replay(before, "kaykit-knight")
        assert not backwards["ok"] and backwards["revision"] == before
        walk = backwards["observations"][-1]
        assert walk["step"] == 2 and walk["changed_frames"] >= 2 and "移动方向不符" in walk["reason"]
        assert walk["facing"]["min_dot"] == pytest.approx(-1) and not walk["facing"]["ok"]
        assert store.game_file_digest(pid, target)[0] == changed["sha256"]
        store.write_game_file(pid, "main.tscn", original_scene)

        frozen = freeze_walk(original)
        source = store.new_asset_path(pid, "model", ".glb", "frozen")
        source.write_bytes(frozen)
        asset = store.add_asset(pid, "model", source, name="冻结巡岛员", source="upload")
        failed = replay(changed["revision"], asset["id"])
        assert not failed["ok"] and failed["revision"] == changed["revision"]
        assert "步骤 2 · 巡岛员" in failed["log"] and "移动时骨骼动画未推进" in failed["log"]
        assert failed["observations"][-1]["changed_frames"] == 0
        assert store.game_file_digest(pid, target)[0] == changed["sha256"]
        assert client.get(url).json()["report"] == failed

        # Control: frozen poses still allow the identical movement, pickups, gate and restart.
        plan = json.loads(store.read_game_file(pid, "ruojing-playtest.json"))
        del plan["steps"][1]["clip"]
        store.write_game_file(pid, "ruojing-playtest.json", json.dumps(plan))
        unknown = replay(store.game_revision(pid), asset["id"])
        assert not unknown["ok"] and "正面轴未经核验" in unknown["observations"][-1]["reason"]
        assert unknown["observations"][-1]["facing"]["min_dot"] is None
        # The control fixture changes only rotation samples; it retains its source mesh's front.
        axes = plan["model_slots"]["scout"].setdefault("forward_axes", {})
        axes[content_revision(frozen)] = axes[content_revision(original)]
        store.write_game_file(pid, "ruojing-playtest.json", json.dumps(plan))
        control = replay(store.game_revision(pid), asset["id"])
        assert control["ok"] and "步骤 18 通过" in control["log"]
        assert control["sha256"] == content_revision(frozen)

        # A blocked step cannot pass merely because its before/after positions coincide.
        plan["steps"][1]["key"] = "Down"
        store.write_game_file(pid, "ruojing-playtest.json", json.dumps(plan))
        still = replay(store.game_revision(pid))
        assert not still["ok"] and "未观测到水平位移" in still["observations"][-1]["reason"]
        assert still["observations"][-1]["facing"]["moving_frames"] == 0
        plan["steps"][1]["key"] = "Up"
        # Now use the review from the project asset library through the normal build entry point.
        del axes[content_revision(frozen)]
        store.update_asset_meta(pid, asset["id"], {"orientation_review": {"sha256": content_revision(frozen), "forward_axis": "+Z"}})
        store.write_game_file(pid, "ruojing-playtest.json", json.dumps(plan))

        store.write_game_file(pid, "MODEL_DELIVERY.json", json.dumps({"schema": 1, "models": [{"target": target}]}))
        build_url = f"/api/projects/{pid}/build"
        check = client.post(build_url, json={"action": "validate"}).json()
        assert check["ok"], check["log"]
        assert check["details"]["model_observations"]
        checks = snapshot(store, pid)["models"][0]["checks"]
        assert checks["runtime_use"]["status"] == "passed" and checks["static"]["status"] == "not_run"


@pytest.mark.skipif(os.environ.get("RUOJING_RENDER_TESTS") != "1", reason="requires Godot to replay and publish a repaired model")
def test_frozen_model_repair_replays_route_and_publishes_clip_donor(tmp_path, monkeypatch):
    godot = Path("E:/Dev/Godot_v4.7.2-stable_win64.exe/Godot_v4.7.2-stable_win64_console.exe")
    if not godot.is_file():
        pytest.skip("requires Godot 4")
    monkeypatch.setenv("GODOT", str(godot))
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        created = client.post(f"/api/templates/{TEMPLATE}/remix", json={"name": "冻结步行动作自动修复"})
        assert created.status_code == 201, created.text
        pid = created.json()["project"]["id"]
        store = client.app.state.services.storage
        url = f"/api/projects/{pid}/godot-slots"
        state = client.get(url).json()
        target = state["slots"]["scout"]["target"]
        original = store.game_file_digest(pid, target)[0]

        mage = (LIBRARY / "Mage.glb").read_bytes()
        frozen = freeze_walk(mage)
        failed_digest = content_revision(frozen)
        path = store.new_asset_path(pid, "model", ".glb", "冻结步行动作")
        path.write_bytes(frozen)
        asset = store.add_asset(
            pid, "model", path, name="冻结步行动作", source="upload",
            meta={"orientation_review": {"sha256": failed_digest, "forward_axis": "+Z"}},
        )
        failed = client.post(url, json={
            "expected_revision": state["revision"], "slot": "scout", "asset_id": asset["id"],
        })
        assert failed.status_code == 200, failed.text
        report = failed.json()
        assert not report["ok"]
        route_summary = report.get("route_check")
        assert route_summary, report["log"]
        assert route_summary["total"] == len(json.loads(store.read_game_file(pid, "ruojing-playtest.json"))["steps"])
        assert route_summary["passed"] == 1
        assert route_summary["failed_step"] == 2
        walk = next(item for item in report["observations"] if item["step"] == 2)
        assert walk["sha256"] == failed_digest and walk["clip"] == "Walking_A"
        assert store.game_revision(pid) == state["revision"]
        assert store.game_file_digest(pid, target)[0] == original

        def scripted_model(messages, tools):
            if "try_slot_candidate" in {item["function"]["name"] for item in tools}:
                prompt = messages[-1]["content"]
                assert "Walking_A" in prompt and '"failed_step": 2' in prompt
                return reply("", call("try_slot_candidate", asset_id="kaykit-knight", repair_clip=True))
            return reply("已替换失败候选的步行动作，并通过全部路线复验。")

        model = FakeModel(scripted_model)
        model.for_connection = lambda _connection: model
        client.app.state.services.model = model
        client.app.state.team._task_worker.model = model
        started = client.post(f"{url}/repair", json={
            "report_id": report["id"], "expected_revision": state["revision"],
        })
        assert started.status_code == 200, started.text
        run_id = started.json()["id"]
        import time
        run = None
        for _ in range(600):
            run = client.get(f"/api/runs/{run_id}").json()
            if run["status"] in {"completed", "failed", "cancelled", "incomplete", "interrupted"}:
                break
            time.sleep(0.1)

        assert run and run["status"] == "completed", json.dumps({
            "status": run.get("status"), "error": run.get("error"), "summary": run.get("summary"),
            "tasks": [{
                key: task.get(key) for key in ("role", "status", "error", "result", "error_code")
            } for task in run.get("tasks", [])],
        }, ensure_ascii=False)
        published = client.get(url).json()["report"]
        assert published["ok"] and published["repair_of"] == report["id"]
        assert published["repair_clip"] and published["donor"] == "kaykit-knight"
        assert published["clip"] == "Walking_A"
        assert published["failed_step"] == 2
        assert published["route_check"]["passed"] == published["route_check"]["total"]
        assert published["sha256"] != failed_digest
        assert published["sha256"] != original
        installed, _ = store.read_game_bytes_snapshot(pid, target)
        assert content_revision(installed) == published["sha256"]
        document, _ = read_glb(installed)
        assert [clip.get("name") for clip in document["animations"]].count("Walking_A") == 1


def test_version_failure_restores_previous_model_and_import_receipt(services, monkeypatch):
    service = services(lambda _: None)
    store = service.storage
    pid = store.create_project("换装回滚", "godot", "3d")["id"]
    target = "assets/scout.glb"
    assets = []
    for name in ("original", "candidate"):
        path = store.new_asset_path(pid, "model", ".glb", name)
        path.write_bytes(name.encode())
        assets.append(store.add_asset(pid, "model", path, name=name, source="upload"))
    service.import_asset(pid, assets[0]["id"], target)
    revision = store.game_revision(pid)

    def fail(*args, **kwargs):
        raise OSError("version unavailable")

    monkeypatch.setattr(store.history, "capture", fail)
    with pytest.raises(OSError, match="version unavailable"):
        asset_lineage.replace_model_version(store, pid, assets[1], target, b"candidate", content_revision(b"original"),
                                           label="角色")
    assert store.game_revision(pid) == revision
    assert asset_lineage.snapshot(store, pid)[0]["asset_id"] == assets[0]["id"]

