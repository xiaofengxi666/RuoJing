"""Real template copies, rule binding, parameter combinations and replay contracts."""
import asyncio
import itertools
import json
from urllib.request import urlopen
from urllib.parse import urljoin

import pytest

from conftest import creator_client
from ruojing.game_tuning import parse_tuning
from ruojing.playtesting import CORE_AREAS, ReplayScenario
from ruojing.template_manifest import TemplateStrategies
from ruojing.template_tuning import GLIDER, ICE, WIND, load_guide, solution

BLOCKED = [
    (GLIDER, {"route_length": 4, "lift_goal": 6}, {"lift_goal": 4}),
    (WIND, {"surge": 1}, {"shield_limit": 6}),
    (ICE, {"slide_limit": 3}, {"slide_limit": 4}),
]


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "rj"))
    with creator_client(monkeypatch) as client:
        yield client


def remix(client, identity, **changes):
    response = client.post(f"/api/templates/{identity}/remix", json=dict(name="试玩副本", **changes))
    assert response.status_code == 201, response.text
    assert not response.json()["prompt"]
    return response.json()["project"]["id"]


@pytest.mark.parametrize("identity,total,lost", [(GLIDER, 150, 15), (WIND, 252, 52), (ICE, 7776, 1062)])
def test_all_settings_use_the_compiled_positions(identity, total, lost):
    guide = load_guide(identity)
    axes = {p["id"]: [p["min"] + i * p["step"] for i in range(round((p["max"] - p["min"]) / p["step"]) + 1)]
            for p in guide["parameters"]}
    assert len(guide["choices"]) == total
    assert guide["choices"].count(0) == lost
    for index, row in enumerate(itertools.product(*axes.values())):
        values = dict(reversed(list(zip(axes, row))))
        result = solution(guide, values)
        assert result == guide["rows"][guide["choices"][index]]
        if result:
            assert set(result["actions"]) <= guide["keys"].keys()


@pytest.mark.parametrize("identity,bad,fix", BLOCKED)
def test_preview_and_copy_reject_unreachable_without_writes(creator, identity, bad, fix):
    root = f"/api/templates/{identity}"
    services = creator.app.state.services
    store = services.storage
    record = services.templates.get(identity)
    original = services.templates.files(record)
    preview = creator.get(root + "/preview").json()
    tuning = preview["tuning"]
    assert tuning["source_revision"] == record.source.revision
    assert [p["name"] for p in tuning["guide"]["presets"]] == ["轻松", "标准", "挑战"]
    weak = tuning["guide"]["weak_wins"]
    assert sum(row in weak for row in tuning["guide"]["choices"]) == (9 if identity == WIND else 0)
    assert store.list_projects() == []
    failure = creator.post(root + "/remix", json={"name": "未保存", "tuning": bad})
    assert failure.status_code == 422 and "无解" in failure.text
    assert store.list_projects() == []
    pid = remix(creator, identity, tuning={**bad, **fix}, source_revision=tuning["source_revision"])
    assert store.get_project(pid)["template_source"]["source_revision"] == record.source.revision
    assert services.templates.files(record) == original
    assert store.read_game_bytes_snapshot(pid, "src/main.js")[0] == original["src/main.js"]
    assert store.game_revision(pid) != record.source.revision
    assert store.get_project(pid)["description"] != record.description
    assert record.description not in store.read_game_file(pid, "DESIGN.md")
    if identity == ICE:
        assert "14 点额度" not in store.read_game_file(pid, "PLAN.md")
    assert len(store.baselines.list(pid)) == 6
    fresh = remix(creator, identity, tuning=tuning["guide"]["presets"][1]["values"])
    assert store.game_revision(fresh) == record.source.revision


