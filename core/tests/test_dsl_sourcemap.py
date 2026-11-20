"""DSL source map：真实编译工程后，把 main.js / main.gd 的运行时位置映射回 .rj。"""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing.engines.base import Engine
from ruojing.engines.dsl import DslEngine


MAIN_RJ = """game 测试 3d
extern fn boom()
entity A {
  on start {
    boom()
  }
}
spawn A at (0, 0, 0)
"""

# main.rj 里 boom() 调用所在行（1 基）
CALL_LINE = MAIN_RJ.splitlines().index("    boom()") + 1


@pytest.fixture
def engine():
    return DslEngine({})


def _compile(engine: DslEngine, game_dir: Path, target: str = "web") -> Path:
    if engine.compiler_cmd() is None:
        pytest.skip("需要本机 Node 与 dsl/dist/rjc.mjs")
    result, out = asyncio.run(engine._compile(game_dir, "test", target))
    assert result.ok, result.log
    return out


def _project(game_dir: Path):
    (game_dir / "main.rj").write_text(MAIN_RJ, encoding="utf-8")
    (game_dir / "native" / "web").mkdir(parents=True)
    (game_dir / "native" / "web" / "boom.js").write_text(
        'export function boom() { throw new Error("boom") }\n', encoding="utf-8")
    (game_dir / "native" / "godot").mkdir(parents=True)
    (game_dir / "native" / "godot" / "boom.gd").write_text(
        "static func boom() -> void:\n\tpush_error(\"boom\")\n", encoding="utf-8")
    (game_dir / "native" / "unreal").mkdir(parents=True)
    (game_dir / "native" / "unreal" / "boom.cpp").write_text(
        '#include "../RjRuntime.h"\n'
        'RJValue n_boom(ARjRuntime* R, const TArray<RJValue>& Args) { return RJNull(); }\n', encoding="utf-8")
    (game_dir / "native" / "cocos").mkdir(parents=True)
    (game_dir / "native" / "cocos" / "boom.ts").write_text(
        'export function boom() { throw new Error("boom"); }\n', encoding="utf-8")


def _find_line(text: str, needle: str) -> int:
    for i, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return i
    raise AssertionError(f"{needle} 不在生成文件里")


def test_web_stack_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    stack = f"Error: boom\n    at n_boom (http://localhost/export/web/src/main.js?v=1:{gen_line}:5)"
    mapped = engine.map_locations(tmp_path, stack)
    assert f"main.rj:{CALL_LINE}:" in mapped
    # 支持库 rj.js 与无映射行保持原样
    assert "main.js?" not in mapped
    other = engine.map_locations(tmp_path, f"    at step (src/rj.js:3:7)")
    assert "rj.js:3:7" in other


def test_godot_stack_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path, "godot")
    main_gd = (out / "scripts" / "main.gd").read_text(encoding="utf-8")
    gen_line = _find_line(main_gd, "boom(")
    log = f"SCRIPT ERROR: boom\n   res://scripts/main.gd:{gen_line}"
    mapped = engine.map_locations(tmp_path, log)
    assert f"main.rj:{CALL_LINE}:" in mapped


def test_cocos_stack_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path, "cocos")
    main_ts = (out / "assets" / "scripts" / "main.ts").read_text(encoding="utf-8")
    line = _find_line(main_ts, "n_boom(")
    mapped = engine.map_locations(tmp_path, f"assets/scripts/main.ts:{line}:5: boom")
    assert f"main.rj:{CALL_LINE}:" in mapped


