import asyncio
import zipfile

import pytest

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.engines.web_markers import residual_warnings, unfinished_parts


@pytest.mark.parametrize("path,source,line", [
    ("src/main.js", "export const ready = true;\n  /* PART-2 */\n", 2),
    ("src/main.mjs", "/* PART-2 */", 1),
    ("src/bom.js", "\ufeff/* PART-2 */\n", 1),
    ("src/main.cjs", "\ufeff// module\r\n\t/* PART-2 */\r\n", 2),
    ("style.css", "body {color:red;}\n/* PART-2 */\n", 2),
    ("index.html", "<!doctype html>\n<!-- PART-2 -->", 2),
    ("scene.htm", "<html>\n<!--\nPART-2\n-->\n</html>", 3),
    ("index.html", "<html>\n<script type='module'>\n/* PART-2 */\n</script></html>", 3),
    ("index.html", "<style>\n/* PART-2 */\n</style>", 2),
])
def test_reserved_part_comments_report_source_file_and_line(tmp_path, path, source, line):
    target = tmp_path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8", newline="")
    problems = unfinished_parts(tmp_path)
    assert len(problems) == 1
    assert f"{path}:{line} 未完成续写标记 PART-2" in problems[0]


@pytest.mark.parametrize("path,source", [
    ("main.js", 'const example = "/* PART-1 */"; console.log(example); // TODO improve\ndebugger; window.__dbg = {};'),
    ("main.js", "const example = `\n/* PART-1 */\n<!-- PART-2 -->\n`;"),
    ("main.js", "const example = `outer ${enabled ? `\n/* PART-1 */\n` : ''}`;"),
    ("main.js", "const example = `outer ${/}/.test(name) ? `\n/* PART-1 */\n` : ''}`;"),
    ("main.js", "// example: /* PART-1 */\n/* Example: use PART-2 for continuation. */"),
    ("main.js", r"const pattern = /[/* PART-1 */]/;"),
    ("style.css", 'body::after {content: "/* PART-1 */";}'),
    ("index.html", '<div data-example="<!-- PART-1 -->">PART-2</div><pre>&lt;!-- PART-3 --&gt;</pre>'),
    ("index.html", '<script>const example = "<!-- PART-1 -->";</script>'),
    ("index.html", '<script type="application/json">{"example":"/* PART-1 */"}</script>'),
    ("index.html", '<textarea><!-- PART-1 --></textarea><title><!-- PART-2 --></title>'),
    ("index.html", '<!-- Example continuation marker: PART-1 -->'),
    ("README.md", '/* PART-1 */\n<!-- PART-2 -->'),
    ("data.json", '{"example": "/* PART-1 */"}'),
])
def test_examples_and_ordinary_diagnostics_are_not_unfinished_code(tmp_path, path, source):
    (tmp_path / path).write_text(source, encoding="utf-8")
    assert unfinished_parts(tmp_path) == []


def test_marker_scan_excludes_dependencies_builds_and_bounds_diagnostics(tmp_path):
    for name in ("vendor", "node_modules", "build", ".git"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "source.js").write_text("/* PART-1 */", encoding="utf-8")
    assert unfinished_parts(tmp_path) == []
    (tmp_path / "main.js").write_text("\n".join(f"/* PART-{i} */" for i in range(60)), encoding="utf-8")
    problems = unfinished_parts(tmp_path)
    assert len(problems) == 31 and "最多显示 30 处" in problems[-1]


def test_marker_after_nested_template_is_still_checked(tmp_path):
    (tmp_path / "main.js").write_text(
        "const example = `outer ${enabled ? `\n/* PART-1 */\n` : ''}`;\n/* PART-2 */\n", encoding="utf-8")
    problems = unfinished_parts(tmp_path)
    assert len(problems) == 1 and "main.js:4" in problems[0] and "PART-2" in problems[0]


@pytest.mark.parametrize("path,source", [
    ("index.html", "<!doctype html>\n<!-- PART-1 -->"),
    ("src/main.js", "export const value = 1;\n/* PART-1 */"),
    ("style.css", "body {color: red;}\n/* PART-1 */"),
])
def test_validation_and_export_reject_incomplete_parts_without_node(tmp_path, monkeypatch, path, source):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    root = tmp_path / "game"
    engine.scaffold(root, {"name": "marker check", "dimension": "2d"})
    monkeypatch.setattr(engine, "node", lambda: None)
    (root / path).write_text(source, encoding="utf-8")
    checked = asyncio.run(engine.validate(root))
    exported = asyncio.run(engine.export(root))
    assert not checked.ok and "PART-1" in checked.log and path in checked.log
    assert not exported.ok and exported.action == "export" and not exported.artifacts
    assert "PART-1" in exported.log and not (root / "build/web.zip").exists()
    (root / path).write_text(source.replace("<!-- PART-1 -->", "<p>ready</p>").replace("/* PART-1 */", ""), encoding="utf-8")
    assert asyncio.run(engine.validate(root)).ok
    exported = asyncio.run(engine.export(root))
    assert exported.ok and exported.artifacts == ["build/web.zip"]
    with zipfile.ZipFile(root / "build/web.zip") as archive:
        assert archive.read(path) == (root / path).read_bytes()


def test_residuals_warn_without_blocking_validation_or_export(tmp_path, monkeypatch):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    monkeypatch.setattr(engine, "node", lambda: None)
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text('<!doctype html>\n<!-- TODO: polish -->\n<script>\n'
        'console.log("ready");\nwindow.__dbg = {};\ndebugger;\n</script>', encoding="utf-8")
    for action in (engine.validate, engine.export):
        result = asyncio.run(action(root))
        assert result.ok
        for line, label in ((2, "TODO"), (4, "console.log"), (5, "__dbg"), (6, "debugger")):
            assert f"index.html:{line} 含 {label}" in result.log


def test_residual_scan_skips_examples_and_bounds_advisories(tmp_path):
    (tmp_path / "main.js").write_text('const s="console.log(x); debugger; __dbg TODO";\n'
        'const t=`// TODO ${`console.log(x);`} /* __dbg */`;\n'
        'const r=/console.log(x); debugger; __dbg TODO/;\nconsolelog();\n'
        '// console.log(x); debugger; __dbg\n', encoding="utf-8")
    (tmp_path / "index.html").write_text('<textarea><!-- TODO --></textarea><p>TODO</p>'
        '<script type="application/json">{"x":"console.log(x);"}</script>', encoding="utf-8")
    assert residual_warnings(tmp_path) == []
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "main.js").write_text('// TODO', encoding="utf-8")
    assert residual_warnings(tmp_path) == []
    (tmp_path / "main.js").write_text('\n'.join('// TODO' for _ in range(60)), encoding="utf-8")
    warnings = residual_warnings(tmp_path)
    assert len(warnings) == 31 and "最多显示 30 处" in warnings[-1]
