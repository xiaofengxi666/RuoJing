import asyncio

from test_canvas import creator, item, node  # noqa: F401


def test_entity_map_links_dsl_declarations_and_canvas_in_both_directions(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("实体回溯", "dsl", "2d")["id"]
    storage.write_game_file(pid, "main.rj", "game Trace 2d\nstate score: int = 0\nspawn Player at (0, 0)\n")
    storage.write_game_file(pid, "actors.rj", "// entity Decoy {}\n\n  entity Player {\n"
                            "    tag hero\n    prop speed: int = 3\n  }\nentity Coin {}\n")
    storage.write_game_file(pid, "other.rj.ts", "// A second DSL syntax\n\nclass Exit {}\n")
    url = f"/api/projects/{pid}/canvas"
    doc = {"nodes": [
        node("player", "entity", "玩家", source_key="dsl:owner:Player:1"),
        node("tagged", "entity", "hero"),
        node("tuning", "params", "移速", {"items": [
            item("speed", 3, binding={"file": "actors.rj", "target": "Player.speed", "expected": 3}),
            item("score", 0, binding={"file": "main.rj", "target": "state.score", "expected": 0}),
        ]}),
    ]}
    saved = creator.put(url, json={"doc": doc})
    assert saved.status_code == 200, saved.text
    response = creator.get(url + "/entity-map")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["engine"] == "dsl"
    assert result["source_revision"] == storage.source_revision(pid)
    entities = {entry["entity_type"]: entry for entry in result["entities"]}
    assert set(entities) == {"Player", "Coin", "Exit"}
    assert entities["Player"] == {"entity_type": "Player", "node_ids": ["player", "tagged", "tuning"],
                                  "sources": [{"file": "actors.rj", "line": 3, "column": 3, "symbol": "Player"}]}
    assert entities["Coin"]["node_ids"] == []
    assert entities["Exit"]["sources"] == [{"file": "other.rj.ts", "line": 3, "column": 1, "symbol": "Exit"}]
    assert result["by_node"] == {"player": ["Player"], "tuning": ["Player"], "tagged": ["Player"]}


def test_entity_map_uses_web_table_keys_and_unique_current_binding_anchors(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("Web 实体回溯", "web", "2d")["id"]
    storage.write_game_file(pid, "src/game.js", "export const players = {\r\n"
                            "  runner: { speed: 3, hp: 1 },\r\n  flyer: { hp: 1 }\r\n}\r\n")
    url = f"/api/projects/{pid}/canvas"
    doc = {"nodes": [
        node("runner", "entity", "跑者", {"items": [
            item("speed", 3, "speed: 3", "src/game.js", key="speed"),
            item("hp", 1, "hp: 1", "src/game.js", key="hp"),
            item("old_speed", 2, "speed: 2", "src/game.js", key="speed"),
        ]}, source_key="code:src/game.js:players:runner"),
        node("flyer", "entity", "flyer"),
    ]}
    saved = creator.put(url, json={"doc": doc})
    assert saved.status_code == 200, saved.text
    response = creator.get(url + "/entity-map")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["engine"] == "web"
    assert result["source_revision"] == storage.source_revision(pid)
    assert result["by_node"] == {"runner": ["runner"], "flyer": ["flyer"]}
    assert {entry["entity_type"]: entry["sources"] for entry in result["entities"]} == {
        "runner": [{"file": "src/game.js", "line": 2, "column": 13, "symbol": "speed"}], "flyer": [],
    }

    from ruojing.canvas_trace import build_entity_map, resolve_entity_pick, resolve_node_entities

    mapping = asyncio.run(build_entity_map(storage, pid))
    assert resolve_entity_pick(mapping, "runner")[0].node_ids == ["runner"]
    assert resolve_node_entities(mapping, "runner") == ["runner"]
    assert resolve_entity_pick(mapping, "unknown") == []
    assert resolve_node_entities(mapping, "unknown") == []
