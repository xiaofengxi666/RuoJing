"""Original composition, visual calibration and staged drawing changes."""
import asyncio
import base64
import copy
import hashlib
import json
import shutil

import pytest
from PIL import Image

from conftest import call, reply
from ruojing.art_comparison import art_direction, art_profile, compare_art
from ruojing.art_review import ART_RUBRIC, add_art_prompt, art_evidence
from ruojing.game_production import RUBRIC
from ruojing.runtime.agent import Agent
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.art_director import select_draft, thumbnails
from ruojing.runtime.budget import OptionalRequestSkipped, RunTokenBudget
from ruojing.runtime.scene_polish import canvas_only, checked_patch
from ruojing.runtime.team import Team
from ruojing.runtime.tool_guides import read_book
from ruojing.runtime.tool_receipts import make_tool_receipt
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, registry
from ruojing.runtime.visual_polish import TOOLS, _same_states, _scores, _target, improved
from ruojing.runtime.web_creation import compact_tool_guides, fold_duplicate_reads
from test_art_comparison import sample
from test_playtest_polish import PROMPT, grid_route, make_grid


def drafts():
    left = dict(motif="左侧月球探索车", shot="贴近月面平视，探索车占左边三分之一", lighting="左侧逆光，轮下接触阴影",
                materials="磨砂车壳对比粗砺月岩", depth="暗石框住远山，中景是路线", mobile="竖屏车和陨坑上下布局",
                action="探测时车轮扬起尘土", background="#182740", layers=[
                    dict(color="#395062", points=[0, 20, 80, 50, 100, 100, 0, 100]),
                    dict(color="#948392", points=[0, 60, 100, 40, 100, 100, 0, 100]),
                    dict(color="#ffeebb", points=[12, 25, 35, 25, 40, 60, 12, 60]),
                    dict(color="#152736", points=[0, 85, 60, 75, 100, 100, 0, 100])])
    right = copy.deepcopy(left)
    right.update(motif="右侧弧形月球车", shot="斜俯视，月球车占右下，地平线上移")
    right["layers"][2]["points"] = [60, 50, 80, 45, 95, 75, 60, 70]
    return [left, right]


VOTES = dict(A=dict(scores=[2, 3, 3, 2, 3], reason="留给陨坑的空间太小"),
             B=dict(scores=[4, 4, 3, 3, 4], reason="斜坡将视线带向下一目标"))


