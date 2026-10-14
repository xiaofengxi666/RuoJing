import asyncio
from concurrent.futures import ThreadPoolExecutor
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
