"""Verify the shipped modules, including the official host when it is available."""
import asyncio
import base64
import importlib.util
import io
import json
import os
import zipfile
from pathlib import Path

import pytest
import yaml
from PIL import Image

from scripts.build_native_toolkit import PRODUCTS, VERSION, bundle


@pytest.mark.parametrize("name", PRODUCTS)
def test_native_zip(name, tmp_path, monkeypatch):
    slug = "ruojing-" + name
    raw = bundle(name)
    assert raw == bundle(name)
    root = tmp_path / f"{slug}-{VERSION}"
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert len(z.namelist()) == len(set(z.namelist())) == 9
        assert all(path.startswith(root.name + "/") and ".." not in Path(path).parts for path in z.namelist())
        z.extractall(tmp_path)
    hub = yaml.safe_load((root / "plugin.yaml").read_bytes())
    manifest = json.loads((root / slug / "manifest.json").read_bytes())
    assert hub["runtime"]["type"] == "agent-plugin" and manifest["package_type"] == "plugin"
    assert manifest["id"] == hub["name"] == slug and manifest["version"] == hub["version"] == VERSION
    assert manifest["quick_inputs"][0] == manifest["default_init_input"]
    assert len(manifest["tags"]) == len(manifest["quick_inputs"]) == 3
    assert ("rails" in manifest) == (name == "agentbudget")
    skill = root / slug / manifest["skills"][0]["dir"] / "SKILL.md"
    assert yaml.safe_load(skill.read_text("utf-8").split("---", 2)[1])["name"] == slug
    if checkout := os.getenv("RUOJING_TEST_SKILLHUB"):
        monkeypatch.syspath_prepend(str(Path(checkout) / "marketplace"))
        monkeypatch.syspath_prepend(str(Path(checkout) / "cli"))
        from cli_core.plugin import plugin_pack, plugin_validate
        from plugins_market.validation import extract_plugin_metadata
        assert plugin_validate(root).ok and plugin_validate(skill.parent).ok
        repacked = plugin_pack(root, tmp_path / "cli")
        for data in (raw, repacked.read_bytes()):
            item = extract_plugin_metadata(data)
            assert item["plugin_type"] == "agent-plugin" and item["name"] == slug and item["icon_bytes"]
            assert item["version"] == VERSION and item["display_name"] == hub["display_name"]
        with zipfile.ZipFile(io.BytesIO(raw)) as before, zipfile.ZipFile(repacked) as after:
            assert {k: before.read(k) for k in before.namelist()} == {k: after.read(k) for k in after.namelist()}


@pytest.fixture
def unpack(tmp_path):
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.sys_operation.cwd import set_workspace

    def load(name):
        slug = "ruojing-" + name
        with zipfile.ZipFile(io.BytesIO(bundle(name))) as archive:
            archive.extractall(tmp_path)
        folder = tmp_path / f"{slug}-{VERSION}" / slug
        spec = importlib.util.spec_from_file_location(name, folder / "plugin.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        manifest = json.loads((folder / "manifest.json").read_bytes())
        tool = getattr(module, manifest["tools"][0]["class"])()

        async def invoke(args):
            set_workspace(str(tmp_path))
            return await tool.invoke(args)

        return module, lambda **args: asyncio.run(invoke(args))
    return load


def test_visual_compare_and_layout(unpack, tmp_path):
    _, call = unpack("visualqa")
    demo = call(action="demo", heatmap=True)
    assert demo["bounds_xyxy"] == [40, 25, 80, 45] and demo["changed_pixels"] == 800
    assert demo["layout_issues"][0]["pixels"] == 100
    png = base64.b64decode(demo["multimodal"][0]["data_url"].split(",")[1])
    assert Image.open(io.BytesIO(png)).size == (160, 90)
    img = Image.new("RGB", (128, 64), "white")
    img.save(tmp_path / "before.png")
    img.paste("black", (3, 5, 13, 25))
    img.save(tmp_path / "after.png")
    args = dict(action="review", current="after.png", before="before.png")
    result = call(**args, boxes=[dict(name="go", x=90, y=0, width=48, height=12)])
    assert result["changed_pixels"] == 200 and result["ssim_luma"] < 1
    assert result["layout_issues"] == [{"kind": "clipped", "name": "go"}]
    assert call(action="review", current="after.png", before="after.png")["ssim_luma"] == 1
    img.resize((64, 64)).save(tmp_path / "after.png")
    assert not call(**args)["ok"]
    assert not call(action="review", current="../hidden.png")["ok"]


def test_memory_freeze_correct_and_restore(unpack, tmp_path):
    _, call = unpack("agentmemory")
    assert call(action="demo")["pinned"][0]["revision"] == 1
    assert not list(tmp_path.glob("*.sqlite3"))
    entry = dict(project="p1", key="jump")
    v1 = dict(**entry, action="save", text="跳跃 450", source="A", expected_revision=0)
    assert not call(**v1)["ok"]
    assert call(**v1, confirmed=True)["revision"] == 1
    snap = call(project="p1", action="freeze")["snapshot"]
    assert call(**entry, action="save", expected_revision=1, confirmed=True, text="跳跃 500", source="B")["revision"] == 2
    assert not call(**v1, confirmed=True)["ok"]
    assert call(project="p1", action="search", query="跳跃", snapshot=snap)["hits"][0]["source"] == "A"
    assert call(project="p1", action="search", query="跳跃")["hits"][0]["source"] == "B"
    assert not call(project="p2", action="search", snapshot=snap)["ok"]
    assert not call(project="p2", action="search")["hits"]
    assert call(**entry, action="retire", confirmed=True, expected_revision=2)["revision"] == 3
    assert not call(project="p1", action="search")["hits"]
    assert call(**entry, action="restore", expected_revision=3, restore_revision=1, confirmed=True)["revision"] == 4
    assert [r["source"] for r in call(**entry, action="history")["history"]] == ["A", "B", "B", "A"]
