import asyncio
import json

from conftest import reply
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.visual import digest
from ruojing.visual_context import visual_context
from test_view_image import PNG


def test_every_image_review_gets_live_task_specs_prior_findings_and_recovery(services):
    svc = services(lambda messages, tools: reply("按钮边距仍需调整"))
    svc.settings.update({"llm": {"api_key": "never-include-provider-secret"}})
    pid = svc.storage.create_project("规格上下文", "web", "2d")["id"]
    storage = svc.storage
    storage.write_game_file(pid, "GDD.md", "# UI 规格\n按钮四周留白至少 24px。")
    storage.write_game_file(pid, "art.md", "主色为蓝色，允许星点变化。")
    storage.write_game_bytes(pid, "frame.png", PNG)
    previous = Team._task("before", "playtester", "首轮检查", "检查")
    previous["experience"] = dict(visual_ledger=[dict(id="vi_prior", severity="major", owner="web_engineer",
        detail="主按钮遮挡", status="open")])
    current = Team._task("fix", "artist", "修复布局", "保留轮廓，修复按钮边距", ["before"])
    run = dict(id="run_context", project_id=pid, prompt="保持蓝色主题，按钮必须可操作", tasks=[previous, current],
               steering=[dict(seq=1, text="接受星点变化", status="queued")])
    team = Team(svc)
    ctx = team._ctx(run, "fix", "artist")
    ok, _ = asyncio.run(registry.call(ctx, "read_file", dict(path="art.md"), ["read_file"]))
    assert ok
    ok, result = asyncio.run(registry.call(ctx, "view_image", dict(path="frame.png", question="核对留白"), ["view_image"]))
    assert ok, result.text
    text = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    for expected in ("轮廓", "保持蓝色主题", "修复按钮边距", "24px", "允许星点变化", "主按钮遮挡", "接受星点变化"):
        assert expected in text
    assert "never-include-provider-secret" not in text
    report = json.loads((storage.project_dir(pid) / result.artifacts[0].split(f"/files/{pid}/")[1]).read_text("utf-8"))
    specs = report["review_context"]["specifications"]
    assert {item["path"] for item in specs} == {"GDD.md", "art.md"}
    assert specs[0]["sha256"] == digest(storage.read_game_bytes_snapshot(pid, "GDD.md")[0])
    # A restored session gets the saved review plus current, authoritative steering.
    restored = team._ctx(run, "fix", "artist")
    restore_state(restored, saved_state(ctx))
    run["steering"].append(dict(seq=2, text="按钮改为居中", status="queued"))
    context = visual_context(restored, "复查")
    assert context["previous_reviews"][-1]["report_url"] == result.artifacts[0]
    assert context["steering"][-1]["text"] == "按钮改为居中"


def test_large_specifications_are_explicitly_partial_and_context_stays_bounded(services):
    svc = services(lambda messages, tools: reply("ok"))
    pid = svc.storage.create_project("长规格", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "GDD.md", "标题与要求。" * 3000)
    ctx = ToolContext(svc, pid, role="qa", visual_context=lambda: {"user_request": "要求" * 20000})
    context = visual_context(ctx, "检查")
    assert context["user_request"]["truncated"]
    assert context["specifications"][0]["truncated"]
    assert len(context["specifications"][0]["text"]) == 7000
    assert len(json.dumps(context, ensure_ascii=False)) < 12000
