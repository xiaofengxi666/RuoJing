import json
from pathlib import Path
from urllib.request import urlopen

import pytest
import quickjs

from ruojing.mechanics import ASSETS, MechanicRequest, compile_lessons, generate
from test_canvas import creator


def recipe(**values):
    return MechanicRequest.model_validate(dict(expected_revision="1" * 64, mode="teach",
                                               intent="第一关基础操作，第二关等待，第三关两种路线") | values)


def runner():
    context = quickjs.Context()
    context.eval((ASSETS / "mechanic-rules.js").read_text("utf-8"))
    replay = context.eval("(level, route) => JSON.stringify(MechanicRules.play(JSON.parse(level), route))")
    return lambda level, route: json.loads(replay(json.dumps(level), route))


@pytest.mark.parametrize("name,count", [("six-lessons", 6), ("compound-goals", 3), ("single-button", 1)])
def test_guide_recipes_recreate_the_published_gameplay(name, count):
    source = Path(__file__).resolve().parents[2] / "docs" / "examples" / "game-mind" / f"{name}.json"
    data = json.loads(source.read_text("utf-8"))
    assert data["format"] == "ruojing.mechanics.v1"
    assert set(data["recipe"]) == set(MechanicRequest.model_fields) - {"expected_revision"}
    (idea, _), = generate(recipe(**data["recipe"]))[0]
    assert idea.gameplay_revision == data["gameplay_revision"]
    assert len(idea.lessons) == count


@pytest.mark.parametrize("family", ["ice", "trail", "lights", "pulse"])
def test_verified_lessons_play_under_the_very_same_exported_rules(family):
    body = recipe(family=family, **({"intent": "换轨\n学会节拍\n两条路线"} if family == "pulse" else {}))
    (idea, files), = generate(body)[0]
    assert (idea, files) == generate(body)[0][0]
    assert files["mechanic-rules.js"].decode() == (ASSETS / "mechanic-rules.js").read_text("utf8")
    course = json.loads(files["course.json"])
    assert len(course["levels"]) == 3
    play = runner()
    previous = []
    for i, (level, evidence) in enumerate(zip(course["levels"], idea.lessons, strict=True)):
        assert evidence.tried == sum(evidence.rejected.values()) + 1
        assert evidence.decisions >= 1
        assert set(evidence.witnesses) == set(evidence.genes)
        assert all(prefix for prefix in evidence.witnesses.values())
        assert "routes" not in level and "witnesses" not in level and level["family"] == family
        assert play(level, "")["phase"] != "won"
        assert all(play(level, route)["phase"] != "won" for route in previous)
        assert evidence.prior == len(previous)
        for win in evidence.routes:
            result = play(level, win.route)
            assert result["phase"] == "won" and result["score"] == win.score
            previous.append(win.route)
            if family != "pulse" and i == 1:
                assert evidence.mandatory_wait and win.waits and "W" in win.route
                assert play(level, win.route.replace("W", ""))["phase"] != "won"
        if evidence.miss:
            assert play(level, evidence.miss)["phase"] != "won"
    fast, rich = idea.lessons[-1].routes
    assert rich.cost > fast.cost and rich.score > fast.score


def test_portable_recipe_checks_rules_and_map_independently_of_source_revision():
    body = recipe(mode="invent", intent="一个按钮，一分钟，差一点成功")
    made, _ = generate(body)
    again, _ = generate(body.model_copy(update={"expected_revision": "b" * 64}))
    assert len({i.gameplay_revision for i, _ in made}) == 3
    for (a, _), (b, _) in zip(made, again, strict=True):
        assert a.gameplay_revision == b.gameplay_revision and a.fingerprint != b.fingerprint
    modified, _ = generate(body.model_copy(update={"intent": "一个按钮，30秒，差一点成功"}))
    assert made[0][0].gameplay_revision != modified[0][0].gameplay_revision
    changed, _ = generate(body.model_copy(update={"seed": 457}))
    assert made[0][0].gameplay_revision != changed[0][0].gameplay_revision


def test_cross_family_and_unknown_or_conflicting_goals():
    lessons = compile_lessons("第一关滑行，第二关等待，第三关步行迷宫，第四关翻灯，第五关换轨", "trail")
    assert [(f, o) for f, o, _ in lessons] == [
        ("ice", "intro"), ("ice", "wait"), ("trail", "intro"), ("lights", "intro"), ("pulse", "intro")]
    assert compile_lessons("基础\n不要求等待", "ice")[-1][1] == "intro"
    for prompt in ["只有一关", "基础\n未知目标", "滑行\n禁止等待但必须等待", "翻灯\n收集印记", "换轨\n等待",
                   "滑行\n等待 + 无此基因", "滑行\n步行 + 单次容错", "基础\n禁止等待＋潮汐门", "基础\n翻灯 +"]:
        with pytest.raises(ValueError):
            compile_lessons(prompt, "ice")


