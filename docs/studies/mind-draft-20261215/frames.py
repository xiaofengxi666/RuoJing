"""Reproduce the first two-device result using archived PNGs, without a provider call."""
import base64
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import LIVE, CHECK, replay
from ruojing.runtime.mind_draft import share_preview_slots
from ruojing.runtime.native_images import attach_native_images, retire_native_images
from ruojing.runtime.playtest_images import mind_frames


def main():
    target = CHECK / "frame-replay"
    g = replay.read(LIVE / "generation.json")
    run = replay.read(LIVE / g["run_file"])
    previews = run["tasks"][0]["diagnostics"]["mind_draft"]["previews"][:2]
    assert previews[0]["revision"] == previews[1]["revision"]
    assert [row["device"] for row in previews] == ["desktop", "mobile"]
    calls = replay.read(LIVE / "calls.json")
    assert calls[4]["actions"] == ["play_game", "play_game"]
    storage = SimpleNamespace(project_dir=lambda _: target)
    history, expected = [dict(role="assistant")], []
    for row in previews:
        relative = Path("runtime/playtests") / row["id"]
        path = (LIVE / g["game"]).parent / relative
        report = replay.read(path / "report.json")
        assert report["revision"] == row["revision"] and report["device"] == row["device"]
        assert report["ok"] and report["evidence_scope"] == "choice_preview"
        (target / relative).mkdir(exist_ok=True, parents=True)
        for frame in report["screenshots"]:
            source = path / frame["file"]
            assert source.resolve().parent == path.resolve() and replay.sha(source) == frame["sha256"]
            shutil.copyfile(source, target / relative / source.name)
            i = frame["step_index"]
            if i >= 0 and report["scenario"]["steps"][i]["capture"]:
                expected.append(dict(device=row["device"], step=i, sha256=frame["sha256"]))
        frames = mind_frames(storage, "local", report, draft=True)
        history.append(dict(role="tool", content="play_game", _images=frames, _tool_receipt=dict(tool_name="play_game")))
        share_preview_slots(history)
        retire_native_images(history)
    wire = attach_native_images(history, storage, "local", enabled=True)
    sent = [sha256(base64.b64decode(p["image_url"]["url"].split(",")[1])).hexdigest()
            for m in wire if isinstance(m.get("content"), list) for p in m["content"] if p["type"] == "image_url"]
    assert len(sent) == 4 and sent == [item["sha256"] for item in expected]
    assert attach_native_images(history, storage, "local", enabled=False)[-1]["role"] == "tool"
    recorded = calls[5]["images"]
    assert len(recorded) == 4 and all(im["width"] == 390 for im in recorded)
    replay.save(CHECK / "frames.json", dict(recorded_request_6=recorded, local_only=expected))
    print("actual", [x["width"] for x in recorded], "offline", [(x["device"], x["step"]) for x in expected])


if __name__ == "__main__":
    main()
