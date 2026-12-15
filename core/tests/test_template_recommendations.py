"""Selection is deterministic. A similar template must only be offered, never installed."""
import asyncio
import json
from pathlib import Path

import pytest

from conftest import creator_client, reply
from ruojing.engines.web import PRODUCTION_KIT
from ruojing.runtime.team import Team
from ruojing.skeletons import match_template, recommendations
from ruojing.template_catalog import STARTER_IDS
from ruojing.template_manifest import BUNDLED_STARTERS, read_bundled_manifest

NAMED_TEMPLATES = sorted(STARTER_IDS | {"tpl_00000000ad01"})


@pytest.mark.parametrize("identity", NAMED_TEMPLATES)
def test_explicit_template_names_and_negations(identity):
    game = read_bundled_manifest(BUNDLED_STARTERS / identity, example=False)
    name = game.name
    for prompt in (f"请基于内置模板《{name}》换成太空主题，保留原有操作和胜负规则。",
                   f"用「{name}」做同款", f"使用模板 {identity}", f"Remix {game.translations['en'].name}"):
        assert match_template(prompt, game.dimension) == game.id
        assert recommendations(prompt, game.dimension)[0]["matched"]
    for prompt in (f"不要用《{name}》", f"只参考《{name}》的配色", f"从零做一个和《{name}》相似的游戏"):
        assert match_template(prompt, game.dimension) is None
        assert recommendations(prompt, game.dimension) == []
    assert match_template(f"基于内置模板《{name}》", "3d" if game.dimension == "2d" else "2d") is None


@pytest.mark.parametrize("prompt,expected", [
    ("做一款塔防", "tpl_00000000100d"),
    ("做一款原创节奏游戏", None),
    ("做个节奏游戏。做成中文原创、可离线运行的网页游戏。", None),
    ("开发一款原创的滑行解谜网页游戏", None),
    ("Create an original rhythm game", None),
    ("塔防游戏，用原创的角色和配乐", "tpl_00000000100d"),
    ("用原创美术制作一个节奏游戏", "tpl_000000001002"),
    ("Make a rhythm game with original music", "tpl_000000001002"),
    ("基于内置模板《雨滴织谱》做一款原创节奏游戏", "tpl_000000001002"),
    ("以内置模板《雨滴织谱》（tpl_000000001002）为起点制作游戏。\n做一款原创节奏游戏", "tpl_000000001002"),
    ("基于内置模板《风渠守护》做一个塔防", "tpl_00000000100d"),
    ("用《风渠守护》做塔防，加入高低台", "tpl_00000000100d"),
    ("塔防游戏，不要干员部署和高低台", "tpl_00000000100d"),
    ("基于内置模板《潮痕防线》做一款塔防", "tpl_00000000ad01"),
    ("做一款干员部署塔防", "tpl_00000000ad01"),
    ("塔防游戏，在格子上部署干员", "tpl_00000000ad01"),
    ("不要用《风渠守护》，做高低台塔防", "tpl_00000000ad01"),
    ("Make a tower defense game with operator deployment", "tpl_00000000ad01"),
    ("不要用《潮痕防线》，做高低台塔防", None),
    ("从零做干员部署塔防", None),
    ("用《潮痕防线》和《风渠守护》做塔防", None),
    ("用《潮痕防线》做塔防，和推箱子交替", None),
    ("高低台塔防与节奏游戏交替", None),
    ("基于《风渠守护》改造，用推箱子和塔防交替", None),
    ("用《风渠守护》和《纸翼穿林》做二合一", None),
    ("用《雾潮突围》做同款", None),
    ("用内置模板《雾潮突围》做同款", "tpl_00000000cb01"),
    ("用内置示例《雾潮突围》做同款", "fog-tide"),
    ("不要用《冰湖滑行》，改用《风渠守护》", "tpl_00000000100d"),
    ("用《冰湖滑行》的配色做一款塔防", "tpl_00000000100d"),
    ("制作一个舞台，小动物举着灯笼", None),
    ("use Windgatekeeper", None),
    ("用《风渠守护》做原型，但还是从零制作", None),
    ("使用我保存的模板《风渠守护》", None),
    ("使用我的模板《冰湖滑行》", None),
    ("使用我自己的模板《冰湖滑行》", None),
    ("我有一个自存的模板《风渠守护》", None),
    ("请用我之前保存的模板《风渠守护》", None),
    ("使用本地模板《风渠守护》", None),
    ("请用我的《风渠守护》做同款", None),
    ("给《冰湖滑行》配一张插图", None),
    ("改造《冰湖滑行》的 UI", None),
    ("请基于内置模板《风渠守护》做一款Godot游戏", None),
    ("用内置模板《冰湖滑行》做一个 3D 游戏", None),
    ("用内置模板《冰湖滑行》做一个 2D 游戏", "tpl_00000000100e"),
    ("不要套用任何现成的游戏模板，做塔防", None),
    ("别做滑行解谜", None),
    ("不想做塔防", None),
    ("不需要模板，用推箱子玩法", None),
    ("从头写一个冰湖滑行", None),
    ("以《风渠守护》为参考，只借配色", None),
    ("请用《纸翼穿林》《风渠守护》做融合", None),
    ("请用内置的《纸翼穿林》做改版", "tpl_000000001003"),
    ("不要用内置模板《冰湖滑行》，改用《风渠守护》", "tpl_00000000100d"),
    ("创建一个叫《冰湖滑行》的游戏", None),
    ("用《风渠守护》的配色", None),
    ("tpl_00000000100e", "tpl_00000000100e"),
    ("以内置模板《风渠守护》（tpl_00000000100d）为起点制作游戏。\n取《冰湖滑行》的配色。", "tpl_00000000100d"),
    ("以内置模板《风渠守护》（tpl_00000000100e）为起点制作游戏。", None),
    ("以内置模板《风渠守护》（tpl_00000000100d）为起点制作游戏。\n我改变主意了，不要用《风渠守护》。", None),
])
def test_template_conflicts(prompt, expected):
    dimension = "3d" if "雾潮" in prompt else "2d"
    assert match_template(prompt, dimension) == expected