@pytest.mark.parametrize("period", (2, 3, 4))
def test_teach_wait_collect_and_reward_together_without_a_shortcut(period):
    play = runner()
    for seed in (0, 17, 123, 4294967295):
        goal = "冰面滑行\n必须等待和两条路线 + 时间回溯\n取印等待和两条路线＋一次踏板"
        (idea, files), = generate(recipe(intent=goal, seed=seed, period=period, delay=4))[0]
        levels = json.loads(files["course.json"])["levels"]
        for idx in (1, 2):
            proof = idea.lessons[idx]
            level = levels[idx]
            assert proof.mandatory_wait and proof.prior >= idx
            assert set(proof.genes) == set(proof.witnesses)
            fast, rich = proof.routes
            assert rich.score > fast.score and rich.cost > fast.cost
            for solution in proof.routes:
                last = play(level, solution.route)
                assert last["phase"] == "won" and last["wait"] > 0
                assert play(level, solution.route.replace("W", ""))["phase"] != "won"
                if idx == 2:
                    assert last["broken"] and last["rune"] >= 0 and last["turn"] - last["rune"] >= 4
            for earlier in idea.lessons[:idx]:
                for solution in earlier.routes:
                    assert play(level, solution.route)["phase"] != "won"


def test_three_turn_gates_and_detours_really_require_waiting():
    # Cross-check with a direct enumeration. Do not use the solver's search,
    # deduplication key, or sample route with its W stripped out.
    context = quickjs.Context()
    context.eval((ASSETS / "mechanic-rules.js").read_text("utf-8"))
    can_skip = context.eval("""raw => {
      const l = JSON.parse(raw), R = MechanicRules;
      let front = [R.start(l)];
      const moves = R.actions(l).filter(a => a !== 'W');
      for (let t = 0; t < l.limit && front.length; t++) {
        const later = new Map();
        for (const s of front) {
          for (const a of moves) {
            const next = R.step(l, s, a);
            if (next.phase === 'won') return true;
            if (next.phase === 'playing' && next !== s) later.set(JSON.stringify(next), next);
          }
        }
        front = [...later.values()];
      }
      return false;
    }""")
    for seed in [123, 124, 126]:
        body = recipe(intent="滑行\n等待+时间回溯\n步行收集印记并权衡奖励\n收集印记等待和两种路线",
                      period=3, seed=seed, delay=1+seed % 4)
        (idea, files), = generate(body)[0]
        levels = json.loads(files["course.json"])["levels"]
        assert not can_skip(json.dumps(levels[1]))
        assert can_skip(json.dumps(levels[2]))
        assert not can_skip(json.dumps(levels[3]))
        assert idea.lessons[3].routes[0].cost < idea.lessons[3].routes[1].cost


def test_extra_mechanics_are_local_to_the_lesson_and_verified_in_play():
    course = ("冰面滑行\n等待 + 时间回溯\n步行迷宫收集印记 + 一次踏板\n"
              "翻灯入门 + 斜向共振\n换轨节拍 + 单次容错\n两条路线 + 换轨成本")
    (result, files), = generate(recipe(intent=course))[0]
    levels = json.loads(files["course.json"])["levels"]
    play = runner()
    for proof, level, extra in zip(result.lessons, levels, [None, "rewind", "fragile", "diagonal", "shield", "fee"], strict=True):
        if extra:
            assert proof.witnesses[extra] and extra in level["genes"]
        for solution in proof.routes:
            assert play(level, solution.route)["phase"] == "won"
    assert "shield" not in result.lessons[-1].genes
    assert compile_lessons("滑行\n步行不要求等待且收集印记", "ice")[-1] == ("trail", "collect", ["rune"])


def test_combo_dependencies_and_bounded_near_misses():
    (idea, files), = generate(recipe(mode="compose", genes=["delay", "rewind"]))[0]
    assert set(idea.lessons[0].genes) == {"delay", "rewind", "rune"}
    level = json.loads(files["course.json"])["levels"][0]
    route = idea.lessons[0].routes[0].route
    s = runner()(level, route[0] + "Z" + route)
    assert s["phase"] == "won" and not s["undo"] and s["turn"] - s["rune"] >= 2
    with pytest.raises(ValueError, match="不能接入"):
        generate(recipe(mode="compose", genes=["shield"]))
    plans, warnings = generate(recipe(mode="invent", intent="只有一个按钮，一分钟，差一点成功"))
    assert len(plans) == 3 and not warnings
    for item, game in plans:
        l = json.loads(game["course.json"])["levels"][0]
        assert l["family"] == "pulse" and l["seconds"] == 60
        play = runner()
        proof = item.lessons[0]
        assert play(l, "H" * l["limit"])["phase"] == play(l, "S" * l["limit"])["phase"] == "lost"
        assert play(l, proof.miss)["phase"] == "lost"
        assert sum(a != b for a, b in zip(proof.miss, proof.routes[0].route, strict=True)) == 1


