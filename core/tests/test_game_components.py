import copy
import json

import pytest


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as client:
        yield client


def create_project(client, engine="web"):
    return client.app.state.services.storage.create_project("组件测试", engine, "2d")


def test_builtin_component_installs_source_manifest_and_agent_context(creator):
    catalog = creator.get("/api/game-components")
    assert catalog.status_code == 200
    component = next(item for item in catalog.json() if item["id"] == "rpg-lobby-ui")
    project = create_project(creator)
    pid = project["id"]

    response = creator.post(f"/api/projects/{pid}/components", json={"component": component})
    assert response.status_code == 201, response.text
    installed = response.json()["component"]
    storage = creator.app.state.services.storage
    assert installed["manifest_path"] == "ruojing-components/rpg-lobby-ui/1.1.0/component.json"
    assert storage.read_game_file(pid, installed["files"][0]["path"]).startswith("const NAV_ITEMS")
    assert creator.get(f"/api/projects/{pid}/components/{component['id']}/manifest").json() == component

    project = storage.get_project(pid)
    assert project["game_components"][0]["id"] == component["id"]
    from ruojing.runtime.prompts import game_components_prompt
    prompt = game_components_prompt(project)
    assert component["agent_instructions"] in prompt
    assert installed["manifest_path"] in prompt


def test_component_paths_and_engine_compatibility_are_validated_before_install(creator):
    component = creator.get("/api/game-components").json()[0]
    project = create_project(creator, "godot")
    incompatible = creator.post(f"/api/projects/{project['id']}/components", json={"component": component})
    assert incompatible.status_code == 422
    assert creator.app.state.services.storage.get_project(project["id"]).get("game_components", []) == []

    component["engines"] = ["godot"]
    component["files"][0]["path"] = "../outside.js"
    rejected = creator.post(f"/api/projects/{project['id']}/components", json={"component": component})
    assert rejected.status_code == 422
    assert not (creator.app.state.services.storage.game_dir(project["id"]).parent / "outside.js").exists()
    component["files"][0]["path"] = "CON.js"
    assert creator.post("/api/game-components/validate", json=component).status_code == 422


def test_same_version_reassociation_keeps_agent_edited_source(creator):
    storage = creator.app.state.services.storage
    project = create_project(creator)
    pid = project["id"]
    component = creator.get("/api/game-components").json()[1]

    installed = creator.post(f"/api/projects/{pid}/components", json={"component": component}).json()["component"]
    source_path = installed["files"][0]["path"]
    _, revision = storage.read_game_file_snapshot(pid, source_path)
    storage.write_game_file(pid, source_path, "// integrated by the Agent\n", expected_revision=revision)

    manifest_revision, _ = storage.game_file_digest(pid, installed["manifest_path"])
    storage.delete_game_file(pid, installed["manifest_path"], expected_revision=manifest_revision)

    updated = creator.post(f"/api/projects/{pid}/components", json={"component": component, "effect_asset_ids": []})
    assert updated.status_code == 201, updated.text
    assert storage.read_game_file(pid, source_path) == "// integrated by the Agent\n"
    assert creator.get(f"/api/projects/{pid}/components/{component['id']}/manifest").status_code == 200

    changed = copy.deepcopy(component)
    changed["description"] = "changed without a version bump"
    conflict = creator.post(f"/api/projects/{pid}/components", json={"component": changed})
    assert conflict.status_code == 409


def test_effect_links_must_belong_to_the_project_and_removal_keeps_source(creator):
    storage = creator.app.state.services.storage
    project = create_project(creator)
    pid = project["id"]
    component = creator.get("/api/game-components").json()[0]

    invalid = creator.post(f"/api/projects/{pid}/components", json={
        "component": component, "effect_asset_ids": ["asset_from_another_project"],
    })
    assert invalid.status_code == 422

    image_path = storage.new_asset_path(pid, "image", ".png", "test-effect")
    image_path.write_bytes(b"fixture")
    effect = storage.add_asset(pid, "image", image_path, name="测试特效", source="effect_custom",
                               meta={"pixel_effect": {"effect_id": "fx_test"}})
    accepted = creator.post(f"/api/projects/{pid}/components", json={
        "component": component, "effect_asset_ids": [effect["id"]],
    })
    assert accepted.status_code == 201
    assert accepted.json()["component"]["effect_asset_ids"] == [effect["id"]]

    installed = accepted.json()["component"]
    removed = creator.delete(f"/api/projects/{pid}/components/{component['id']}")
    assert removed.status_code == 200 and removed.json()["items"] == []
    assert storage.read_game_file(pid, installed["manifest_path"]).startswith("{")
    assert storage.get_project(pid).get("game_components", []) == []


def test_component_dependencies_must_be_installed_first(creator):
    project = create_project(creator)
    pid = project["id"]
    catalog = {item["id"]: item for item in creator.get("/api/game-components").json()}
    recruitment = catalog["gacha-recruitment"]
    rejected = creator.post(f"/api/projects/{pid}/components", json={"component": recruitment})
    assert rejected.status_code == 409 and "character-collection" in rejected.text

    prerequisite = catalog["character-collection"]
    assert creator.post(f"/api/projects/{pid}/components", json={"component": prerequisite}).status_code == 201
    assert creator.post(f"/api/projects/{pid}/components", json={"component": recruitment}).status_code == 201
    blocked = creator.delete(f"/api/projects/{pid}/components/character-collection")
    assert blocked.status_code == 409
    assert creator.delete(f"/api/projects/{pid}/components/gacha-recruitment").status_code == 200
    assert creator.delete(f"/api/projects/{pid}/components/character-collection").status_code == 200


def test_mini_game_lobby_installs_into_web_project(creator):
    catalog = {item["id"]: item for item in creator.get("/api/game-components").json()}
    component = catalog["mini-game-lobby"]
    assert component["category"] == "ui" and component["dependencies"] == []
    project = create_project(creator)
    pid = project["id"]
    install_url = f"/api/projects/{pid}/components"

    legacy_source = "// Existing project lobby integration"
    legacy = {**component, "version": "1.0.0", "preview": None, "files": [{"path": "mini-game-lobby.js", "content": legacy_source}]}
    legacy_install = creator.post(install_url, json={"component": legacy})
    assert legacy_install.status_code == 201, legacy_install.text
    legacy_path = legacy_install.json()["component"]["files"][0]["path"]

    response = creator.post(install_url, json={"component": component})
    assert response.status_code == 201, response.text
    installed = response.json()["component"]
    assert installed["manifest_path"] == "ruojing-components/mini-game-lobby/1.2.0/component.json"
    assert response.json()["items"] == [installed]
    assert creator.get(f"{install_url}/mini-game-lobby/manifest").json() == component
    storage = creator.app.state.services.storage
    assert storage.read_game_file(pid, legacy_path) == legacy_source
    for file in component["files"]:
        assert storage.read_game_file(pid, f"ruojing-components/mini-game-lobby/1.2.0/{file['path']}") == file["content"]
