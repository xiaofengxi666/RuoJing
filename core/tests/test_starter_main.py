"""Remind a fresh Web maker once when assets and pages change but the starter script does not."""
import pytest

from conftest import call, reply
from test_mind_delivery import create

HTML = ('<!doctype html><html><body><canvas id="game"></canvas><button id="send">放行</button>'
        '<script type="module" src="src/main.js"></script></body></html>')
GAME = ("document.body.innerHTML='<button id=\"go\">开始</button>';let phase='ready';"
        "document.querySelector('#go').onclick=()=>{phase='playing'};"
        "window.__ruojingInspect=()=>({phase});")


def notes(request):
    return [m["content"] for m in request["messages"]
            if m["role"] == "user" and isinstance(m.get("content"), str) and "仍是初始移动示例" in m["content"]]


@pytest.mark.parametrize("mind", [True, False])
@pytest.mark.parametrize("case", ["assets_only", "main_first", "same_batch", "edit_main", "unloaded"])
def test_one_reminder_when_only_other_files_change(services, mind, case):
    def script(messages, tools):
        n = len(service.model.requests)
        if not tools:
            return reply("结束")
        if n == 1:
            if case == "main_first":
                return reply("", call("write_file", path="src/main.js", content=GAME))
            if case == "same_batch":
                return reply("", call("write_file", path="index.html", content=HTML),
                             call("write_file", path="src/main.js", content=GAME))
            if case == "edit_main":
                return reply("", call("edit_file", path="src/main.js",
                                      edits=[dict(old="Canvas 2D 小游戏入口", new="风闸入口")]))
            page = HTML if case != "unloaded" else HTML.replace('src="src/main.js"', 'src="src/game.js"')
            return reply("", call("write_file", path="assets/plane.svg", content="<svg/>"),
                         call("write_file", path="index.html", content=page))
        if n == 2:
            return reply("", call("write_file", path="style.css", content="body{margin:0}"))
        return reply("结束")

    service = services(script)
    project = service.storage.create_project("风闸", "web", "2d")
    task = create(service, project, mind=mind, prompt="从零做一个邮机放行游戏。")["tasks"][0]
    requests = service.model.requests
    reminded = case == "assets_only"
    assert bool(notes(requests[1])) == reminded
    assert len(notes(requests[2])) == int(reminded)  # Exactly once, and it stays in the history.
    assert ("starter_main" in task["diagnostics"]) == reminded
    if reminded:
        assert task["diagnostics"]["starter_main"]["written"] == ["assets/plane.svg", "index.html"]


def test_no_reminder_after_the_build_phase_or_on_an_existing_project(services):
    from types import SimpleNamespace
    from ruojing.runtime.starter_main import check

    emitted = []
    ctx = SimpleNamespace(budget_phase="verify", verification_revision=None, state={}, emit=lambda *a: emitted.append(a))
    agent = SimpleNamespace(ctx=ctx, execution=dict(starter_main="x", step=6), _history=[],
                            result=SimpleNamespace(diagnostics={}), _has_steering=lambda **_: False)
    assert not check(agent, [call("write_file", path="index.html", content=HTML)])
    assert "starter_main" not in agent.execution and not agent._history and not emitted
    # Without a ready creation preload nothing is recorded, so an existing game is never flagged.
    agent.execution = dict(step=2)
    ctx.budget_phase = "build"
    assert not check(agent, [call("write_file", path="index.html", content=HTML)])