@pytest.mark.parametrize("identity,bad,fix", BLOCKED)
def test_project_save_undo_and_rule_changes(creator, identity, bad, fix):
    store = creator.app.state.services.storage
    pid = remix(creator, identity)
    base = f"/api/projects/{pid}/game-tuning"
    initial = creator.get(base).json()
    assert initial["guide"] and not initial["can_undo"]
    original = store.read_game_bytes_snapshot(pid, "tuning.json")[0]
    baselines = store.baselines.list(pid)
    def save(values, state):
        return creator.put(base, json=dict(expected_revision=state["current_revision"], values=values))
    error = save(bad, initial)
    assert error.status_code == 409 and "无解" in error.text
    assert store.game_revision(pid) == initial["current_revision"]
    saved = save({**bad, **fix}, initial).json()
    assert saved["can_undo"] and saved["guide"] == initial["guide"]
    assert save(fix, initial).status_code == 409
    undone = creator.post(base + "/undo", json=dict(expected_revision=saved["current_revision"])).json()
    assert not undone["can_undo"] and undone["guide"] == initial["guide"]
    assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == original
    assert store.baselines.list(pid) == baselines
    for path in load_guide(identity)["hashes"]:
        data = store.read_game_bytes_snapshot(pid, path)[0]
        store.write_game_bytes(pid, path, data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        assert creator.get(base).json()["guide"]
        store.write_game_bytes(pid, path, data + b"\n// new rules\n")
        assert creator.get(base).json()["guide"] is None
        store.write_game_bytes(pid, path, data)
    settings = json.loads(original)
    settings["parameters"].reverse()
    store.write_game_file(pid, "tuning.json", json.dumps(settings))
    reordered = creator.get(base).json()
    assert reordered["guide"] and save(bad, reordered).status_code == 409
    settings["parameters"][0]["max"] += 1
    store.write_game_file(pid, "tuning.json", json.dumps(settings))
    edited = creator.get(base).json()
    assert edited["guide"] is None and save(bad, edited).status_code == 200


def test_reject_unsupported_copies_bad_ranges_and_stale_preview(creator):
    for identity, body in [
        (ICE, {"tuning": {"wall_cost": .3}}), (ICE, {"tuning": {"wall_cost": True}}),
        (ICE, {"tuning": {"slide_limit": "4"}}), (ICE, {"tuning": {"unknown": 1}}),
        (ICE, {"tuning": {"slide_limit": 25}}), (WIND, {"theme": "aurora"}),
        (ICE, {"theme": "unknown"}), (ICE, {"target_engine": "godot", "tuning": {"slide_limit": 4}}),
        ("tpl_000000001005", {"tuning": {"slide_limit": 4}}),
    ]:
        response = creator.post(f"/api/templates/{identity}/remix", json={"name": "不应创建", **body})
        assert response.status_code == 422, response.text
    response = creator.post(f"/api/templates/{ICE}/remix", json={"name": "旧版", "source_revision": "f" * 64})
    assert response.status_code == 409
    assert not creator.app.state.services.storage.list_projects()


def test_theme_is_an_independent_copy_of_the_preview(creator):
    root = f"/api/templates/{ICE}"
    services = creator.app.state.services
    record = services.templates.get(ICE)
    original = services.templates.files(record)
    assert creator.get(root).json()["themes"][0]["id"] == "aurora"
    assert creator.get(root + "/preview?theme=missing").status_code == 422
    preview = creator.get(root + "/preview?theme=aurora").json()
    assert preview["tuning"]
    pid = remix(creator, ICE, theme="aurora", tuning={"slide_limit": 8, "glide_range": 1})
    assert creator.get(f"/api/projects/{pid}/game-tuning").json()["guide"]
    for path in ("assets/skater.svg", "style.css", "STYLE.md"):
        saved = services.storage.read_game_bytes_snapshot(pid, path)[0]
        assert saved != original[path]
        with urlopen(urljoin(preview["url"], path), timeout=5) as resource:
            assert resource.read() == saved
    assert services.templates.files(record) == original


def test_optional_draft_describes_applied_settings_without_starting_a_run(creator):
    response = creator.post(f"/api/templates/{ICE}/remix", json={
        "name": "小步滑行", "theme": "aurora", "changes": "在第二关加入黄昏。",
        "tuning": {"slide_limit": 8, "glide_range": 1}
    })
    assert response.status_code == 201
    prompt = response.json()["prompt"]
    assert all(text in prompt for text in ("在第二关加入黄昏。", "滑行额度 8步", "单次滑距上限 1格", "极光雪原", "真实方向输入复核"))
    pid = response.json()["project"]["id"]
    assert creator.get(f"/api/projects/{pid}/runs").json() == []
    store = creator.app.state.services.storage
    for name in ("DESIGN.md", "game-design.json"):
        assert "单次滑距上限" in store.read_game_file(pid, name)
    assert "长滑至旗标" not in store.read_game_file(pid, "PLAN.md")


def test_production_tool_rejects_unreachable_settings_before_writing_any_file(creator):
    from ruojing.runtime.tools import ToolContext, registry

    pid = remix(creator, ICE)
    services = creator.app.state.services
    store = services.storage
    revision = store.game_revision(pid)
    ctx = ToolContext(services, pid)
    data = json.loads(store.read_game_file(pid, "tuning.json"))
    next(p for p in data["parameters"] if p["id"] == "slide_limit")["value"] = 3
    args = dict(tuning=data, style_en="A winter lake under a dark blue sky.")
    ok, result = asyncio.run(registry.call(ctx, "save_production_contract", args, ["save_production_contract"]))
    assert not ok and "无解" in result.text
    assert store.game_revision(pid) == revision


@pytest.mark.parametrize("identity", [GLIDER, WIND, ICE])
def test_presets_and_edge_cases_have_consistent_replay_contracts(creator, identity):
    store = creator.app.state.services.storage
    guide = load_guide(identity)
    extra = {ICE: {"slide_limit": 24, "glide_range": 1}, WIND: {"fan_limit": 1, "shield_limit": 8, "surge": -1},
             GLIDER: {"wing_strength": 5, "route_length": 4, "gust_yield": 2}}
    for values in [*(p["values"] for p in guide["presets"]), extra[identity]]:
        pid = remix(creator, identity, tuning=values)
        document = parse_tuning(store.read_game_bytes_snapshot(pid, "tuning.json")[0])
        settings = {p.id: p.value for p in document.parameters}
        assert values.items() <= settings.items()
        row = solution(guide, settings)
        items = store.baselines.list(pid)
        assert len(items) == 6
        assert all(item["source_revision"] == store.game_revision(pid) for item in items)
        scenarios = [ReplayScenario.model_validate(item["scenario"]) for item in items]
        assets = json.loads(store.read_game_file(pid, "game-assets.json"))
        design = json.loads(store.read_game_file(pid, "game-design.json"))
        strategies = TemplateStrategies.model_validate_json(store.read_game_bytes_snapshot(pid, "playtests/strategies.json")[0])
        for scenario in scenarios[:2]:
            steps = scenario.steps
            assert {s.expect.area for s in steps if s.expect} >= CORE_AREAS
            assert steps[1].capture and steps[1].label == assets["slots"][0]["gameplay_label"]
            assert steps[-4].capture and steps[-4].label == design["climax_label"]
            assert steps[-4].expect.value == "won" and steps[-1].expect.value == "playing"
            if scenario.device == "desktop":
                assert [s.key for s in steps[1:-3]] == [guide["keys"][action] for action in row["actions"]]
            else:
                assert [s.selector for s in steps[1:-3]] == ["#" + action for action in row["actions"]]
        assert next(s.expect.value for s in strategies.weak if s.expect and s.expect.area == "ending") == row["ending"]
        assert {s.device for s in scenarios} == {"desktop", "mobile"}


def test_canvas_parameter_guard(creator):
    pid = remix(creator, ICE)
    store = creator.app.state.services.storage
    before = store.game_revision(pid)
    response = creator.post(f"/api/projects/{pid}/canvas/apply", json={
        "label": "额度调为 3",
        "changes": [{"id": "params.slide", "file": "tuning.json", "anchor": '"value": 14', "kind": "number", "value": 3}],
    })
    assert response.status_code == 200 and "无解" in response.text
    assert not response.json()["files"] and store.game_revision(pid) == before


def test_project_and_template_require_the_same_numeric_types(creator):
    pid = remix(creator, ICE)
    store = creator.app.state.services.storage
    revision = store.game_revision(pid)
    for value in (True, "1", "nan"):
        values = {"wall_cost": value}
        response = creator.put(f"/api/projects/{pid}/game-tuning", json=dict(expected_revision=revision, values=values))
        assert response.status_code == 422
        response = creator.post(f"/api/templates/{ICE}/remix", json=dict(name="未保存", tuning=values))
        assert response.status_code == 422
    assert len(store.list_projects()) == 1 and store.game_revision(pid) == revision


def test_parallel_and_evolution_candidates_exclude_proven_losses(creator):
    from ruojing.evolution_search import neighbors
    from ruojing.template_tuning import project_guide

    pid = remix(creator, ICE, tuning={"slide_limit": 4})
    store = creator.app.state.services.storage
    document = parse_tuning(store.read_game_bytes_snapshot(pid, "tuning.json")[0])
    guide = project_guide(store, pid, document)
    assert neighbors(document.parameters[0], document, guide) == [5, 6]
    endpoint = f"/api/projects/{pid}/co-play/variants"
    body = dict(expected_revision=store.game_revision(pid), parameter_id="slide_limit")
    response = creator.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    assert [v["value"] for v in response.json()["versions"]] == [4, 5, 6]
    assert store.game_revision(pid) == body["expected_revision"]

    pid = remix(creator, GLIDER, tuning={"lift_goal": 6})
    endpoint = f"/api/projects/{pid}/co-play/variants"
    response = creator.post(endpoint, json=dict(expected_revision=store.game_revision(pid), parameter_id="route_length"))
    assert response.status_code == 409 and "无解" in response.text