@pytest.mark.parametrize("mode", ["vision", "native", "text", "invalid", "stale"])
def test_director_before_code_and_only_the_selected_brief_reaches_the_maker(services, mode):
    proposals = drafts()

    def script(messages, tools):
        if tools:
            return reply("仅完成选稿")
        if len(service.model.requests) == 1:
            if mode == "stale":
                service.storage.write_game_file(pid, "style.css", "body{color:#ccc}")
            return reply("无效" if mode == "invalid" else json.dumps(dict(candidates=proposals)))
        return reply(json.dumps(VOTES))

    service = services(script)
    service.settings.update(dict(agent=dict(web_free_creation=False, native_image_input=mode == "native"), llm=dict(model="fixture", vision_model="fixture",
        model_limits=[dict(pattern="fixture", context_window=128000, max_output=16384, vision=mode != "text")])))
    pid = service.storage.create_project("月球车", "web", "2d")["id"]

    async def execute():
        team = Team(service)
        run = team.start(pid, "从零做一款月球考古游戏。", mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False, generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["game_production"]["art_direction"]
    requests = service.model.requests
    diag = run["tasks"][0]["diagnostics"]["art_direction"]
    assert not requests[0]["tools"] and "潮痕防线" in str(requests[0]) and "灯港" in str(requests[0])
    assert "src/main.js" not in str(requests[0])
    maker = next(req for req in requests if req["tools"])
    assert "write_file" in maker["tools"] and "左侧月球探索车" not in str(maker)
    if mode in ("invalid", "stale"):
        assert diag["status"] == "skipped" and maker is requests[1]
        assert "右侧弧形月球车" not in str(maker)
        if mode == "stale":
            assert diag["reason"] == "superseded"
        return
    assert diag["method"] == ("text" if mode == "text" else "vision") and diag["selected"] == "B" and len(diag["votes"]) == 2
    assert not requests[1]["tools"] and ("data:image/" in str(requests[1])) == (mode != "text")
    assert "右侧弧形月球车" in str(maker) and maker is requests[2]
    assert str(maker).count("data:image/") == int(mode == "native")
    with Image.open(service.storage.project_dir(pid) / diag["sheet"]["path"]) as image:
        assert image.size == (824, 256)
    assert all("art-direction" not in path for path in service.storage.list_game_files(pid))


def test_duplicate_compositions_and_invalid_selection_cannot_win():
    a, b = drafts()
    with pytest.raises(ValueError):
        thumbnails([a, dict(a, background="#000000", shot="只改颜色")])
    with pytest.raises(ValueError):
        thumbnails([a, dict(b, layers=b["layers"][:-1])])
    briefs, _ = thumbnails([a, a, b])
    for invalid in (dict(A=VOTES["A"]), dict(VOTES, B=dict(scores=[True] * 5, reason="无效分数"))):
        with pytest.raises(ValueError):
            select_draft(briefs, invalid)
    assert select_draft(briefs, dict(VOTES, B=dict(scores=[4, 4, 4, 4, 0], reason="手机看不清")))[0] == "A"


def art_scores(frame, score=2):
    return dict(art_rubric={key: dict(score=score if key == "materials" else 4, frame=frame, reason="石材边缘未完成",
                                      region=dict(x=0, y=0, width=1, height=1)) for key in ART_RUBRIC},
                art_gap=dict(aspect="materials", frame=frame, contrast="与潮痕防线相比缺少受光面", fix="为月岩增加高光和接触阴影"))


def test_reference_sheet_separate_from_evidence_and_incomplete_scores_rejected():
    content = [dict(type="text", text="")]
    meta = add_art_prompt(content, {"ice.png"})
    assert meta["titles"] == ["潮痕防线", "灯港"] and len(content) == 3
    assert hashlib.sha256(base64.b64decode(content[-1]["image_url"]["url"].split(",", 1)[1])).hexdigest() == meta["sha256"]
    assert "构图" in content[0]["text"] and "选中态" in content[1]["text"]
    for override in (dict(frame="board.webp"), dict(region=None), dict(score=5), dict(score=True), dict(score=None)):
        raw = art_scores("ice.png")
        raw["art_rubric"]["materials"].update(override)
        assert art_evidence(raw, {"ice.png"}, meta) == {}
    raw = art_scores("ice.png")
    raw["art_gap"]["frame"] = "board.webp"
    assert "art_gap" not in art_evidence(raw, {"ice.png"}, meta)
    assert not add_art_prompt([{"text": ""}], {"ice.png"}, compare=False)
    assert "art_reference" not in art_evidence(raw, {"ice.png"}, None)
    assert not add_art_prompt([{"text": ""}], set())


def test_art_improvement_can_break_a_functional_tie_but_never_hide_regression():
    old = [sample(device=device, readability=2) for device in ("desktop", "mobile")]
    new = [sample(revision="new", device=device, readability=2) for device in ("desktop", "mobile")]
    for report in old + new:
        report["visual_review"].update(art_evidence(art_scores("ice.png", 2 if report in old else 3),
                                                   {"ice.png"}, {"sha256": "reference"}))
    target = _target(old)
    assert target["aspect"] == "materials" and "高光" in target["advice"]
    assert all(item["score"] == 2 for item in old[0]["visual_review"]["production_rubric"].values())
    assert improved(_scores(old), _scores(new), target)
    assert art_direction(new[0], old[0])[0]["status"] == "preferred"
    assert compare_art(art_profile(old), art_profile(new))["gains"] == ["materials"]
    new[0]["visual_review"]["art_rubric"]["depth"]["score"] = 3
    assert not improved(_scores(old), _scores(new), target)
    assert compare_art(art_profile(old), art_profile(new))["status"] == "review"
    new[0]["visual_review"]["art_reference"]["sha256"] = "another"
    assert compare_art(art_profile(old), art_profile(new))["status"] == "unverified"
    new[0]["steps"][0]["observation"]["state"]["hidden"] = 1
    assert not _same_states(old[0], new[0])


def test_custom_tool_prose_survives_compaction_and_original_read_receipts_are_unchanged():
    guides = read_book().model_dump()["guides"]
    guides["read_file"]["instructions"] = "保留当前工程的独有规则"
    specs = registry.specs(["play_game", "read_file", "edit_file"], guides=guides)
    original = copy.deepcopy(specs)
    compact_tool_guides(specs, guides)
    assert specs[1] == original[1] and len(json.dumps(specs)) < len(json.dumps(original))
    assert specs[0]["function"]["parameters"]["required"] == original[0]["function"]["parameters"]["required"]
    text = "重复正文" * 200
    def read(path, ok=True):
        receipt = make_tool_receipt(call_id=path, tool_name="read_file", arguments={"path": path}, ok=ok, output_text=text)
        return dict(role="tool", content=text, _tool_receipt=receipt)
    history = [read("a.js"), read("b.js"), read("a.js", False), read("a.js")]
    wire, removed = fold_duplicate_reads(history)
    assert removed > 700 and wire[1:] == history[1:]
    assert history[0]["content"] == text and wire[0]["content"] != text


def test_only_drawing_statements_may_change_inside_canvas_functions():
    node = shutil.which("node")
    if not node:
        pytest.skip("requires Node")
    old = "function drawMoon(ctx){ctx.fillStyle='#ddd';ctx.fillRect(1,2,3,4)} function tick(){moves++}"
    assert asyncio.run(canvas_only(old, old.replace("ctx.fillRect", "ctx.shadowBlur=5;ctx.fillRect"), node))
    for patch in ("moves++;", "ctx.stroke(state.advance());", "ctx.fillStyle=update();", "if (score) return;"):
        assert not asyncio.run(canvas_only(old, old.replace("ctx.fillRect", patch + "ctx.fillRect"), node))
    assert not asyncio.run(canvas_only(old, old.replace("moves++", "moves+=2"), node))


def test_svg_patch_keeps_geometry_and_cannot_insert_code_or_external_references():
    source = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><path fill="#aaa" d="M0 0h10v10Z"/></svg>'
    def patch(old, new, path="hero.svg"):
        return asyncio.run(checked_patch(None, dict(path=path, edits=[dict(old=old, new=new)]), {"hero.svg": (source, source)}))
    assert "#fff" in patch("#aaa", "#fff")[1]
    for args in (("#aaa", "#fff", "src/rules.js"), ("40 40", "80 80"), ("#aaa", "url(https://example.org)"),
                 ("<path", "<script>tick()</script><path"), ("<path", '<path onload="tick()"')):
        with pytest.raises(OptionalRequestSkipped):
            patch(*args)


@pytest.mark.parametrize("medium", ["canvas", "svg", "paired", "order_bias"])
def test_real_paired_art_edit_on_a_full_production_score(services, tmp_path, medium):
    """A scripted judge supplies the scores. Real screenshots, compilation and input drive all other checks."""
    requests = []
    path = "src/scene.js" if medium == "canvas" else "assets/stone.svg"
    old, new = "#254260", "#ddc08d"
    blind = []

    def script(messages, tools):
        content = messages[0]["content"]
        if tools:
            return reply("", call("engine_validate"), call("engine_run"),
                         *(call("play_game", **grid_route(device).model_dump()) for device in ("desktop", "mobile")))
        if isinstance(content, list):
            if "匿名对照" in content[0]["text"]:
                assert len(requests) == 4 and len([c for c in content if "image_url" in c]) == 4
                blind.append("A" if blind and medium == "paired" else "B")
                return reply(json.dumps(dict(mobile=blind[-1], desktop=blind[-1])))
            assert "art_rubric" in content[0]["text"] and "潮痕防线" in content[1]["text"]
            frame = next(x["text"].split("：", 1)[0].split()[-1] for x in content
                         if x.get("text", "").startswith("当前截图 ") and "move-right" in x["text"])
            requests.append(frame)
            rubric = {key: dict(score=2, frame=frame, reason="验收项完整") for key in RUBRIC}
            return reply(json.dumps(dict(observations="局内", limitations="静态", production_rubric=rubric,
                                         **art_scores(frame, 3 if len(requests) > 2 else 2))))
        assert path in content and "高光" in content and old in content
        assert store.game_dir(pid) != game and old in (game / path).read_text("utf-8")
        return reply(json.dumps(dict(path=path, edits=[dict(old=old, new=new)])))

    service = services(script)
    project = make_grid(service)
    pid, store = project["id"], service.storage
    game = store.game_dir(pid)
    style = 'style="position:fixed;left:0;top:0;pointer-events:none"'
    if medium == "canvas":
        element = f'<canvas id="rock" width="60" height="45" {style}></canvas><script type="module" src="{path}"></script>'
        source = ("function drawScene(ctx){ctx.fillStyle='#254260';ctx.fillRect(4,4,46,36)}"
                  "drawScene(document.querySelector('#rock').getContext('2d'));")
    else:
        element = f'<img src="{path}" width="60" height="45" {style}>'
        source = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 45"><path fill="#254260" d="M4 4h46v36H4Z"/></svg>'
    store.write_game_file(pid, path, source)
    store.write_game_file(pid, "index.html", store.read_game_file(pid, "index.html").replace("</body>", element + "</body>"))
    ctx = ToolContext(service, pid, run_id="run_scene", task_id="build", role="agent", state=dict(
        agent_game_gate=True, single_agent=True, acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
        game_production=dict(mode="agent", gates=["visual"], playtest_polish=True, auto_visual_review=True,
                             delivery_polish=True, silent=True, game_mind=medium in ("paired", "order_bias"))))
    if medium == "canvas":
        ctx.token_budget = RunTokenBudget(tmp_path, 240_000)
    agent = Agent(Role("agent", "制作", "制作", "", sorted(TOOLS)), service.model, registry, ctx, system="复验局内美术", max_steps=4)
    result = asyncio.run(agent.run(PROMPT))
    assert result.status == "completed", (result.text, result.tool_errors, result.diagnostics)
    diag = result.diagnostics["visual_polish"]
    if medium == "order_bias":
        assert diag["status"] == "retained" and diag["reason"] == "blind_review_inconclusive", diag
        assert store.read_game_file(pid, path) == source and blind == ["B", "B"]
        return
    if medium == "paired":
        assert blind == ["B", "A"] and diag["blind_review"]["status"] == "preferred", diag
    assert diag["status"] == "adopted", diag
    assert len(requests) == 4 and diag["pages_used"] == 2 and diag["target"]["aspect"] == "materials"
    assert diag["path"] == path and store.read_game_file(pid, path) == source.replace(old, new)
    assert all(diag["after"][d]["materials"] == 3 for d in ("mobile", "desktop"))
    review = next(reversed(ctx.state["playtests"].values()))["visual_review"]
    benchmark = review["art_reference"]
    assert hashlib.sha256((store.project_dir(pid) / benchmark["snapshot"]["path"]).read_bytes()).hexdigest() == benchmark["sha256"]
    assert not review["references"] and all(image["file"] != "art-reference.jpg" for image in review["frames"])
