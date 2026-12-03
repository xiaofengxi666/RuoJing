import asyncio
import json

import pytest
from PIL import Image

from conftest import call, reply, tool_results
from ruojing.engines import web
from ruojing.game_production import RUBRIC
from ruojing.playtest_assets import read_json
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.skeletons import match_template, verified_template
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.template_manifest import read_bundled_file

ICE = "tpl_00000000100e"


@pytest.mark.parametrize("mute_first", [False, True])
def test_audio_gate_accepts_both_documented_mute_sequences(mute_first):
    from ruojing.game_production import _audible_route

    def step(purpose, action, music=0, sfx=0):
        return dict(action={"action": "click", "selector": action, "purpose": purpose},
                    runtime={"target": {"width": 48, "height": 48},
                             "audio_peak": {"music": music, "sfx": sfx}})

    audible = step("core", "#wait", .01, .02)
    mute = step("mute", "#mute")
    muted_core = step("muted_core", "#wait")
    unmute = step("unmute", "#mute")
    restored = step("core", "#wait", .01, .02)
    steps = [mute, muted_core, unmute, restored] if mute_first else [audible, mute, muted_core, unmute, restored]
    assert _audible_route(steps)


def test_game_production_tools_return_serialized_results(services):
    svc = services(lambda *_: reply())
    project = svc.storage.create_project("素材和质量检查", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    allowed = ["search_game_assets", "import_game_asset", "check_production_quality"]
    ctx = ToolContext(svc, pid, state={"game_production": {"gates": ["input"], "silent": False}})

    async def invoke(name, **arguments):
        ok, result = await registry.call(ctx, name, arguments, allowed)
        assert ok, result.text
        return json.loads(result.text)

    async def check():
        found, empty, checks = await asyncio.gather(
            invoke("search_game_assets", query="骑士", kind="model"),
            invoke("search_game_assets", query="骑士", kind="audio"),
            invoke("check_production_quality"),
        )
        assert [asset["id"] for asset in found["assets"]] == ["kaykit-knight"]
        assert empty == {"assets": []}
        gate, = checks["gates"]
        assert gate["id"] == "production_input" and gate["status"] != "passed"
        imported = await invoke("import_game_asset", id="kaykit-knight")
        assert imported["license"] == "CC0-1.0"
        assert (svc.storage.game_dir(pid) / imported["path"]).read_bytes().startswith(b"glTF")

    asyncio.run(check())


def quality_route(base):
    menu, right, down, straight, goal, layout, restart, ready = base.model_dump()["steps"]
    device = base.device
    click = "touch" if device == "mobile" else "click"
    right.update(purpose="core", burst=True, expect={**right["expect"], "check_id": "stop_at_bank"})
    down.update(purpose="peak", expect={**down["expect"], "value": 6})
    goal.update(purpose="climax", expect={**goal["expect"], "check_id": "reach_flag"})
    restart["expect"]["check_id"] = "reset_slides"
    back = dict(action="touch", selector="#left") if device == "mobile" else dict(action="key", key="ArrowLeft")
    mute = dict(action=click, selector="#mute", duration_ms=300)
    repeat = {**right, "capture": False, "burst": False}
    return PlayScenario(name=f"{device} 成品路线", device=device, steps=[
        menu, dict(action="wait", label="约定游戏就绪", duration_ms=1200),
        right, {**back, "label": "回到西岸"},
        {**mute, "label": "静音", "purpose": "mute"},
        {**repeat, "label": "静音时重复右滑", "purpose": "muted_core"},
        {**back, "label": "再次回到西岸"},
        {**mute, "label": "恢复音乐和音效", "purpose": "unmute"},
        {**repeat, "label": "有声时重复右滑"},
        down, straight, goal, layout, restart, ready,
    ])


@pytest.mark.parametrize("quality,variant,expected", [
    ("high", "original", "completed"), ("high", "placeholder", "incomplete"),
    ("low", "placeholder", "completed"), ("high", "remix", "completed"),
])
def test_browser_production_gate_uses_final_frames_and_measured_signals(services, quality, variant, expected):
    placeholder = variant == "placeholder"

    def scripted_model(messages, _tools):
        if isinstance(messages[-1]["content"], list):
            assert any(item["type"] == "image_url" for item in messages[-1]["content"])
            assert "不覆盖本量表" in messages[-1]["content"][0]["text"]
            scores = {key: dict(score=0 if placeholder and key == "assets" else 2,
                                 frame="frame-02.png", reason="有待替换的方块" if placeholder and key == "assets" else "局内可见且清楚")
                      for key in RUBRIC}
            region = dict(x=.1, y=.2, width=.3, height=.4)
            scores["feedback"].update(score=1, reason="局内反馈短暂", region=region)
            if placeholder:
                scores["assets"]["region"] = region
            return reply(json.dumps(dict(observations="成品量表证据适配器", issues=[], limitations="静态证据",
                                         production_rubric=scores), ensure_ascii=False))
        done = tool_results(messages)
        if len(done) < len(calls):
            return reply("", calls[len(done)])
        if quality == "high" and len(done) < len(calls) + 2:
            evidence = json.loads(done[len(done) - 2])
            return reply("", call("review_playtest", evidence_id=evidence["id"], focus="复核局内成品量表"))
        return reply("已经收集验收证据")

    svc = services(scripted_model)
    project = svc.storage.create_project("冰湖校验", "web", "2d", quality=quality)
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    record, directory, scenarios = verified_template(svc, ICE)
    remix = variant == "remix"
    calls = []
    if remix:
        svc.ensure_scaffold(pid)
        def original(name):
            return read_bundled_file(directory, name, record.files[name]).decode("utf-8")

        manifest = json.loads(original("game-assets.json"))
        manifest["slots"][0].update(path="assets/ember-courier.svg", check_id="stop_at_bank",
                                    gameplay_label="熔岩信使停在岸边")
        changes = {
            "index.html": original("index.html").replace("冰湖滑行", "熔岩信使"),
            "STYLE.md": "Volcanic courier in charcoal plate, lava-glass amber and brass on a warm limestone ground.\n",
            "style.css": original("style.css").replace("#dceaf0", "#e8cfb4").replace("#37666b", "#843a29")
                        .replace("#bce8e9", "#f7a657").replace("#aed8e1", "#e47f42"),
            "game-assets.json": json.dumps(manifest, ensure_ascii=False),
            "src/main.js": original("src/main.js").replace("assets/skater.svg", "assets/ember-courier.svg")
                           .replace("滑冰信使", "熔岩信使"),
            "assets/ember-courier.svg": (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
                '<path d="M5 41 22 30 32 30 43 36 36 42 15 44Z" fill="#442c25" stroke="#edbd68" stroke-width="2"/>'
                '<path d="m12 39 10-9 3-13 12 5 2 9-7 8z" fill="#71331c" stroke="#362716" stroke-width="2"/>'
                '<path d="m22 30 7-3 8 3-5 6H19z" fill="#e77c35"/>'
                '<path d="M25 26c-4-8 1-18 8-20 8 1 10 10 6 17L35 28Z" fill="#f3bd68" stroke="#442c25" stroke-width="2"/>'
                '<path d="M27 17h12l-3 6-8 1z" fill="#29332b"/><path d="m30 18 7-1-1 3-6 1z" fill="#f9e8b7"/>'
                '</svg>'
            ),
        }
        for name, value in changes.items():
            if name in record.files:
                calls.append(call("read_file", path=name))
            calls.append(call("write_file", path=name, content=value))
    else:
        for name, file in record.files.items():
            svc.storage.write_game_bytes(pid, name, read_bundled_file(directory, name, file))
    if placeholder:
        svc.storage.write_game_file(pid, "assets/skater.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="red"/></svg>')
    calls.extend([call("engine_validate"), call("engine_run"),
                  *[call("play_game", **quality_route(base).model_dump()) for base in scenarios[:2]]])

    async def run_game():
        team = Team(svc)
        prompt = "交付一款完整的冰面解谜游戏"
        if remix:
            prompt += "，主题是熔岩信使，使用暖色熔岩地貌与火山护具。"
        run = team.start(pid, prompt, mode="agent", quality=quality, creation_stage="deliver")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_game())
    rows = {row["id"].removeprefix("production_"): row for row in run["quality_results"]}
    assert run["status"] == expected, run["error"]
    assert sum("本轮未启用" in event.get("data", {}).get("message", "") for event in
               svc.storage.find_run(run["id"]).get("events", [])) <= 1
    if quality == "high":
        assert {key for key, row in rows.items() if row["status"] != "passed"} == ({"visual"} if placeholder else set()), rows
        assert rows["assets"]["coverage"]["skater"]
        assert all(scores["feedback"]["region"] for scores in rows["visual"]["scores"].values())
        if placeholder:
            issues = run["tasks"][-1]["qa"]["issues"]
            assert any(issue["severity"] == "major" and issue["region"] for issue in issues)
        assert all(0 <= ms <= 1000 for ms in rows["input"]["milliseconds"].values())
    if remix:
        assert run["remix_route"]["installed"] and run["remix_route"]["revision"] == record.source.revision
        assert len(run["baseline_results"]) == len(scenarios) == 6
        assert all(row["status"] == "passed" for row in run["baseline_results"].values())
        assert "<title>熔岩信使</title>" in svc.storage.read_game_file(pid, "index.html")
        runs = svc.storage.project_dir(pid)
        covered_devices = set()
        for url in rows["assets"]["coverage"]["skater"]:
            relative = url.removeprefix(f"/files/{pid}/")
            frame = runs / relative
            report = read_json(frame.with_name("report.json"))
            covered_devices.add(report["device"])
            captured = next(shot for shot in report["screenshots"] if shot["file"] == frame.name)
            check = report["steps"][captured["step_index"]]["check"]
            assert check["passed"] and check["check_id"] == "stop_at_bank"
            assert captured["label"] != manifest["slots"][0]["gameplay_label"]
            seen = captured["runtime"]["assets"]
            assert "assets/ember-courier.svg" in seen and "assets/skater.svg" not in seen
            with Image.open(frame) as shot:
                pixels = shot.convert("RGB")
                pixels.thumbnail((260, 260))
                assert sum(count for count, color in pixels.getcolors(67_600) if color == (132, 58, 41)) > 100
        assert covered_devices == {"desktop", "mobile"}


@pytest.mark.parametrize("stall,blank,expected", [(0, False, True), (300, False, False), (0, True, False)])
def test_playtest_reports_runtime_blocking_and_blank_canvas(tmp_path, stall, blank, expected):
    from ruojing.config import Settings

    browser = web.WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    background = "" if blank else """const g = canvas.getContext("2d"); g.fillStyle="#33a58a"; g.fillRect(10,10,250,140);"""
    (game / "index.html").write_text(f"""<!doctype html><meta name="viewport" content="width=device-width">
      <canvas id=canvas width=640 height=360 style="width:95%;height:60vh"></canvas>
      <button id=go>Go</button><script>let moves=0; window.__ruojingInspect=()=>({{moves}});
      {background} go.onclick=()=>{{const maximum=performance.now()+{stall};
      while(performance.now()<maximum) {{}} ++moves;}}</script>""", encoding="utf-8")
    scenario = PlayScenario(name="runtime observability", steps=[
        dict(action="wait", label="预热", duration_ms=1200),
        dict(action="click", selector="#go", label="core", purpose="core", burst=True, duration_ms=900,
             expect=dict(area="controls", path="moves", operator="changed")),
    ])
    reports = [
        asyncio.run(run_scenario(browser, game, tmp_path / f"r{repeat}", scenario, production=True))
        for repeat in range(3 if stall else 1)
    ]
    for report in reports:
        assert len(report["burst"]["sequence"]) == 4
        assert report["performance"]["gpu"] == "unverified"
        assert {"p50_frame_ms", "p95_frame_ms", "max_frame_ms"} <= report["performance"]["frames"].keys()
    if stall:
        detected = [report for report in reports if (report["performance"]["max_long_task_ms"] or 0) >= 200]
        assert len(detected) >= 2
        assert all(not report["ok"] and any("长任务" in error for error in report["errors"]) for report in detected)
    else:
        assert reports[0]["ok"] is expected, reports[0]["errors"]
    if blank:
        assert reports[0]["warnings"]


@pytest.mark.parametrize("prompt,dimension,target", [
    ("把磁铁货件放上移动传送带，做一个传送带分拣游戏", "2d", "tpl_000000001001"),
    ("用古树积木做一款 rhythm game", "2d", "tpl_000000001002"),
    ("双倾角控制的滑翔避障，选中气流后有加速", "2d", "tpl_000000001003"),
    ("单手竖屏接住落下的雨滴", "2d", "tpl_000000001004"),
    ("咖啡工厂的 pipe rotation 小谜题", "2d", "tpl_000000001005"),
    ("制作太空物流的推箱谜题", "2d", "tpl_000000001006"),
    ("十字联动，翻转灯光直到整板一致", "2d", "tpl_000000001007"),
    ("把三件不相容的货运过渡口，渡船解谜", "2d", "tpl_000000001008"),
    ("给月面基地逐日分水", "2d", "tpl_000000001009"),
    ("北极考察站的咖啡订单小游戏", "2d", "tpl_00000000100a"),
    ("线索调查导向两个案件结局", "2d", "tpl_00000000100b"),
    ("末班渡轮上做选择的分支剧情", "2d", "tpl_00000000100c"),
    ("由风向机制影响来敌路线的塔防", "2d", "tpl_00000000100d"),
    ("冰湖上滑行直到岸边才能停下", "2d", ICE),
    ("去沉船区做水下探索", "3d", "tpl_00000000100f"),
    ("用望远镜在山谷做地标测绘", "3d", "tpl_000000001010"),
    ("做一款屋顶骑行送信游戏", "2d", "tpl_00000000d311"),
    ("游客同色上车的竖屏槽位分拣", "2d", "tpl_00000000ca01"),
    ("a colour queue puzzle with parking slots", "2d", "tpl_00000000ca01"),
    ("不要槽位分拣，做一款屋顶骑行送信游戏", "2d", "tpl_00000000d311"),
    ("做一款选倍率门扩编小队、对抗尸潮的跑道射击", "3d", "tpl_00000000cb01"),
    ("a 3d crowd runner with number gates and a boss", "3d", "tpl_00000000cb01"),
    ("做一款甜品叠叠消，七格卡槽凑三张就消除", "2d", "tile-stack"),
    ("萌兽合成掉落，两只相同的碰到合成更大的一只", "2d", "merge-drop"),
    ("制作货船护航射击游戏", "2d", None),
    ("做一款舞台撤离谜题，主题配乐像歌剧", "2d", None),
    ("做一款海港的 3D 跑酷，左右岔路", "3d", None),
    ("三维场景，不做塔防，只用鼠标看模型", "3d", None),
    ("塔防和打砖块作为交替主玩法", "2d", None),
    ("从零制作一款推箱子游戏", "2d", None),
])
def test_template_matching_uses_mechanics_and_dimension(prompt, dimension, target):
    assert match_template(prompt, dimension) == target


def test_production_prompt_states_id_pattern_and_slot_kinds():
    from ruojing.game_production import production_prompt
    text = production_prompt(dict(capabilities={}, silent=False, gates=["tuning", "assets"]))
    assert "^[a-z][a-z0-9_]{0,39}$" in text and "run_speed" in text
    assert "kind 只能是 image 或 model" in text
