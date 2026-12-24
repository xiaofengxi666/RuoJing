import pytest

from ruojing import world
from scripts.migrate_world_imports import MOVED, main, migrate


def test_migrates_only_existing_module_names_and_preserves_aliases():
    from pathlib import Path

    assert all((Path(world.__file__).parent / f"{name}.py").is_file() for name in MOVED)
    before = """from ruojing.world_model import world_snapshot  # ruojing.world_model
import ruojing.world_rules, ruojing.world_godot as gd
from ruojing import (world_model, world_source as src)
名字 = 'ruojing.world_rules'; x = ruojing.world_rules.evaluate
from ruojing.world_other import untouched
"""
    after = """from ruojing.world.model import world_snapshot  # ruojing.world_model
import ruojing.world.rules, ruojing.world.godot as gd
from ruojing.world import (model as world_model, source as src)
名字 = 'ruojing.world_rules'; x = ruojing.world.rules.evaluate
from ruojing.world_other import untouched
"""
    assert migrate(before) == after == migrate(after)


@pytest.mark.parametrize("encoding", ["utf-8-sig", "gbk"])
def test_preview_and_write_preserve_newlines_and_encoding(tmp_path, encoding, capsys):
    path = tmp_path / "outside.py"
    source = ("# coding: gbk\r\n" if encoding == "gbk" else "") + "from ruojing.world_model import world_focus  # 保留\r\n"
    path.write_bytes(source.encode(encoding))
    assert main([str(path)]) == 0 and "+from ruojing.world.model" in capsys.readouterr().out
    assert path.read_bytes() == source.encode(encoding)
    assert main(["--write", str(path)]) == 0
    assert path.read_bytes() == source.replace("world_model", "world.model").encode(encoding)


def test_mixed_imports_stop_before_any_files_are_written(tmp_path):
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_bytes(b"import ruojing.world_model\n")
    b.write_bytes(b"from ruojing import world_rules, storage\n")
    assert main(["--write", str(a), str(b)]) == 1
    assert a.read_bytes() == b"import ruojing.world_model\n"
