"""Web location queries are read-only and distinguish names from bindings."""
import asyncio
from pathlib import Path

import pytest

from ruojing import web_navigation
from ruojing.runtime.tools import ToolContext, registry


@pytest.fixture
def context(services):
    svc = services(lambda *_: pytest.fail("navigation must not call a model"))
    pid = svc.storage.create_project("场景绘制", "web", "2d")["id"]
    return ToolContext(svc, pid, role="web_engineer")


def locate(ctx, tool="goto_references", *, ok=True, **query):
    success, out = asyncio.run(registry.call(ctx, tool, query, [tool]))
    assert success is ok, out.text
    assert not ctx.state.get("file_revisions")
    return out.text


def runtime(ctx):
    if not web_navigation._runtime(ctx.services.settings):
        pytest.skip("requires Node and web/node_modules/typescript")


def test_cloud_post_draw_and_next(context):
    runtime(context)
    src = Path(__file__).resolve().parents[2] / "docs/studies/mind-depth-20261215/game"
    store, pid = context.services.storage, context.project_id
    for name in ("main.js", "stage.js"):
        store.write_game_file(pid, name, (src / name).read_text("utf-8"))
    revision = store.game_revision(pid)
    assert "7 处" in locate(context, symbol="draw")
    loop = locate(context, symbol="draw", path="main.js", line=117, column=14)
    assert "共 2 处" in loop and "main.js:118:" in loop and "main.js:129:" in loop and "stage.js" not in loop
    call = dict(path="main.js", line=124, column=24)
    definition = locate(context, "goto_definition", **call)
    assert "stage.js:85:12" in definition and "stage.js:144:" in definition and "main.js:117:" not in definition
    uses = locate(context, **call)
    assert "共 4 处" in uses and all(f"main.js:{line}:" in uses for line in (48, 112, 124, 128))
    assert "requestAnimationFrame" not in uses
    parameter = locate(context, symbol="next", path="main.js", line=19, column=19)
    assert "共 1 处" in parameter and "main.js:20:" in parameter
    assert store.game_revision(pid) == revision


def test_utf16_shadowing_and_changed_source(context):
    runtime(context)
    store, pid = context.services.storage, context.project_id
    code = 'const x = "🪁"; function run(score: number) { return score + score }\r\nconst score = 40;\r\n'
    store.write_game_file(pid, "src/代码.ts", code)
    column = len(code[:code.index("score")].encode("utf-16-le")) // 2 + 1
    query = dict(path="src\\代码.ts", line=1, column=column, symbol="score")
    refs = locate(context, **query)
    assert "共 2 处" in refs and refs.count("src/代码.ts:1:") == 2
    assert "共 3 处" in locate(context, **query, include_definitions=True, limit=1)
    assert "共 0 处" in locate(context, path="src/代码.ts", line=2, column=7)
    store.write_game_file(pid, "src/代码.ts", code.replace("score + score", "score"))
    assert "共 1 处" in locate(context, **query)
    assert "不一致" in locate(context, ok=False, **{**query, "symbol": "run"})
    assert "请核对" in locate(context, ok=False, **{**query, "column": 1000})
    assert "请核对" in locate(context, ok=False, **{**query, "line": 2000})


@pytest.mark.parametrize("query", [{}, {"symbol": "draw", "line": 1}, {"path": "../outside.js", "line": 1, "column": 1},
                                   {"path": "src/main.js", "line": 0, "column": 1}])
def test_position_must_be_complete_and_relative(context, query):
    locate(context, ok=False, **query)


def test_position_unavailable_labels_name_candidates(context, monkeypatch):
    store, pid = context.services.storage, context.project_id
    store.write_game_file(pid, "src/main.js", "function draw() {}\ndraw()")
    monkeypatch.setattr(web_navigation, "_runtime", lambda _: None)
    query = dict(path="src/main.js", line=2, column=1)
    out = locate(context, symbol="draw", **query)
    assert "候选" in out and "src/main.js:2:" in out
    assert "TypeScript" in locate(context, ok=False, **query)
    assert "候选" not in locate(context, symbol="draw")


def test_dynamic_property_does_not_claim_a_binding(context):
    runtime(context)
    store, pid = context.services.storage, context.project_id
    store.write_game_file(pid, "src/main.js", "function draw() {}\nunknown.draw()")
    out = locate(context, "goto_definition", path="src/main.js", line=2, column=9)
    assert "候选" in out and "src/main.js:1-" in out


def test_scope_excludes_vendor_and_outsize_input(context, monkeypatch):
    runtime(context)
    store, pid = context.services.storage, context.project_id
    store.write_game_file(pid, "vendor/shim.js", "function draw() {}")
    assert "未找到可读取" in locate(context, ok=False, path="vendor/shim.js", line=1, column=10)
    store.write_game_file(pid, "src/main.js", "function draw() {}\ndraw()")
    monkeypatch.setattr(web_navigation, "SOURCE_LIMIT", 15)
    assert "超出" in locate(context, path="src/main.js", line=2, column=1, symbol="draw")