def test_curated_quality_and_contrast_cases():
    root = Path(__file__).parents[1] / "benchmarks"
    suite = json.loads((root / "web-template-routing-v1.json").read_text("utf-8"))
    games = json.loads((root / "web-quality-v1.json").read_text("utf-8"))["cases"]
    for item in games:
        assert match_template(item["prompt"], item["dimension"]) == suite["web_quality_v1"][item["id"]]
    for item in suite["contrast_cases"]:
        assert match_template(item["prompt"], item["dimension"]) == item["template"]


def test_named_conversion_is_a_game_only_on_a_new_project():
    from ruojing.runtime.agent_delivery import game_contract
    project = dict(engine="web", source="created", dimension="2d")
    run = dict(mode="agent", creation_stage="deliver", prompt="把《风渠守护》改成太空主题")
    assert game_contract(project, run)
    assert not game_contract(project, {**run, "admission_sequence": 2})
    assert not game_contract(project, {**run, "prompt": "把按钮改成红色"})
    assert not game_contract(project, {**run, "prompt": "把背景改成塔防主题"})
    for prompt in ("只调整冰湖滑行的字体大小", "请把《风渠守护》的图标换成蓝色"):
        assert not game_contract(project, {**run, "prompt": prompt})
        assert not recommendations(prompt, "2d")
    assert not recommendations("不要用风机守住水渠", "2d")


def test_semantic_suggestions_are_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "catalog"))
    with creator_client(monkeypatch) as client:
        for text, name in [
            ("驾驶纸飞机在四条航道间左右切换，避开树木，吃上升气流。", "纸翼穿林"),
            ("在三条水渠摆放风机，挡住三轮涌潮，守住屏障。", "风渠守护"),
            ("在路口部署干员并选择朝向，高台队员拦截空中的敌人。", "潮痕防线"),
            ("每次选一个方向，滑到撞墙才停，在限定步数内到达旗子。", "冰湖滑行"),
        ]:
            assert match_template(text, "2d") is None
            url = "/api/templates/recommend"
            rows = client.post(url, json={"prompt": text, "dimension": "2d"}).json()
            assert len(rows) == 1 and rows[0]["name"] == name and not rows[0]["matched"]
            assert client.post(url, json={"prompt": text, "dimension": "3d"}).json() == []
            assert client.post(url, json={"prompt": "从零开始，" + text, "dimension": "2d"}).json() == []
        assert client.get("/api/projects").json() == []


@pytest.mark.parametrize("identity", NAMED_TEMPLATES)
def test_real_first_turn_records_the_requested_source(services, identity):
    svc = services(lambda *_: reply("只测试工程选择"))
    game = read_bundled_manifest(BUNDLED_STARTERS / identity, example=False)
    pid = svc.storage.create_project("换主题", "web", game.dimension)["id"]
    svc.ensure_scaffold(pid)

    async def make():
        team = Team(svc)
        run = team.start(pid, f"请基于内置模板《{game.name}》换成太空主题，保留原有操作和胜负规则。",
                         mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        return run

    run = asyncio.run(make())
    source = svc.storage.get_project(pid)["template_source"]
    assert source["id"] == identity and run["remix_route"]["installed"]
    assert source["source_revision"] == run["remix_route"]["revision"] == game.source.revision
    # run_start freezes the installation. The production phase then adds shared Web helpers.
    store = svc.storage
    assert store.history.get(pid, run["base_version_id"])["revision"] == game.source.revision
    assert set(store.list_game_files(pid)) - game.files.keys() <= {"vendor/" + f for f in PRODUCTION_KIT}
    for name, entry in game.files.items():
        assert store.game_file_digest(pid, name) == (entry.hash, entry.size)
    baselines = store.baselines.list(pid)
    assert len(baselines) == 6 and all(item["source_revision"] == game.source.revision for item in baselines)


def test_first_request_never_replaces_an_existing_game(services):
    svc = services(lambda *_: reply("只测试已有工程保护"))
    pid = svc.storage.create_project("保留已有游戏", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "index.html", "<h1>用户工程</h1>")
    before = svc.storage.game_revision(pid)

    async def make():
        team = Team(svc)
        run = team.start(pid, "请基于内置模板《风渠守护》换成太空主题，保留原有操作和胜负规则。",
                         mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        return run

    assert "remix_route" not in asyncio.run(make())
    assert svc.storage.game_revision(pid) == before
