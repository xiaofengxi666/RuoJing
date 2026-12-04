import asyncio
import json

import pytest

from test_canvas import creator  # noqa: F401
from test_canvas_experience import COINS, target
from test_storage_api import directory_link


GOAL = {
    "strategy": "seek", "reward_state": "score", "first_seed": 31, "seeds": 3,
    "points": [target(0.32, 100, 100), target(0.65, 100, 100), target(2, 100, 100)],
    "persona": {"preset": "skilled", "reaction_delay_ms": 100},
}


@pytest.fixture
def variant_project(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("隔离试玩", "dsl", "2d")["id"]
    source = COINS.read_text(encoding="utf-8")
    storage.write_game_file(pid, "main.rj", source)
    storage.write_game_file(pid, "config/shared.json", '{"unchanged":true}')
    return storage, pid, f"/api/projects/{pid}/canvas/variants", source


def candidate(variant_id, files):
    return {"id": variant_id, "label": variant_id, "summary": "同条件比对收集时间", "files": files}


def compare_body(storage, pid, variants):
    return {"expected_source_revision": storage.source_revision(pid), "goal": GOAL, "variants": variants}


def test_real_parallel_comparison_is_isolated_and_the_report_can_be_applied(creator, variant_project, monkeypatch):
    storage, pid, endpoint, source = variant_project
    live = storage.game_dir(pid)
    revision = storage.source_revision(pid)
    fast = source.replace("float = 4", "float = 8")
    slow = source.replace("float = 4", "float = 1")
    cases = [
        candidate("fast", {"main.rj": fast, "config/fast.json": '{"mode":"fast"}'}),
        candidate("slow", {"main.rj": slow}),
    ]
    assert creator.get(endpoint).json() == {"source_revision": revision, "report": None}
    engine = creator.app.state.services.engines["dsl"]
    real_bots = engine.bots
    snapshots = {}
    started = asyncio.Event()

    async def observe_bots(snapshot, **options):
        assert snapshot != live and not snapshot.is_relative_to(live)
        assert (live / "main.rj").read_bytes() == source.encode()
        assert not (live / "config/fast.json").exists()
        assert (snapshot / "config/shared.json").read_text(encoding="utf-8") == '{"unchanged":true}'
        snapshots[snapshot] = ((snapshot / "main.rj").read_text(encoding="utf-8"),
                               (snapshot / "config/fast.json").exists(), options)
        if len(snapshots) == 3:
            started.set()
        await asyncio.wait_for(started.wait(), timeout=5)
        measured = await real_bots(snapshot, **options)
        assert (live / "main.rj").read_bytes() == source.encode()
        return measured

    monkeypatch.setattr(engine, "bots", observe_bots)
    response = creator.post(endpoint, json=compare_body(storage, pid, cases))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["source_revision"] == revision
    assert report["goal"]["persona"]["reaction_delay_ms"] == 100
    assert {(text, sidecar) for text, sidecar, _ in snapshots.values()} == {
        (source, False), (fast, True), (slow, False),
    }
    expected_options = dict(seeds=3, first_seed=31, seconds=2, reward_state="score", strategy="seek",
                            persona=dict(reactionDelayMs=100, mistakeRate=0, exploreRate=0, firstScreenOnly=False))
    assert all(options == expected_options for _, _, options in snapshots.values())
    assert all(not snapshot.exists() for snapshot in snapshots)
    assert storage.source_revision(pid) == revision

    quick, delayed = report["variants"]
    assert report["recommended_variant_id"] == quick["id"] == "fast"
    assert delayed["id"] == "slow"
    assert report["baseline_endings"] == quick["endings"] == {"win": 3}
    assert delayed["endings"] == {}
    samples = [report["baseline"], quick["sample"], delayed["sample"]]
    assert [sample["distance"] for sample in samples] == [100, 0, 200]
    assert [row["distance_delta"] for row in (quick, delayed)] == [-100, 100]
    assert [[point["reward"] for point in sample["points"]] for sample in samples] == [
        [0, 100, 100], [100, 100, 100], [0, 0, 100],
    ]
    assert all([episode["seed"] for episode in sample["episodes"]] == [31, 32, 33] for sample in samples)
    assert set(quick["changed_files"]) == {"main.rj", "config/fast.json"}
    assert quick["files"] == cases[0]["files"]
    assert quick["candidate_revision"] != delayed["candidate_revision"] != revision
    saved = storage.project_dir(pid) / "canvas-variants.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == report
    assert creator.get(endpoint).json() == {"source_revision": revision, "report": report}

    apply_body = {"expected_source_revision": revision}
    apply_url = f'{endpoint}/{report["id"]}/apply/fast'
    assert creator.post(f"{endpoint}/missing/apply/fast", json=apply_body).status_code == 404
    assert creator.post(f'{endpoint}/{report["id"]}/apply/missing', json=apply_body).status_code == 404
    (live / "main.rj").write_bytes((source + "\n// 外部编辑\n").encode())
    conflict = creator.post(apply_url, json=apply_body)
    assert conflict.status_code == 409, conflict.text
    assert (live / "main.rj").read_text(encoding="utf-8").endswith("// 外部编辑\n")
    assert not (live / "config/fast.json").exists()

    storage.write_game_file(pid, "main.rj", source)
    bus = creator.app.state.services.bus
    publish = bus.publish
    updated = []

    def publish_on_event_loop(event_type, project_id, data=None, **kwargs):
        if event_type == "file.updated" and project_id == pid:
            asyncio.get_running_loop()
            updated.append(data["path"])
        return publish(event_type, project_id, data, **kwargs)

    monkeypatch.setattr(bus, "publish", publish_on_event_loop)
    applied = creator.post(apply_url, json=apply_body)
    assert applied.status_code == 200, applied.text
    assert set(applied.json()["applied_files"]) == {"main.rj", "config/fast.json"}
    assert applied.json()["previous_revision"] == revision
    assert applied.json()["new_revision"] == quick["candidate_revision"] == storage.source_revision(pid)
    assert (live / "main.rj").read_bytes() == fast.encode()
    assert (live / "config/fast.json").read_text(encoding="utf-8") == '{"mode":"fast"}'
    assert set(updated) == {"main.rj", "config/fast.json"}
    assert creator.get(endpoint).json() == {"source_revision": quick["candidate_revision"], "report": report}
    assert creator.post(apply_url, json=apply_body).status_code == 409


@pytest.mark.parametrize("path", [
    "../evil.rj", "..\\evil.rj", "/other.rj", "C:\\outside.rj", ".GiT/config", "nested/runtime/service.json",
    "export/web/index.html", "config/CON.json", "config/main.rj:stream", "config/./main.rj",
])
def test_compare_rejects_unsafe_paths(creator, variant_project, path):
    storage, pid, endpoint, source = variant_project
    response = creator.post(endpoint, json=compare_body(storage, pid, [candidate("test", {path: source})]))
    assert response.status_code == 422, response.text
    assert creator.get(endpoint).json()["report"] is None
    assert storage.read_game_file(pid, "main.rj") == source


def test_compare_enforces_request_limits_and_dsl_engine_scope(creator, variant_project):
    storage, pid, endpoint, source = variant_project
    valid = candidate("same", {"main.rj": source})
    rejects = [
        [{**valid, "id": f"variant-{index}"} for index in range(4)],
        [valid, valid],
        [candidate("large", {"main.rj": "A" * 100_001})],
        [candidate("alias", {"config/rules.json": "{}", "config\\rules.json": "{}"})],
        [candidate("collision", {"config/new.json": "{}", "config/new.json/child": "x"})],
    ]
    for variants in rejects:
        response = creator.post(endpoint, json=compare_body(storage, pid, variants))
        assert response.status_code == 422, response.text
    web = storage.create_project("Web 变体", "web", "2d")["id"]
    web_url = f"/api/projects/{web}/canvas/variants"
    response = creator.post(web_url, json=compare_body(storage, web, [valid]))
    assert response.status_code == 422 and "DSL" in response.json()["detail"]


def test_compare_and_apply_reject_linked_paths_even_when_the_source_hash_is_unchanged(creator, variant_project, tmp_path):
    storage, pid, endpoint, source = variant_project
    variant = candidate("fast", {"main.rj": source.replace("float = 4", "float = 8"), "sidecar/config.json": "{}"})
    body = compare_body(storage, pid, [variant])
    response = creator.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    report = response.json()
    live = storage.game_dir(pid)
    outside = tmp_path / "other-game"
    outside.mkdir()
    link = live / "sidecar"
    directory_link(link, outside)
    try:
        assert storage.source_revision(pid) == body["expected_source_revision"]
        invalid = creator.post(endpoint, json=body)
        assert invalid.status_code == 422 and "链接" in invalid.json()["detail"]
        response = creator.post(f'{endpoint}/{report["id"]}/apply/fast',
                                json={"expected_source_revision": report["source_revision"]})
        assert response.status_code == 422 and "链接" in response.json()["detail"]
        assert not (outside / "config.json").exists()
        assert (live / "main.rj").read_bytes() == source.encode()
        assert creator.get(endpoint).json()["report"] == report
    finally:
        link.unlink() if link.is_symlink() else link.rmdir()


def test_comparison_rechecks_revision_before_play_and_after_external_edit(creator, variant_project, monkeypatch):
    storage, pid, endpoint, source = variant_project
    engine = creator.app.state.services.engines["dsl"]
    real_bots = engine.bots
    live = storage.game_dir(pid)
    changes = []
    inputs = [candidate("fast", {"main.rj": source.replace("float = 4", "float = 8")})]
    body = compare_body(storage, pid, inputs)

    async def edit_during_play(snapshot, **options):
        result = await real_bots(snapshot, **options)
        if not changes:
            (live / "config/shared.json").write_text('{"edited":true}', encoding="utf-8")
        changes.append(result)
        return result

    monkeypatch.setattr(engine, "bots", edit_during_play)
    assert creator.post(endpoint, json={**body, "expected_source_revision": "0" * 64}).status_code == 409
    assert changes == []
    response = creator.post(endpoint, json=body)
    assert response.status_code == 409, response.text
    assert len(changes) == 2 and all(result.ok for result in changes)
    assert (live / "main.rj").read_bytes() == source.encode()
    assert (live / "config/shared.json").read_text(encoding="utf-8") == '{"edited":true}'
    assert not (storage.project_dir(pid) / "canvas-variants.json").exists()


def test_unverified_or_worse_variants_cannot_be_recommended(creator, variant_project):
    storage, pid, endpoint, source = variant_project
    response = creator.post(endpoint, json=compare_body(storage, pid, [
        candidate("invalid", {"main.rj": "not a DSL game"}),
        candidate("slow", {"main.rj": source.replace("float = 4", "float = 1")}),
    ]))
    assert response.status_code == 200, response.text
    report = response.json()
    invalid, slow = report["variants"]
    assert invalid["sample"]["status"] == "unverified" and invalid["sample"]["detail"]
    assert invalid["distance_delta"] is None and invalid["endings"] is None
    assert slow["distance_delta"] > 0
    assert report["recommended_variant_id"] is None