def test_read_runtime_errors_maps_console_entries(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    from ruojing.tools.builtin import read_runtime_errors, NoArgs
    entries = [{"level": "error", "message": "boom", "source": f"src/main.js:{gen_line}", "line": gen_line}]
    ctx = SimpleNamespace(
        project={"engine": "dsl"},
        project_id="p1",
        services=SimpleNamespace(
            console={"p1": entries},
            engine_for=lambda project: engine,
            storage=SimpleNamespace(game_dir=lambda pid: tmp_path),
        ),
    )
    text = asyncio.run(read_runtime_errors(ctx, NoArgs()))
    assert f"main.rj:{CALL_LINE}:" in text


def test_non_dsl_engine_is_identity(tmp_path: Path):
    text = "at n_boom (export/web/src/main.js:10:5)"
    assert Engine({}).map_locations(tmp_path, text) == text
    # map 文件不存在时 DslEngine 也不改写
    assert DslEngine({}).map_locations(tmp_path, text) == text


def test_preview_url_with_port_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    # 真实预览 URL 形如 http://127.0.0.1:PORT/p/<key>/export/web/...（preview.py grant）
    stack = (f"Error: boom\n    at n_boom "
             f"(http://127.0.0.1:8765/p/AbCdEf0123/export/web/src/main.js?v=1:{gen_line}:5)")
    mapped = engine.map_locations(tmp_path, stack)
    assert f"at n_boom (main.rj:{CALL_LINE}:" in mapped
    assert "127.0.0.1" not in mapped


def test_console_source_full_url_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    # console 条目 source 是完整 URL、line 单列（app.py /console → read_runtime_errors 的 source:line 拼法）
    from ruojing.tools.builtin import read_runtime_errors, NoArgs
    entries = [{"level": "error", "message": "boom",
                "source": "http://127.0.0.1:8765/p/AbCdEf0123/export/web/src/main.js",
                "line": gen_line}]
    ctx = SimpleNamespace(
        project={"engine": "dsl"},
        project_id="p1",
        services=SimpleNamespace(
            console={"p1": entries},
            engine_for=lambda project: engine,
            storage=SimpleNamespace(game_dir=lambda pid: tmp_path),
        ),
    )
    text = asyncio.run(read_runtime_errors(ctx, NoArgs()))
    assert f"main.rj:{CALL_LINE}:" in text
    assert "127.0.0.1" not in text


def test_windows_and_file_url_locations_map_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    # node --check 用绝对路径；浏览器 file:// 协议三斜杠
    text = ("E:\\proj\\game\\export\\web\\src\\main.js:%d\n"
            "file:///E:/proj/game/export/web/src/main.js:%d:3" % (gen_line, gen_line))
    mapped = engine.map_locations(tmp_path, text)
    assert mapped.count(f"main.rj:{CALL_LINE}:") == 2
    assert "E:" not in mapped and "file:" not in mapped


def test_multiple_locations_in_one_text(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path)
    main_js = (out / "src" / "main.js").read_text(encoding="utf-8")
    gen_line = _find_line(main_js, "boom(")
    text = (f"- boom (http://127.0.0.1:8765/p/k1/export/web/src/main.js:{gen_line})\n"
            f"    at n_boom (src/main.js:{gen_line}:5)")
    mapped = engine.map_locations(tmp_path, text)
    assert mapped.count(f"main.rj:{CALL_LINE}:") == 2


@pytest.mark.parametrize("msvc", [False, True])
def test_unreal_logic_and_data_locations_map_back_to_rj(tmp_path: Path, engine: DslEngine, msvc: bool):
    _project(tmp_path)
    out = _compile(engine, tmp_path, "unreal")
    module = out / "Source" / "RuoJingGame"
    logic = module / "RjGame.cpp"
    data = module / "RjGameData.cpp"
    call_line = _find_line(logic.read_text(encoding="utf-8"), "n_boom(")
    spawn_line = _find_line(data.read_text(encoding="utf-8"), 'I.Type = TEXT("A")')
    location = lambda path, line: f"{path}({line}, 5)" if msvc else f"{path}:{line}:5"
    log = (f"{location(logic, call_line)}: error C0000: boom\n"
           f"{location(data, spawn_line)}: error C0000: spawn")
    mapped = engine.map_locations(tmp_path, log)
    assert f"main.rj:{CALL_LINE}:" in mapped
    assert "main.rj:8:1" in mapped
    assert "RjGame.cpp" not in mapped and "RjGameData.cpp" not in mapped
    assert "error C0000: boom" in mapped and "error C0000: spawn" in mapped
    unmapped = f"{logic}(1,5): error C0000: template line"
    assert engine.map_locations(tmp_path, unmapped) == unmapped


def test_unreal_msvc_line_without_column_maps_back_to_rj(tmp_path: Path, engine: DslEngine):
    _project(tmp_path)
    out = _compile(engine, tmp_path, "unreal")
    logic = out / "Source" / "RuoJingGame" / "RjGame.cpp"
    line = _find_line(logic.read_text(encoding="utf-8"), "n_boom(")
    mapped = engine.map_locations(tmp_path, f"{logic}({line}): error C0000: boom")
    assert f"main.rj:{CALL_LINE}:" in mapped
