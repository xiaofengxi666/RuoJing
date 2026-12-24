"""The release archive must work as a single Hub asset and a native JiuwenSwarm plugin."""
import io
import json
import os
import zipfile
from pathlib import Path

import yaml

from scripts.build_craft_plugin import PACK, ROOT, SLUG, VERSION, build_package


def test_craft_plugin_preserves_all_original_files(tmp_path, monkeypatch):
    raw = build_package()
    assert raw == build_package()
    source = json.loads((PACK / "pack.json").read_text("utf-8"))
    outer = f"{SLUG}-{VERSION}/"
    inner = outer + SLUG + "/"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        hub = yaml.safe_load(archive.read(outer + "plugin.yaml"))
        native = json.loads(archive.read(inner + "manifest.json"))
        assert hub["runtime"] == {"type": "agent-plugin"} and native["package_type"] == "plugin"
        assert native["version"] == hub["version"] == VERSION
        assert native["id"] == hub["name"] == SLUG
        assert native["default_init_input"] == native["quick_inputs"][0]
        assert archive.read(inner + native["avatar"]) == (ROOT / "web/public/logo.png").read_bytes()
        assert archive.read(inner + "LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert archive.read(inner + "NOTICE") == (PACK / "NOTICE").read_bytes()
        expected = {outer + "plugin.yaml", *(inner + name for name in (
            "README.md", "LICENSE", "NOTICE", "manifest.json", native["avatar"]))}
        readme = archive.read(inner + "README.md").decode()
        assert len(native["skills"]) == len(source["skills"]) == 27
        for spec, entry in zip(native["skills"], source["skills"], strict=True):
            folder = PACK / entry["path"]
            assert spec == {"dir": f"./skills/{folder.name}", "mode": "auto_list"}
            assert f"(skills/{folder.name}/SKILL.md)" in readme
            for file in folder.rglob("*"):
                if file.is_file():
                    name = inner + f"skills/{folder.name}/" + file.relative_to(folder).as_posix()
                    assert archive.read(name) == file.read_bytes()
                    expected.add(name)
        assert sorted(archive.namelist()) == sorted(expected)
        assert all(info.file_size <= 50 * info.compress_size for info in archive.infolist())

        if checkout := os.getenv("RUOJING_TEST_SKILLHUB"):
            monkeypatch.syspath_prepend(str(Path(checkout) / "marketplace"))
            monkeypatch.syspath_prepend(str(Path(checkout) / "cli"))
            from cli_core.plugin import plugin_pack, plugin_validate
            from plugins_market.validation import extract_plugin_metadata

            archive.extractall(tmp_path)
            assert plugin_validate(tmp_path / outer).ok
            repacked = plugin_pack(tmp_path / outer, tmp_path / "cli")
            for data in (raw, repacked.read_bytes()):
                result = extract_plugin_metadata(data)
                assert result["plugin_type"] == "agent-plugin"
                assert result["name"] == SLUG and result["version"] == VERSION
                assert result["display_name"] == hub["display_name"] and result["icon_bytes"]
