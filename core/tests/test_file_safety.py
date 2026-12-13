import asyncio
import hashlib
import json
import os
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import FileConflictError, Storage


def invoke(ctx, name, **arguments):
    return asyncio.run(registry.call(ctx, name, arguments, [name]))


def test_agents_must_read_and_merge_after_another_agent_changes_a_file(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("shared", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/main.js", "const a = 1;\n")
    first, second = ToolContext(svc, pid), ToolContext(svc, pid)

    ok, output = invoke(first, "write_file", path="src/main.js", content="blind overwrite")
    assert not ok and "read_file" in output.text
    ok, output = invoke(first, "edit_file", path="src/main.js", old="1", new="2")
    assert not ok and "read_file" in output.text

    assert invoke(first, "read_file", path="res://src/main.js")[0]
    assert invoke(second, "read_file", path="src/../src/main.js")[0]
    assert invoke(first, "edit_file", path="src/main.js", old="1", new="2")[0]
    for name, arguments in (
        ("write_file", {"content": "stale"}),
        ("edit_file", {"old": "2", "new": "3"}),
        ("delete_file", {}),
    ):
        ok, output = invoke(second, name, path="src/main.js", **arguments)
        assert not ok and "版本冲突" in output.text
        assert svc.storage.read_game_file(pid, "src/main.js") == "const a = 2;\n"

    assert invoke(second, "read_file", path="src/main.js")[0]
    assert invoke(second, "write_file", path="src/main.js", content="const a = 2;\nconst b = 3;\n")[0]
    assert invoke(second, "edit_file", path="src/main.js", old="b = 3", new="b = 4")[0]
    assert svc.storage.read_game_file(pid, "src/main.js") == "const a = 2;\nconst b = 4;\n"


def test_edit_file_keeps_crlf_and_refuses_to_corrupt_non_utf8_files(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("encodings", "web", "2d")["id"]
    game = svc.storage.game_dir(pid)
    (game / "win.cs").write_bytes("﻿class A {\r\n  int hp = 1;\r\n}\r\n".encode("utf-8"))
    (game / "gbk.csv").write_bytes("名称,数值\r\n生命,1\r\n".encode("gbk"))
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="win.cs")[0]
    ok, output = invoke(ctx, "edit_file", path="win.cs", old="  int hp = 1;\n}", new="  int hp = 2;\n  int mp = 3;\n}")
    assert ok, output.text
    assert (game / "win.cs").read_bytes() == "﻿class A {\r\n  int hp = 2;\r\n  int mp = 3;\r\n}\r\n".encode("utf-8")
    assert invoke(ctx, "edit_file", path="win.cs", old="mp = 3", new="mp = 4")[0]  # 记录的版本与写入内容一致

    assert invoke(ctx, "read_file", path="gbk.csv")[0]
    ok, output = invoke(ctx, "edit_file", path="gbk.csv", old="1", new="2")
    assert not ok and "UTF-8" in output.text
    assert (game / "gbk.csv").read_bytes() == "名称,数值\r\n生命,1\r\n".encode("gbk")


def test_version_control_metadata_cannot_be_written_or_deleted(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("vcs", "web", "2d")["id"]
    hook = svc.storage.game_dir(pid) / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True)
    hook.write_text("#!/bin/sh\n")
    ctx = ToolContext(svc, pid)
    for path in (".git/hooks/post-checkout", "src/../.GIT/config"):
        ok, output = invoke(ctx, "write_file", path=path, content="rm -rf ~")
        assert not ok and "版本库元数据" in output.text
    revision = svc.storage.read_game_bytes_snapshot(pid, ".git/hooks/pre-commit")[1]
    with pytest.raises(Exception, match="版本库元数据"):
        svc.storage.delete_game_file(pid, ".git/hooks/pre-commit", expected_revision=revision)
    assert hook.read_text() == "#!/bin/sh\n" and not (hook.parent / "post-checkout").exists()


@pytest.mark.parametrize("existing", [False, True])
def test_concurrent_guarded_writers_only_one_wins(tmp_path, existing):
    storage = Storage(tmp_path)
    pid = storage.create_project("race", "web", "2d")["id"]
    revision = None
    if existing:
        storage.write_game_file(pid, "main.js", "initial")
        _, revision = storage.read_game_file_snapshot(pid, "main.js")
    barrier = Barrier(2)

    def write(content):
        barrier.wait(timeout=5)
        try:
            storage.write_game_file(pid, "main.js", content, expected_revision=revision)
            return content
        except FileConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["first", "second"]))
    successful = [result for result in results if result is not None]
    assert len(successful) == 1
    assert storage.read_game_file(pid, "main.js") == successful[0]


