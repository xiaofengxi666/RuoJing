import asyncio
import hashlib
import json
import struct

import pytest

from ruojing.modeling.gltf import JSON_CHUNK, write_glb
from ruojing.modeling.validation import audit_glb


def asset_file(tmp_path, document=None, binary=None):
    path = tmp_path / "asset.glb"
    path.write_bytes(write_glb({"asset": {"version": "2.0"}, **(document or {})}, binary))
    return path


def test_embedded_and_data_uri_assets_are_self_contained(tmp_path):
    path = asset_file(tmp_path, {"buffers": [{"byteLength": 4}],
        "images": [{"bufferView": 0}, {"uri": "data:image/png;base64,AA=="}]}, b"test")
    report = audit_glb(path)
    assert report["external_assets"] == 0 and report["external_asset_uris"] == []
    assert report["checks"]["external_assets"]["status"] == "passed"
    assert report["asset_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert not report["errors"] and not report["warnings"]


def test_external_resources_are_counted_without_opening_or_fetching_them(tmp_path):
    path = asset_file(tmp_path, {"buffers": [{"uri": "../missing.bin", "byteLength": 8}],
        "images": [{"uri": "https://invalid.example/texture.png"}, {"uri": "../missing.bin"}]})
    report = audit_glb(path)
    assert report["external_assets"] == 2
    assert report["external_asset_uris"] == ["../missing.bin", "https://invalid.example/texture.png"]
    assert report["checks"]["external_assets"]["status"] == "failed"
    assert report["errors"][0]["kind"] == "external_assets"


@pytest.mark.parametrize("document", [
    {"extensionsUsed": ["VENDOR_unknown"]},
    {"nodes": [{"extensions": {"VENDOR_unknown": {"url": "hidden.bin"}}}]},
])
def test_unverified_extensions_cannot_claim_zero_external_dependencies(tmp_path, document):
    report = audit_glb(asset_file(tmp_path, document))
    assert report["external_assets"] is None
    assert report["unverified_extensions"] == ["VENDOR_unknown"]
    assert report["checks"]["external_assets"]["status"] == "unknown"
    assert report["warnings"][0]["kind"] == "extension_dependencies"


def test_known_external_references_still_fail_when_extension_coverage_is_unknown(tmp_path):
    report = audit_glb(asset_file(tmp_path, {"images": [{"uri": "texture.png"}],
                                            "extensionsRequired": ["VENDOR_unknown"]}))
    assert report["external_assets"] is None
    assert report["checks"]["external_assets"]["detected_count"] == 1
    assert report["checks"]["external_assets"]["status"] == "failed"


@pytest.mark.parametrize("document", [
    {"buffers": None}, {"images": [7]}, {"images": [{"uri": None}]},
    {"images": [{"uri": " "}]}, {"extensionsUsed": "invalid"}, {"extensions": []},
])
def test_malformed_dependency_fields_produce_unknown_not_zero(tmp_path, document):
    report = audit_glb(asset_file(tmp_path, document))
    assert report["external_assets"] is None
    assert report["checks"]["external_assets"]["status"] == "unknown"
    assert report["errors"][0]["kind"] == "dependency_scan"


@pytest.mark.parametrize("damage", ["truncated", "version", "oversized_chunk", "bad_json", "duplicate_json"])
def test_invalid_glb_containers_do_not_pass_checks(tmp_path, damage):
    path = asset_file(tmp_path)
    data = bytearray(path.read_bytes())
    if damage == "truncated":
        data = data[:-1]
    elif damage == "version":
        struct.pack_into("<I", data, 4, 1)
    elif damage == "oversized_chunk":
        struct.pack_into("<I", data, 12, len(data) * 4)
    elif damage == "bad_json":
        data[20] = 0
    else:
        data += struct.pack("<II", 4, JSON_CHUNK) + b"{}  "
        struct.pack_into("<I", data, 8, len(data))
    path.write_bytes(data)
    report = audit_glb(path)
    assert report["checks"]["glb_container"]["status"] == "failed"
    assert report["external_assets"] is None
    assert report["checks"]["external_assets"]["status"] == "unknown"
    assert report["errors"]


def test_missing_file_is_recorded_without_inventing_hash_or_dependency_count(tmp_path):
    report = audit_glb(tmp_path / "absent.glb")
    assert report["asset_sha256"] is None and report["external_assets"] is None
    assert report["checks"]["glb_container"]["status"] == "failed"


def test_partial_scan_preserves_known_external_references(tmp_path):
    report = audit_glb(asset_file(tmp_path, {"buffers": [{"uri": "external.bin"}], "images": None}))
    assert report["external_assets"] is None
    assert report["external_asset_uris"] == ["external.bin"]
    assert report["checks"]["external_assets"]["status"] == "failed"
    assert report["checks"]["external_assets"]["detected_count"] == 1


@pytest.mark.parametrize("blender_status", ["unavailable", "failed", "no_stats"])
def test_generated_reports_separate_unexecuted_failed_and_unknown_checks(services, monkeypatch, blender_status):
    from ruojing.modeling.blender import BlenderError
    from ruojing.providers.model3d import GeneratedModel, Tripo

    svc = services(lambda *_: None)
    pid = svc.storage.create_project("校验状态", "web", "3d")["id"]
    svc.settings.update({"model3d": {"tripo": {"api_key": "fixture-only"}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: None if blender_status == "unavailable" else "fixture")
    calls = []

    async def generate(self, **kwargs):
        return GeneratedModel(write_glb({"asset": {"version": "2.0"}}, None))

    async def render(operation, **kwargs):
        calls.append(operation)
        if blender_status == "failed":
            raise BlenderError("受控检查失败")
        return {}

    monkeypatch.setattr(Tripo, "generate", generate)
    monkeypatch.setattr(svc.blender, "call", render)
    asset = asyncio.run(svc.generate_model(pid, prompt="fixture", provider="tripo"))
    report_path = svc.storage.project_dir(pid) / asset["meta"]["validation_report"]["path"]
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["schema"] == 2
    assert report["seed"] is None and report["seed_status"] == "not_exposed"
    expected = {"unavailable": "not_run", "failed": "failed", "no_stats": "unknown"}[blender_status]
    assert report["checks"]["inspect"]["status"] == expected
    assert report["checks"]["preview"]["status"] == ("failed" if blender_status == "no_stats" else "not_run")
    assert report["checks"]["external_assets"]["status"] == "passed"
    assert bool(report["errors"]) == (blender_status == "failed")
    assert report["warnings"]
    if blender_status == "unavailable":
        assert calls == []
