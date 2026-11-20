"""The corpus verifier must not turn missing observations or stale reports into passes."""
import importlib.util
from pathlib import Path
import struct

import pytest

spec = importlib.util.spec_from_file_location("dsl_model_compatibility", Path(__file__).resolve().parents[1] / "scripts/verify_dsl_model_compatibility.py")
corpus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(corpus)


def test_glb_reader_rejects_truncation_and_reads_padded_document(tmp_path):
    path = tmp_path / "model.glb"
    document = b'{"asset":{"version":"2.0"}}  '
    document += b" " * (-len(document) % 4)
    data = struct.pack("<4sIIII", b"glTF", 2, 20 + len(document), len(document), 0x4E4F534A) + document
    path.write_bytes(data)
    assert corpus.document(path)["asset"]["version"] == "2.0"
    path.write_bytes(data[:-1])
    with pytest.raises(ValueError, match="length"):
        corpus.document(path)


def test_dependencies_decode_local_uris_and_refuse_remote_models():
    assert list(corpus.dependencies(dict(buffers=[dict(uri="data:application/octet-stream;base64,AA=="), dict(uri="a%20b.bin")], images=[dict(uri="textures/t.png")]))) == ["a b.bin", "textures/t.png"]
    with pytest.raises(ValueError, match="Remote"):
        list(corpus.dependencies(dict(images=[dict(uri="https://example.com/t.png")])))


def test_features_preserve_complex_and_unnamed_animation_metadata():
    features = corpus.features(dict(skins=[dict(joints=list(range(41)))], animations=[dict(name="待机 / Idle", channels=[dict(target=dict(path="rotation"))]), dict(channels=[])], meshes=[dict(primitives=[dict(targets=[{}, {}])])]))
    assert features["skins"] == [41]
    assert features["clips"] == ["待机 / Idle", None]
    assert features["morph_targets"] == 2


def test_one_models_error_does_not_invalidate_other_models():
    errors, global_errors, case_errors = corpus.attribute_runtime_errors("\n".join([
        "LogTemp: Display: [rj] corpus begin: Case000", "LogTemp: Display: [rj] corpus case: Case000 ok=1",
        "LogTemp: Display: [rj] corpus begin: Case001", "LogStaticMesh: Error: Bad MeshDescription",
        "LogTemp: Display: [rj] corpus case: Case001 ok=0",
    ]))
    assert len(errors) == 1 and not global_errors
    assert list(case_errors) == ["Case001"]
    assert corpus.attribute_runtime_errors("LogInit: Error: startup failed")[1]


def test_summary_ignores_backup_reports_and_keeps_source_errors_separate(tmp_path):
    cases = [dict(id=f"Case{i:03}", prepared=True, asset=dict(source=f"Content/Imported/{i}.glb"), features=dict(clips=[None] if i == 0 else [])) for i in range(3)]
    corpus.save(tmp_path / "corpus.json", dict(catalogue_models=3, upstream={}, cases=cases))
    corpus.save(tmp_path / "imports/batch-000.json", dict(result=dict(ok=False), report=dict(assets=[dict(source=cases[0]["asset"]["source"], status="imported"), dict(source=cases[1]["asset"]["source"], status="failed", error="ambiguous")])) )
    corpus.save(tmp_path / "imports/batch-000.previous.json", dict(result=dict(ok=False), report=dict(assets=[dict(source=cases[0]["asset"]["source"], status="failed")])) )
    corpus.save(tmp_path / "game/export/unreal/Saved/RuoJing/model-compat-runtime.json", dict(complete=False, cases=[dict(id="Case000", ok=True)]))
    corpus.save(tmp_path / "source-validation.json", dict(version="test", cases=[dict(id="Case000", errors=2)]))
    report = corpus.summarise(tmp_path)
    assert report["counts"] == dict(runtime_passed=1, import_failed=1, unverified=1)
    assert len(report["batches"]) == 1
    assert report["cases"][0]["source_validation"]["errors"] == 2
    assert report["cases"][0]["delivery_gaps"]
    assert not report["runtime_complete"]