def test_motion_example_uses_the_shown_scene_and_leaves_the_source_untouched(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("随手画", "web", "2d")["id"]
    api = f"/api/projects/{pid}/mechanics/motion-example"
    origin = store.game_revision(pid)
    scope = dict(expected_revision=origin)
    preview = creator.post(api + "/preview", json=scope)
    assert preview.status_code == 200, preview.text
    original = preview.json()
    with urlopen(original["url"].replace("index.html", "orbit.js")) as f:
        code = f.read()
    assert b"__ruojingPredicates" in code and b"__ruojingInspect" in code
    for bad in ({"jump_speed": 123456}, {"speed": 32}, {"boost": 1}, {"unknown": 1}, {"speed": True}):
        assert creator.post(api + "/preview", json=scope | {"values": bad}).status_code in (400, 422)
    values = dict(jump_speed=600, speed=425, gravity=1000)
    adjusted = creator.post(api + "/preview", json=scope | {"values": values}).json()
    assert adjusted["fingerprint"] != original["fingerprint"]
    assert len(store.list_projects()) == 1 and origin == store.game_revision(pid)
    body = dict(**scope, values=values, fingerprint=adjusted["fingerprint"], request_id="keep-flight")
    assert creator.post(api + "/create", json=body | {"values": {}}).status_code == 409
    reply = creator.post(api + "/create", json=body)
    assert reply.status_code == 201, reply.text
    child = reply.json()["id"]
    assert creator.post(api + "/create", json=body).json()["id"] == child
    assert store.read_game_bytes_snapshot(child, "orbit.js")[0] == code
    with urlopen(adjusted["url"].replace("index.html", "tuning.json")) as f:
        assert store.read_game_bytes_snapshot(child, "tuning.json")[0] == f.read()
    assert store.game_revision(pid) == origin and len(store.list_projects()) == 2
    store.write_game_file(pid, "index.html", "<p>另一次修改</p>")
    assert creator.post(api + "/preview", json=scope).status_code == 409
    assert creator.post(api + "/create", json=body | {"request_id": "late-flight"}).status_code == 409


def test_create_from_verified_recipe_is_revision_bound_and_idempotent(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("星灯", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<p>原版</p>")
    api = f"/api/projects/{pid}/mechanics"
    body = recipe(expected_revision=store.game_revision(pid)).model_dump()
    catalog = creator.get(api).json()
    assert all(g["interface"] and g["scenario"] for g in catalog)
    assert creator.post(api + "/solve", json=body | {"genes": ["unknown"]}).status_code == 422
    response = creator.post(api + "/solve", json=body)
    assert response.status_code == 200, response.text
    idea = response.json()["ideas"][0]
    with urlopen(idea["url"].replace("index.html", "course.json")) as f:
        preview = f.read()
    assert len({lesson["demo_url"] for lesson in idea["lessons"]}) == 3
    for level, lesson in zip(json.loads(preview)["levels"], idea["lessons"], strict=True):
        with urlopen(lesson["demo_url"].replace("index.html", "course.json")) as f:
            assert json.loads(f.read())["levels"] == [level]
    keep = dict(recipe=body, fingerprint=idea["fingerprint"], request_id="my-lesson")
    assert creator.post(api + "/create", json=keep | {"fingerprint": "0" * 64}).status_code == 409
    child = creator.post(api + "/create", json=keep)
    assert child.status_code == 201, child.text
    cid = child.json()["id"]
    assert creator.post(api + "/create", json=keep).json()["id"] == cid
    assert store.read_game_bytes_snapshot(cid, "course.json")[0] == preview
    assert creator.get(f"/api/projects/{cid}/game-tuning").json()["parameters"]
    assert store.game_revision(pid) == body["expected_revision"]
    store.write_game_file(pid, "index.html", "<p>已更新</p>")
    assert creator.post(api + "/create", json=keep | {"request_id": "late"}).status_code == 409
    assert creator.post(api + "/solve", json=body).status_code == 409
    assert len(store.list_projects()) == 2
