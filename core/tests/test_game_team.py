"""The expert team archive must import into RuoJing and match the Hub agent-group layout."""
import io
import json
import os
import zipfile
from pathlib import Path

import yaml

from ruojing.skill_market import expert_team, inspect_package
from scripts.build_game_team import AVATAR, LEADER, MAX_INSTRUCTIONS, SOURCE, VERSION, _team, build_package
from scripts.build_craft_plugin import PACK, ROOT


def test_game_team_package_layout_and_import(tmp_path, monkeypatch):
    raw = build_package()
    assert raw == build_package()
    team = _team()
    slug = team["name"]
    outer = f"{slug}-{VERSION}/"
    inner = outer + slug + "/"
    entries = {entry["path"].rsplit("/", 1)[1]: PACK / entry["path"]
               for entry in json.loads((PACK / "pack.json").read_text("utf-8"))["skills"]}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        hub = yaml.safe_load(archive.read(outer + "plugin.yaml"))
        native = json.loads(archive.read(inner + "manifest.json"))
        assert hub["runtime"] == {"type": "agent-group"} and native["package_type"] == "agent_group"
        assert native["version"] == hub["version"] == VERSION
        assert native["name"] == hub["name"] == slug
        assert native["agents"] == list(team["members"]) and native["agents"][0] == LEADER
        assert native["skills"] == team["skills"]
        assert archive.read(inner + AVATAR) == (ROOT / "web/public/logo.png").read_bytes()
        assert archive.read(inner + "LICENSE") == (ROOT / "LICENSE").read_bytes()
        expected = {outer + "plugin.yaml", *(inner + name for name in (
            "README.md", "LICENSE", "NOTICE", "manifest.json", AVATAR))}
        for name in native["agents"]:
            member = json.loads(archive.read(inner + f"agents/{name}/manifest.json"))
            assert member["package_type"] == "agent_template" and member["version"] == VERSION
            assert member["description"] and "mcps" not in member
            expected.add(inner + f"agents/{name}/manifest.json")
            if name == LEADER:
                assert member["persona"] == {"dir": "."}
                expected.add(inner + "agents/leader/AGENT.md")
            else:
                assert member["persona"] == {"dir": "persona"}
                expected.update(inner + f"agents/{name}/persona/{path.name}"
                                for path in (SOURCE / "agents" / name / "persona").glob("*.md"))
        for name in native["skills"]:
            for file in entries[name].rglob("*"):
                if file.is_file():
                    path = inner + f"skills/{name}/" + file.relative_to(entries[name]).as_posix()
                    assert archive.read(path) == file.read_bytes()
                    expected.add(path)
        assert sorted(archive.namelist()) == sorted(expected)
        assert all(info.file_size <= 50 * info.compress_size for info in archive.infolist())

    result = inspect_package(raw, "agent-group", VERSION)
    assert result["compatible"], result["reason"]
    equipment = result["equipment"]
    assert [member["lead"] for member in equipment["members"]] == [True] + [False] * 4
    assert all(0 < len(member["instructions"]) <= MAX_INSTRUCTIONS for member in equipment["members"])
    assert len(equipment["skills"]) == len(team["skills"])
    roles = ["producer", "designer", "web_engineer", "playtester", "qa"]
    assert [member.role for member in expert_team(equipment, "web", roles).members] == roles

    if checkout := os.getenv("RUOJING_TEST_SKILLHUB"):
        monkeypatch.syspath_prepend(str(Path(checkout) / "marketplace"))
        monkeypatch.syspath_prepend(str(Path(checkout) / "cli"))
        from cli_core.plugin import plugin_pack, plugin_validate
        from plugins_market.validation import extract_plugin_metadata

        zipfile.ZipFile(io.BytesIO(raw)).extractall(tmp_path)
        assert plugin_validate(tmp_path / outer).ok
        repacked = plugin_pack(tmp_path / outer, tmp_path / "cli")
        for data in (raw, repacked.read_bytes()):
            metadata = extract_plugin_metadata(data)
            assert metadata["plugin_type"] == "agent-group"
            assert metadata["name"] == slug and metadata["version"] == VERSION
            assert metadata["display_name"] == hub["display_name"] and metadata["icon_bytes"]
