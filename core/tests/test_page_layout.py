import pytest


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as client:
        yield client


def install(client, *ids):
    storage = client.app.state.services.storage
    pid = storage.create_project("页面拼装", "web", "2d")["id"]
    catalog = {item["id"]: item for item in client.get("/api/game-components").json()}
    for component_id in ids:
        response = client.post(f"/api/projects/{pid}/components", json={"component": catalog[component_id]})
        assert response.status_code == 201, response.text
    return pid, storage


def layout(**slot):
    return {"slug": "main", "title": "首页", "screen": {"preset": "phone-portrait", "width": 375, "height": 667},
            "slots": [{"id": "s1", "name": "lobby", "component_id": "mini-game-lobby", "x": 0, "y": 0,
                       "width": 375, "height": 667, "params": {"title": "跳跳星"}, **slot}]}


def test_ui_components_ship_preview_definitions(creator):
    catalog = {item["id"]: item for item in creator.get("/api/game-components").json()}
    for component_id in ("rpg-lobby-ui", "mini-game-lobby"):
        preview = catalog[component_id]["preview"]
        assert preview["entry"] in {item["path"] for item in catalog[component_id]["files"]}
        assert preview["params"]
    broken = {**catalog["mini-game-lobby"], "preview": {**catalog["mini-game-lobby"]["preview"], "entry": "missing.js"}}
    assert creator.post("/api/game-components/validate", json=broken).status_code == 422


def test_component_preview_serves_component_on_isolated_origin(creator):
    pid, _ = install(creator, "mini-game-lobby")
    response = creator.post(f"/api/projects/{pid}/components/mini-game-lobby/preview", json={"params": {"title": "跳跳星"}})
    assert response.status_code == 200, response.text
    assert response.json()["url"].startswith("http://127.0.0.1:")
    assert response.json()["url"].endswith("/ruojing-pages/preview/index.html")
    sized = creator.post(f"/api/projects/{pid}/components/mini-game-lobby/preview", json={"params": {}, "width": 90, "height": 60})
    assert sized.status_code == 200, sized.text
    assert sized.json()["url"] != response.json()["url"]
    bad = creator.post(f"/api/projects/{pid}/components/mini-game-lobby/preview", json={"params": {"bestScore": "lots"}})
    assert bad.status_code == 422
    assert creator.post(f"/api/projects/{pid}/components/rpg-lobby-ui/preview", json={}).status_code == 404


def test_page_export_writes_layout_and_protects_hand_edits(creator):
    pid, storage = install(creator, "mini-game-lobby", "rpg-lobby-ui")
    body = layout()
    assert creator.post(f"/api/projects/{pid}/pages/preview", json={"layout": body}).status_code == 200

    exported = creator.post(f"/api/projects/{pid}/pages/export", json={"layout": body})
    assert exported.status_code == 200, exported.text
    result = exported.json()
    module = storage.read_game_file(pid, "ruojing-pages/main/page.js")
    assert 'from "../../ruojing-components/mini-game-lobby/1.2.0/mini-game-lobby.js"' in module
    assert r'"title": "\u8df3\u8df3\u661f"' in module
    assert "export function mountPage" in module
    assert '"fit": "stretch"' in module and '"layout": {' in module  # mini-game-lobby adapts to its slot
    assert result["path"] == "ruojing-pages/main/page.js"

    body["slots"][0]["params"]["title"] = "新名字"
    again = creator.post(f"/api/projects/{pid}/pages/export", json={"layout": body, "revisions": result["revisions"]})
    assert again.status_code == 200, again.text

    storage.write_game_file(pid, "ruojing-pages/main/page.js", "// hand edit\n")
    conflict = creator.post(f"/api/projects/{pid}/pages/export", json={"layout": body, "revisions": again.json()["revisions"]})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["conflicts"] == ["ruojing-pages/main/page.js"]
    assert storage.read_game_file(pid, "ruojing-pages/main/page.js") == "// hand edit\n"
    forced = creator.post(f"/api/projects/{pid}/pages/export",
                          json={"layout": body, "revisions": again.json()["revisions"], "overwrite": True})
    assert forced.status_code == 200
    assert "export function mountPage" in storage.read_game_file(pid, "ruojing-pages/main/page.js")


def test_page_rejects_unknown_components_and_foreign_assets(creator):
    pid, _ = install(creator, "mini-game-lobby")
    missing = creator.post(f"/api/projects/{pid}/pages/preview", json={"layout": layout(component_id="rpg-lobby-ui")})
    assert missing.status_code == 422
    foreign = layout(params={"backgroundImage": "ast_not_here"})
    assert creator.post(f"/api/projects/{pid}/pages/preview", json={"layout": foreign}).status_code == 422


def test_canvas_accepts_component_and_page_nodes(creator):
    pid, _ = install(creator, "mini-game-lobby")
    doc = {"version": 1, "edges": [], "removed": [], "viewport": None, "nodes": [
        {"id": "c1", "type": "component", "name": "大厅", "x": 0, "y": 0,
         "data": {"component_id": "mini-game-lobby", "params": {"title": "跳跳星"}}},
        {"id": "p1", "type": "page", "name": "首页", "x": 400, "y": 0, "data": layout()},
    ]}
    saved = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": None})
    assert saved.status_code == 200, saved.text
    nodes = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]["nodes"]
    assert [node["type"] for node in nodes] == ["component", "page"]
    assert nodes[1]["data"]["slots"][0]["component_id"] == "mini-game-lobby"


def test_slots_scale_components_from_their_design_size():
    from ruojing.page_layout import PageSlot, slot_layout
    preview = {"width": 1280, "height": 720}
    slot = PageSlot(id="s", name="rpg", component_id="rpg-lobby-ui", x=0, y=0, width=375, height=211)
    assert slot.fit is None  # follows the component's preview.fit
    layout = slot_layout(slot, preview)
    assert abs(layout["scale"] - 375 / 1280) < 1e-6
    assert abs(layout["width"] - 1280) < 0.1 and abs(layout["height"] - 720) < 1
    # Bigger than the design size: never scale up, lay out at the slot size.
    assert slot_layout(slot.model_copy(update={"width": 2000, "height": 1200}), preview) == {"width": 2000, "height": 1200, "scale": 1.0}
    assert slot_layout(slot.model_copy(update={"fit": "stretch"}), preview) == {"width": 375, "height": 211, "scale": 1.0}


def test_slot_fit_follows_component_default_unless_overridden():
    from ruojing.game_components_api import _mini_game_lobby_component, _rpg_lobby_component
    from ruojing.page_layout import PageSlot, slot_fit, slot_layout
    previews = {item.id: item.preview.model_dump() for item in (_mini_game_lobby_component(), _rpg_lobby_component())}
    assert previews["mini-game-lobby"]["fit"] == "stretch"
    assert previews["rpg-lobby-ui"]["fit"] == "scale"
    slot = PageSlot(id="s", name="lobby", component_id="mini-game-lobby", x=0, y=0, width=375, height=400)
    assert slot_fit(slot, previews["mini-game-lobby"]) == "stretch"
    assert slot_layout(slot, previews["mini-game-lobby"]) == {"width": 375, "height": 400, "scale": 1.0}
    scaled = slot.model_copy(update={"fit": "scale"})
    assert slot_layout(scaled, previews["mini-game-lobby"])["scale"] < 1
