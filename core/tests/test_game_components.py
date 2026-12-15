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


def test_harbor_components_install_preview_and_export_together(creator):
    from ruojing.page_layout import resolve_params

    catalog = creator.get("/api/game-components").json()
    packages = [item for item in catalog if "灯港" in item["tags"]]
    expected = {"battle-hud", "voyage-map", "quest-board", "relic-draft", "scene-dialogue",
                "travel-pack", "pause-settings", "effect-player", "relic-gallery", "save-slots",
                "daily-signin", "hero-profile"}
    assert {item["id"] for item in packages} == expected
    assert len({item["id"] for item in catalog}) == len(catalog)
    assert len({item["category"] for item in packages}) == 6
    pid = create_project(creator)["id"]
    base = f"/api/projects/{pid}"
    slots = []
    for index, component in enumerate(packages):
        preview = component["preview"]
        assert preview["fit"] == "stretch"
        assert component["version"] == ("1.1.1" if component["id"] == "battle-hud" else "1.1.0")
        assert preview["stylesheets"] == [f["path"] for f in component["files"] if f["path"].endswith(".css")]
        assert all("data:image/" in f["content"] for f in component["files"] if "-art-" in f["path"])
        assert component["engines"] == ["web"] and not component["dependencies"]
        assert creator.post("/api/game-components/validate", json=component).json() == component
        options, assets = resolve_params(component, {})
        assert options and not assets
        result = creator.post(f"{base}/components", json={"component": component})
        assert result.status_code == 201, result.text
        key = component["id"]
        assert creator.get(f"{base}/components/{key}/manifest").json() == component
        response = creator.post(f"{base}/components/{key}/preview", json={"width": 320, "height": 568})
        assert response.status_code == 200, response.text
        assert response.json()["url"].endswith("/ruojing-pages/preview/index.html")
        slots.append({"id": key, "name": key, "component_id": key, "x": index % 4 * 440, "y": index // 4 * 480,
                      "width": 440, "height": 480, "params": {}})

    layout = {"slug": "harbor", "screen": {"width": 1760, "height": 1440}, "slots": slots}
    response = creator.post(f"{base}/pages/export", json={"layout": layout})
    assert response.status_code == 200, response.text
    storage = creator.app.state.services.storage
    script = storage.read_game_file(pid, response.json()["path"])
    for component in packages:
        assert component["preview"]["mount"] in script
        for file in component["files"]:
            path = f"ruojing-components/{component['id']}/{component['version']}/{file['path']}"
            assert path in script
            assert storage.read_game_file(pid, path) == file["content"]


def test_tideline_template_and_independent_component_exports(creator):
    from ruojing.template_catalog import catalog
    from ruojing.skeletons import TIDELINE

    (template, files, scenarios), = catalog([TIDELINE])
    assert template.name == "潮痕防线" and len(scenarios) == 6
    endpoint = f"/api/templates/{template.id}"
    assert creator.get(endpoint + "/preview").status_code == 200
    copied = creator.post(endpoint + "/remix", json={"name": "晴湾试验场"})
    assert copied.status_code == 201 and not copied.json()["prompt"]
    source = copied.json()["project"]["id"]
    store = creator.app.state.services.storage
    assert set(store.list_game_files(source)) == set(files)
    assert len(store.baselines.list(source)) == len(scenarios)
    assert not store.list_runs(source)

    # No template files or shared vendor directory in this separate project.
    pid = create_project(creator)["id"]
    base = f"/api/projects/{pid}"
    components = [p for p in creator.get("/api/game-components").json() if "潮痕防线" in p["tags"]]
    assert {p["id"] for p in components} == {"tideline-battle", "tideline-crew", "tideline-intel"}
    slots = []
    for i, package in enumerate(components):
        key, preview = package["id"], package["preview"]
        assert not package["dependencies"] and preview["fit"] == "stretch"
        assert package["engines"] == ["web"]
        assert creator.post("/api/game-components/validate", json=package).json() == package
        installed = creator.post(base + "/components", json={"component": package})
        assert installed.status_code == 201, installed.text
        assert creator.get(f"{base}/components/{key}/manifest").json() == package
        script = next(f["content"] for f in package["files"] if f["path"] == preview["entry"])
        assert "import " not in script and "fetch(" not in script
        if key == "tideline-battle":
            params = {p["key"]: p for p in preview["params"]}
            for p in json.loads(files["tuning.json"])["parameters"]:
                param = params[p["id"]]
                assert (param["default"], param["min"], param["max"]) == (p["value"], p["min"], p["max"])
        result = creator.post(f"{base}/components/{key}/preview", json={"width": 320, "height": 568})
        assert result.status_code == 200, result.text
        slots.append(dict(id=key, name=key, component_id=key, x=i * 320, y=0, width=320, height=568))
    layout = dict(slug="tideline", screen=dict(width=960, height=568), slots=slots)
    result = creator.post(base + "/pages/export", json={"layout": layout})
    assert result.status_code == 200, result.text
    page = store.read_game_file(pid, result.json()["path"])
    for component in components:
        assert component["preview"]["mount"] in page
        for file in component["files"]:
            path = f"ruojing-components/{component['id']}/{component['version']}/{file['path']}"
            assert path in page
            assert store.read_game_file(pid, path) == file["content"]
    assert store.read_game_file(source, "src/rules.js") == files["src/rules.js"].decode()