def test_failed_atomic_write_preserves_original_and_cleans_temporary_file(tmp_path, monkeypatch):
    storage = Storage(tmp_path)
    pid = storage.create_project("atomic", "web", "2d")["id"]
    storage.write_game_file(pid, "main.js", "original")

    def fail_replace(source, destination):
        raise OSError("simulated publish failure")

    monkeypatch.setattr("ruojing.storage.os.replace", fail_replace)
    with pytest.raises(OSError, match="publish failure"):
        storage.write_game_file(pid, "main.js", "partial replacement")
    assert storage.read_game_file(pid, "main.js") == "original"
    assert storage.list_game_files(pid) == ["main.js"]


def test_deleted_file_cannot_be_resurrected_from_a_stale_read(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("deletion", "web", "2d")["id"]
    first, second = ToolContext(svc, pid), ToolContext(svc, pid)
    assert invoke(first, "write_file", path="main.js", content="initial")[0]
    assert invoke(second, "read_file", path="main.js")[0]
    assert invoke(first, "delete_file", path="main.js")[0]
    ok, output = invoke(second, "write_file", path="main.js", content="stale")
    assert not ok and "版本冲突" in output.text
    assert not (svc.storage.game_dir(pid) / "main.js").exists()
    assert invoke(first, "write_file", path="main.js", content="intentional recreation")[0]


def test_game_revision_tracks_content_paths_and_deletion_but_excludes_caches(tmp_path):
    storage = Storage(tmp_path)
    pid = storage.create_project("snapshot", "web", "2d")["id"]
    empty = storage.game_revision(pid)
    storage.write_game_file(pid, "main.js", "initial")
    initial = storage.game_revision(pid)
    assert initial != empty
    storage.write_game_file(pid, "build/output.js", "generated")
    storage.write_game_file(pid, ".godot/imported/cache.txt", "generated")
    assert storage.game_revision(pid) == initial
    storage.write_game_file(pid, "main.js", "changed")
    changed = storage.game_revision(pid)
    assert changed != initial
    (storage.game_dir(pid) / "main.js").rename(storage.game_dir(pid) / "renamed.js")
    assert storage.game_revision(pid) != changed
    _, revision = storage.read_game_file_snapshot(pid, "renamed.js")
    storage.delete_game_file(pid, "renamed.js", expected_revision=revision)
    assert storage.game_revision(pid) == empty


def test_binary_asset_imports_are_idempotent_and_reject_unread_or_stale_overwrites(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("assets", "web", "2d")["id"]

    def asset(data):
        path = svc.storage.new_asset_path(pid, "image", ".png", "sprite")
        path.write_bytes(data)
        return svc.storage.add_asset(pid, "image", path, name="sprite", source="test")["id"]

    original, replacement, stale = asset(b"original"), asset(b"replacement"), asset(b"stale")
    first, second = ToolContext(svc, pid), ToolContext(svc, pid)
    target = "assets/player.png"
    assert invoke(first, "import_asset", asset_id=original, target=target)[0]
    # An identical import can be retried without a preceding read.
    assert svc.import_asset(pid, original, target) == target
    ok, output = invoke(second, "import_asset", asset_id=replacement, target=target)
    assert not ok and "read_file" in output.text
    ok, output = invoke(second, "read_file", path=target)
    assert ok and '"binary": true' in output.text
    assert invoke(first, "import_asset", asset_id=replacement, target=target)[0]
    ok, output = invoke(second, "import_asset", asset_id=stale, target=target)
    assert not ok and "版本冲突" in output.text
    assert (svc.storage.game_dir(pid) / target).read_bytes() == b"replacement"
    assert invoke(second, "read_file", path=target)[0]
    assert invoke(second, "import_asset", asset_id=stale, target=target)[0]
    assert (svc.storage.game_dir(pid) / target).read_bytes() == b"stale"


def test_edit_file_tolerates_whitespace_and_punctuation_but_only_unique_lines(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("fuzzy", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "main.js", "function tick() {\n    hp -= 1;  \n    label = \u201cHP\u2014low\u201d;\n}\n"
                                                "function draw() {\n    hp -= 1;\n}\n")
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="main.js")[0]
    # 模型写错了缩进和标点：按整行唯一匹配，替换内容平移到文件实际缩进
    ok, output = invoke(ctx, "edit_file", path="main.js", old="hp -= 1;\nlabel = \"HP-low\";", new="hp -= 2;\nlabel = \"HP\";")
    assert ok and "第 2–3 行" in output.text, output.text
    assert svc.storage.read_game_file(pid, "main.js").startswith("function tick() {\n    hp -= 2;\n    label = \"HP\";\n}\n")
    # 宽松匹配到多处时拒绝修改
    ok, output = invoke(ctx, "edit_file", path="main.js", old="  hp -= 1;", new="hp = 0;")
    assert ok, output.text  # 精确子串只出现一次（draw 中），不进入宽松匹配
    ok, output = invoke(ctx, "edit_file", path="main.js", old="}", new="};")
    assert not ok and "出现了" in output.text
    svc.storage.write_game_file(pid, "dup.js", "a  \nb\na \n", expected_revision=None)
    assert invoke(ctx, "read_file", path="dup.js")[0]
    ok, output = invoke(ctx, "edit_file", path="dup.js", old="a\n", new="c\n")
    assert not ok and "匹配到 2 处" in output.text
    assert svc.storage.read_game_file(pid, "dup.js") == "a  \nb\na \n"


FUZZY_INDENT_CASES = [
    # 语义编辑试点的原参数：old/new 第二行都多写了 1 个空格，源码缩进保持不变，同名属性不受影响
    ("same-name", "entity Rival {\n  prop speed: float = 6\n}\nentity Player {\n  prop speed: float = 6\n  on update { }\n}\n",
     "entity Player {\n   prop speed: float = 6\n", "entity Player {\n   prop speed: float = 7\n",
     "entity Rival {\n  prop speed: float = 6\n}\nentity Player {\n  prop speed: float = 7\n  on update { }\n}\n"),
    # 每行错得不一样：第一行少写、第二行多写，各自换算回源码
    ("mixed", "if (a) {\n    hit();\n    miss();\n}\n", "if (a) {\n hit();\n      miss();", "if (a) {\n hit(2);\n      miss(2);",
     "if (a) {\n    hit(2);\n    miss(2);\n}\n"),
    # 有意改缩进：相对 old 加深一级、减少一级，保留这次变化
    ("indent", "fn() {\n  a();\n  b();\n}\n", " a();\n b();", "  a();\nb();", "fn() {\n    a();\nb();\n}\n"),
    # 新增嵌套行：模型按 1 个空格一级书写，插入行参照前一行，按源码 2 个空格一级换算；两个 } 靠缩进区分
    ("nested", "if (a) {\n  hit();\n}\n", "if (a) {\n hit();\n}", "if (a) {\n hit();\n if (b) {\n  miss();\n }\n}",
     "if (a) {\n  hit();\n  if (b) {\n    miss();\n  }\n}\n"),
    # 制表符源码：模型用 4 个空格表示一级，加深部分按比例换成制表符
    ("tabs", "func a():\n\tif x:\n\t\tpass\n", "func a():\n    if x:\n        pass",
     "func a():\n    if x:\n        pass\n        hit()\n    done()", "func a():\n\tif x:\n\t\tpass\n\t\thit()\n\tdone()\n"),
    # CRLF 文件：缩进修正后仍逐行保留 CRLF
    ("crlf", "entity A {\r\n  prop v: float = 1\r\n  prop w: float = 2\r\n}\r\n", "entity A {\n   prop v: float = 1\n   prop w: float = 2",
     "entity A {\n   prop v: float = 3\n   prop w: float = 2", "entity A {\r\n  prop v: float = 3\r\n  prop w: float = 2\r\n}\r\n"),
    ("insert-before-child", "func tick():\r\n\tstep()\r\n", "func tick():\n    step()",
     "func tick():\n    prepare()\n    step()", "func tick():\r\n\tprepare()\r\n\tstep()\r\n"),
    ("untouched-blank", "entity A {\r\n \t\n  prop v: float = 1\r\n}\n", "entity A {\n\n   prop v: float = 1",
     "entity A {\n\n   prop v: float = 2", "entity A {\r\n \t\n  prop v: float = 2\r\n}\n"),
]


@pytest.mark.parametrize(("source", "old", "new", "expected"), [case[1:] for case in FUZZY_INDENT_CASES],
                         ids=[case[0] for case in FUZZY_INDENT_CASES])
def test_edit_file_lenient_match_keeps_source_indentation_line_by_line(services, source, old, new, expected):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("indent", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "main.js", source.encode())
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="main.js")[0]
    ok, output = invoke(ctx, "edit_file", path="main.js", old=old, new=new)
    assert ok and "忽略缩进" in output.text, output.text
    assert svc.storage.read_game_bytes_snapshot(pid, "main.js")[0] == expected.encode()


def test_edit_file_rejects_ambiguous_inserted_indent_atomically(services):
    svc = services(None)
    pid = svc.storage.create_project("indent", "godot", "2d")["id"]
    source = b"var speed = 1\r\nfunc tick():\r\n\tif ready:\r\n\t\tstep()\r\n"
    svc.storage.write_game_bytes(pid, "probe.gd", source)
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="probe.gd")[0]
    old = "func tick():\n    if ready:\n    step()"
    ok, output = invoke(ctx, "edit_file", path="probe.gd", edits=[
        {"old": "speed = 1", "new": "speed = 2"},
        {"old": old, "new": old.replace("    step()", "    prepare()\n    step()")},
    ])
    assert not ok and "缩进" in output.text
    assert svc.storage.read_game_bytes_snapshot(pid, "probe.gd")[0] == source


def test_edit_file_applies_multiple_edits_atomically(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("multi", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "cfg.js", "const speed = 1;\nconst jump = 2;\n")
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="cfg.js")[0]
    ok, output = invoke(ctx, "edit_file", path="cfg.js", edits=[{"old": "speed = 1", "new": "speed = 3"},
                                                                 {"old": "missing", "new": "x"}])
    assert not ok and "第 2 处修改失败" in output.text
    assert svc.storage.read_game_file(pid, "cfg.js") == "const speed = 1;\nconst jump = 2;\n"
    ok, output = invoke(ctx, "edit_file", path="cfg.js", edits=[{"old": "speed = 1", "new": "speed = 3"},
                                                                 {"old": "speed = 3;\nconst jump = 2", "new": "speed = 3;\nconst jump = 5"}])
    assert ok and "替换 2 处" in output.text, output.text
    assert svc.storage.read_game_file(pid, "cfg.js") == "const speed = 3;\nconst jump = 5;\n"
    for arguments in ({"old": "a", "edits": [{"old": "a", "new": "b"}]}, {"old": "speed"}, {}):
        ok, output = invoke(ctx, "edit_file", path="cfg.js", **arguments)
        assert not ok and "参数校验失败" in output.text


def test_partial_read_points_to_batched_continuation(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("paging", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/long.js", "".join(f"const v{i} = {i};\n" for i in range(250)))
    ctx = ToolContext(svc, pid)

    ok, output = invoke(ctx, "read_file", path="src/long.js")
    assert ok and "  200| const v199 = 199;" in output.text and "v200" not in output.text
    # 每多一步都会重发整段历史：续读提示要求把剩余片段放进同一步。
    assert output.text.endswith("…（还有 50 行，用 offset 继续读取；需要多段时在同一步一起发出）")
    ok, output = invoke(ctx, "read_file", path="src/long.js", offset=200)
    assert ok and output.text.startswith("  201| const v200 = 200;") and "还有" not in output.text


def test_truncated_markdown_read_appends_subsequent_heading_outline(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("md-outline", "web", "2d")["id"]
    lines = ["# 标题", "简介", *[f"正文 {i}" for i in range(12)],
             "## 核心循环", "说明", "```md", "## 代码块里的伪标题", "```", "### 挑战设计", "内容"]
    svc.storage.write_game_file(pid, "GDD.md", "\n".join(lines) + "\n")
    ctx = ToolContext(svc, pid)

    ok, output = invoke(ctx, "read_file", path="GDD.md", offset=0, limit=5)
    assert ok and "后续章节索引" in output.text
    assert "   15| ## 核心循环" in output.text
    assert "   20| ### 挑战设计" in output.text
    assert "代码块里的伪标题" not in output.text
    assert "    1| # 标题" not in output.text.split("后续章节索引", 1)[1]

    ok_full, output_full = invoke(ctx, "read_file", path="GDD.md", offset=0, limit=50)
    assert ok_full and "后续章节索引" not in output_full.text


def test_two_line_page_keeps_memory_bounded_and_checks_edits_outside_the_page(services):
    from ruojing.tools.builtin import ReadFileArgs, read_file

    svc = services(lambda *_: None)
    pid = svc.storage.create_project("bounded paging", "web", "2d")["id"]
    path = svc.storage.game_dir(pid) / "large.txt"
    ctx = ToolContext(svc, pid)
    args = ReadFileArgs(path="large.txt", offset=510, limit=2)
    line = b"x" * 63 + b"\n"
    for size in (64 * 1024, 8 * 1024 * 1024):
        count = size // len(line)
        data = line * count
        path.write_bytes(data)
        tracemalloc.start()
        try:
            result = asyncio.run(read_file(ctx, args))
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert result.splitlines()[:2] == [f"{n:>5}| {'x' * 63}" for n in (511, 512)]
        assert f"还有 {count - 512} 行" in result
        assert ctx.state["file_revisions"][svc.storage.game_file_key(pid, args.path)] == hashlib.sha256(data).hexdigest()
        assert peak < 2 * 1024 * 1024

    stat = path.stat()
    with path.open("r+b") as stream:
        stream.seek(-2, os.SEEK_END)
        stream.write(b"y")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    ok, output = invoke(ctx, "edit_file", path=args.path, old="x", new="z")
    assert not ok and "版本冲突" in output.text, output.text


def test_line_pages_preserve_splitlines_across_byte_boundaries(services):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("chunk boundaries", "web", "2d")["id"]
    path = svc.storage.game_dir(pid) / "lines.txt"
    first = b"\xef\xbb\xbf" + b"x" * (65536 - 4) + b"\r"
    second = b"\n" + b"y" * (65536 - 2) + "界".encode()
    data = first + second + "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029".encode() + b"tail\xe2\x82"
    for raw in (data, b"", b"\r\n\n", b"last", b"last\n"):
        path.write_bytes(raw)
        expected = raw.decode("utf-8", errors="replace").splitlines()
        for offset, limit in [(0, 1), (1, 4), (0, 30), (len(expected) + 1, 2)]:
            rows, count, revision = svc.storage.read_game_file_page(pid, path.name, offset, limit)
            assert (rows, count) == (expected[offset:offset + limit], len(expected))
            assert revision == hashlib.sha256(raw).hexdigest()


def test_binary_read_registers_fresh_digest_when_stat_is_unchanged(services):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("binary version", "web", "2d")["id"]
    path = svc.storage.game_dir(pid) / "mesh.bin"
    path.write_bytes(b"a" * 100000)
    svc.storage.game_file_digest(pid, path.name)
    stat = path.stat()
    data = b"b" * 100000
    path.write_bytes(data)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    ctx = ToolContext(svc, pid)
    ok, output = invoke(ctx, "read_file", path=path.name)
    revision = hashlib.sha256(data).hexdigest()
    assert ok and json.loads(output.text) == dict(path=path.name, binary=True, size=len(data), revision=revision)
    assert ctx.state["file_revisions"][svc.storage.game_file_key(pid, path.name)] == revision


def test_search_bounds_memory_and_skips_oversized_files_before_open(services, monkeypatch):
    from ruojing.tools.builtin import SEARCH_FILE_LIMIT, SearchFilesArgs, search_files

    svc = services(lambda *_: None)
    pid = svc.storage.create_project("streaming search", "web", "2d")["id"]
    root = svc.storage.game_dir(pid)
    oversized = root / "oversized.txt"
    oversized.write_bytes(b"x" * (SEARCH_FILE_LIMIT + 1))
    prefix = "one\r\nneedle\u2028needle\n".encode()
    for i in range(8):
        (root / f"part{i}.txt").write_bytes(prefix + (b"x" * 127 + b"\n") * 4096)
    open_file = Path.open

    def checked_open(path, *args, **kwargs):
        assert path.name != oversized.name
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", checked_open)
    ctx = ToolContext(svc, pid)
    tracemalloc.start()
    try:
        result = asyncio.run(search_files(ctx, SearchFilesArgs(query="needle", glob="*.txt", limit=2)))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert "8 个文件中找到 16 处匹配" in result and "搜索了 8 个文本文件" in result
    assert "1 个超过 2 MB 的文件未搜索" in result
    assert result.splitlines()[1:] == ["part0.txt:2: needle", "part0.txt:3: needle"]
    assert not ctx.state.get("file_revisions")
    assert peak < 2 * 1024 * 1024


def test_search_files_finds_lines_with_glob_regex_and_limits(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("search", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/player.js", "let Score = 0;\nfunction addScore(n) { score += n; }\n")
    svc.storage.write_game_file(pid, "src/ui/hud.js", "draw(score);\n")
    svc.storage.write_game_file(pid, "notes.md", "score 规则\n")
    (svc.storage.game_dir(pid) / "logo.png").write_bytes(b"score")
    ctx = ToolContext(svc, pid)

    ok, output = invoke(ctx, "search_files", query="score")
    assert ok and "3 个文件中找到 4 处" in output.text, output.text
    assert "src/player.js:2: function addScore" in output.text and "logo.png" not in output.text
    ok, output = invoke(ctx, "search_files", query="score", case_sensitive=True, glob="*.js")
    assert ok and "notes.md" not in output.text and "player.js:1" not in output.text and "hud.js:1" in output.text
    ok, output = invoke(ctx, "search_files", query=r"add\w+\(", regex=True, glob="src/*.js")
    assert ok and "1 个文件中找到 1 处" in output.text
    ok, output = invoke(ctx, "search_files", query="score", limit=1)
    assert ok and "仅列出前 1 处" in output.text
    ok, output = invoke(ctx, "search_files", query="(", regex=True)
    assert not ok and "正则表达式无效" in output.text
    assert invoke(ctx, "search_files", query="nothing-here")[1].text.startswith("没有找到匹配")
    # 搜索不等于读取：直接修改仍要求先 read_file
    ok, output = invoke(ctx, "edit_file", path="src/ui/hud.js", old="score", new="hp")
    assert not ok and "read_file" in output.text


def test_edit_file_preserves_mixed_line_endings_and_bom_via_lcs(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("mixed_eol", "web", "2d")["id"]
    game = svc.storage.game_dir(pid)
    # 混合换行符 + BOM：第1行 CRLF，第2行 LF，第3行 CRLF
    (game / "mixed.js").write_bytes("\ufeffconst a = 1;\r\nconst b = 2;\nconst c = 3;\r\n".encode("utf-8"))
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="mixed.js")[0]
    ok, output = invoke(ctx, "edit_file", path="mixed.js", old="const a = 1;\nconst b = 2;", new="const a = 1;\nconst b = 20;")
    assert ok, output.text
    # 未改动的第1行仍保持 \r\n，第2行保持 \n，第3行保持 \r\n，BOM 仍保留
    assert (game / "mixed.js").read_bytes() == "\ufeffconst a = 1;\r\nconst b = 20;\nconst c = 3;\r\n".encode("utf-8")


def test_patch_files_atomic_multi_file_add_update_delete_and_syntax_hint(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("patch_test", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/old.js", "const x = 1;\n")
    svc.storage.write_game_file(pid, "src/remove.js", "obsolete();\n")
    ctx = ToolContext(svc, pid)
    assert invoke(ctx, "read_file", path="src/old.js")[0]
    assert invoke(ctx, "read_file", path="src/remove.js")[0]

    # 任一文件替换失败时，所有文件均不改动
    ok, output = invoke(ctx, "patch_files", files=[
        {"action": "add", "path": "src/new.js", "content": "export const y = 2;\n"},
        {"action": "update", "path": "src/old.js", "edits": [{"old": "nonexistent", "new": "3"}]},
        {"action": "delete", "path": "src/remove.js"},
    ])
    assert not ok and "全部文件未改动" in output.text
    assert not (svc.storage.game_dir(pid) / "src/new.js").exists()
    assert svc.storage.read_game_file(pid, "src/old.js") == "const x = 1;\n"
    assert (svc.storage.game_dir(pid) / "src/remove.js").exists()

    # 全部合法时一次性原子完成，并对 JSON 提供轻量语法检查提醒
    ok, output = invoke(ctx, "patch_files", files=[
        {"action": "add", "path": "src/new.js", "content": "export const y = 2;\n"},
        {"action": "add", "path": "config.json", "content": "{broken json"},
        {"action": "update", "path": "src/old.js", "edits": [{"old": "x = 1", "new": "x = 10"}]},
        {"action": "delete", "path": "src/remove.js"},
    ])
    assert ok, output.text
    assert "A src/new.js" in output.text and "M src/old.js" in output.text and "D src/remove.js" in output.text
    assert "语法提醒：JSON" in output.text
    assert svc.storage.read_game_file(pid, "src/new.js") == "export const y = 2;\n"
    assert svc.storage.read_game_file(pid, "src/old.js") == "const x = 10;\n"
    assert not (svc.storage.game_dir(pid) / "src/remove.js").exists()



def test_patch_files_rolls_back_when_a_write_fails_midway(services, monkeypatch):
    import ruojing.storage as storage_module
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("patch_rollback", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "a.js", "const a = 1;\n")
    svc.storage.write_game_file(pid, "b.js", "const b = 1;\n")
    svc.storage.write_game_file(pid, "gone.js", "old();\n")
    ctx = ToolContext(svc, pid)
    for path in ("a.js", "b.js", "gone.js"):
        assert invoke(ctx, "read_file", path=path)[0]
    real_write = storage_module._atomic_write

    def flaky(path, content):
        if path.name == "b.js":
            raise PermissionError("文件被其他程序占用")  # Windows 上常见的中途失败
        real_write(path, content)

    monkeypatch.setattr(storage_module, "_atomic_write", flaky)
    ok, output = invoke(ctx, "patch_files", files=[
        {"action": "add", "path": "new.js", "content": "const n = 1;\n"},
        {"action": "update", "path": "a.js", "edits": [{"old": "a = 1", "new": "a = 2"}]},
        {"action": "update", "path": "b.js", "edits": [{"old": "b = 1", "new": "b = 2"}]},
        {"action": "delete", "path": "gone.js"},
    ])
    assert not ok and "占用" in output.text
    game = svc.storage.game_dir(pid)
    assert not (game / "new.js").exists()
    assert svc.storage.read_game_file(pid, "a.js") == "const a = 1;\n"
    assert svc.storage.read_game_file(pid, "b.js") == "const b = 1;\n"
    assert (game / "gone.js").exists()
    # 回滚后版本表仍对应原内容，修复占用后可以直接重试
    monkeypatch.setattr(storage_module, "_atomic_write", real_write)
    ok, output = invoke(ctx, "patch_files", files=[
        {"action": "update", "path": "a.js", "edits": [{"old": "a = 1", "new": "a = 2"}]},
        {"action": "delete", "path": "gone.js"},
    ])
    assert ok, output.text
    assert svc.storage.read_game_file(pid, "a.js") == "const a = 2;\n" and not (game / "gone.js").exists()


@pytest.mark.parametrize("path,content,expected", [
    ("tsconfig.json", '{\n  // 编译选项\n  "compilerOptions": {"strict": true, /* 严格 */ "target": "es2022",},\n}\n', ""),
    (".vscode/settings.json", '{"editor.tabSize": 2, // 注释\n}', ""),
    ("data/levels.json", '{"a": 1,}', "JSON 第 1 行"),
    ("player.gd", 'extends Node2D\n\nfunc _ready():\n\tvar s = "(" # )\n\tprint(s)\n', ""),
    ("player.gd", 'extends Node2D\n\nfunc _ready():\n\tprint(Vector2(1, 2)\n\nfunc b():\n\tpass\n', "GDScript 第 4 行的「(」没有闭合"),
    ("player.gd", 'func a():\n\tpass\n\nfunc b():\n    pass\n', "GDScript 第 5 行用空格缩进，而文件前面用的是制表符"),
    ("player.gd", 'var d = {\n    "k": 1,\n}\nfunc a():\n\tpass\n', ""),  # 括号内的对齐不算缩进
    ("Player.cs", 'class P {\n  string s = @"a""}"; // }\n  char c = \'{\';\n  void M() { }\n}\n', ""),
    ("Player.cs", 'class P {\n  void M() {\n    if (x) { }\n}\n', "C# 第 1 行的「{」没有闭合"),
    ("Player.cs", 'class P {\n  void M() { var a = (1 + 2]; }\n}\n', "C# 第 2 行的「]」与第 2 行的「(」不匹配"),
])
def test_syntax_hint_languages(services, path, content, expected):
    from ruojing.tools.syntax import syntax_hint
    svc = services(lambda m, t: None)
    hint = asyncio.run(syntax_hint(svc, path, content.encode("utf-8")))
    assert (expected in hint and hint) if expected else hint == ""


def test_javascript_syntax_hint_uses_node(services):
    from ruojing.config import find_executable
    from ruojing.tools.syntax import syntax_hint
    if not find_executable("", "NODE", ["node"]):
        pytest.skip("未找到 node")
    svc = services(lambda m, t: None)
    assert asyncio.run(syntax_hint(svc, "src/main.js", b"import x from './x.js';\nexport const a = 1;\n")) == ""
    hint = asyncio.run(syntax_hint(svc, "src/main.js", b"const a = 1;\nconst = 2;\nconst b = 3;\n"))
    assert "JavaScript 第 2 行语法错误" in hint and "SyntaxError" in hint
