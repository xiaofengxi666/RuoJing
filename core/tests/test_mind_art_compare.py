import asyncio
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from conftest import reply
from ruojing.runtime.scene_polish import drawing_prompt
from ruojing.runtime.mind_art_compare import prefer_candidate, verified_pairs
from ruojing.runtime.tools import ToolContext
from ruojing.visual import read_image


def paired(services, second=None):
    votes = iter([dict(mobile="B", desktop="tie"), second or dict(mobile="A", desktop="tie")])
    service = services(lambda *_: reply(json.dumps(next(votes))))
    service.settings.update({"llm": {"vision_model": "gpt-4o"}})
    store = service.storage
    pid = store.create_project("小岛", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<main>小岛</main>")

    def route(name, device, color):
        identity = "private_" + name + device
        path = store.project_dir(pid) / "runtime" / "playtests" / identity / "frame-01.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (390, 844) if device == "mobile" else (1440, 900), color).save(path)
        shot = dict(file=path.name, state={"phase": "playing", "score": 5}, step_index=0, **read_image(path)[1])
        scenario = dict(name="测试", seed=123, device=device, steps=[dict(action="key", key="Space", purpose="core")])
        return dict(id=identity, ok=True, device=device, scenario=scenario, screenshots=[shot],
                    visual_review=dict(rubric_frames=[path.name]))

    before = [route("first", "mobile", "red"), route("first", "desktop", "green")]
    after = [route("last", "desktop", "yellow"), route("last", "mobile", "blue")]
    ctx = ToolContext(service, pid, role="web_engineer")
    diag = dict(candidate=store.game_revision(pid), target=dict(device="mobile", frame="frame-01.png"))
    agent = SimpleNamespace(result=SimpleNamespace(usage=dict(prompt_tokens=0, completion_tokens=0)),
                            _has_steering=lambda **kw: False)
    return agent, ctx, before, after, diag


@pytest.mark.parametrize("second,accepted", [
    (dict(mobile="A", desktop="tie"), True),
    (dict(mobile="B", desktop="tie"), False),  # picks B irrespective of order
    (dict(mobile="A", desktop="B"), False),
    (dict(mobile="A", desktop="unclear"), False),
    (dict(mobile="tie", desktop="A"), False),
])
def test_anonymous_pair_reverses_only_pixels_and_charges_both_requests(services, second, accepted):
    agent, ctx, before, after, diag = paired(services, second)
    assert asyncio.run(prefer_candidate(agent, ctx, before, after, diag)) is accepted
    requests = ctx.services.model.requests
    assert len(requests) == 2 and all(r["model"] == "gpt-4o" and not r["tools"] for r in requests)
    content = [r["messages"][0]["content"] for r in requests]
    assert all(len(r["messages"]) == 1 for r in requests)
    assert [p.get("text") for p in content[0]] == [p.get("text") for p in content[1]]
    images = [[part["image_url"]["url"] for part in row if "image_url" in part] for row in content]
    assert len(set(images[0])) == 4
    assert images[1] == [images[0][i] for i in (1, 0, 3, 2)]
    assert all("private_" not in str(row) and ctx.project_id not in str(row) for row in content)
    assert "base64" not in str(diag) and len(diag["blind_review"]["votes"]) == 2
    assert diag["blind_review"]["usage"] == agent.result.usage == dict(prompt_tokens=20, completion_tokens=10)


@pytest.mark.parametrize("mutation", ["seed", "state", "sha256", "sequence", "step_index", "width", "missing"])
def test_reject_missing_mismatched_or_tampered_frames_before_model_request(services, mutation):
    _, ctx, before, after, diag = paired(services)
    if mutation == "seed":
        after[1]["scenario"]["seed"] += 1
    elif mutation == "missing":
        after.pop()
    else:
        after[1]["screenshots"][0][mutation] = {"state": {"phase": "playing", "score": 0},
            "sha256": "0" * 64, "sequence": [0], "step_index": 1, "width": 3900}[mutation]
    with pytest.raises(ValueError):
        verified_pairs(ctx.services.storage, ctx.project_id, before, after, diag["target"])
    assert not ctx.services.model.requests


@pytest.mark.parametrize("filename,owned,expected", [
    ("meadow", True, True), ("rules", True, False), ("meadow", False, False), ("../helpers", True, False),
])
def test_polish_follows_only_owned_local_paint_import(services, filename, owned, expected):
    _, ctx, before, _, diag = paired(services)
    store, pid = ctx.services.storage, ctx.project_id
    script = f"import {{paint}} from './{filename}.js';\npaint(canvas);"
    store.write_game_file(pid, "src/main.js", script)
    store.write_game_file(pid, "style.css", "body { margin: 0 }")
    path = f"src/{filename}.js"
    if "/" not in filename:
        store.write_game_file(pid, path, "export function paint(c) { c.fillRect(0,0,15,15) }")
    ctx.state.update(game_production=dict(game_mind=True), file_revisions={},
                     file_changes=[{"path": path, "size": 45}] if owned else [])
    reads = []

    async def call(action, suffix, path, limit):
        assert action == "read_file"
        reads.append(path)
        ctx.state["file_revisions"][store.game_file_key(pid, path)] = store.game_file_digest(pid, path)[0]

    prompt, sources = asyncio.run(drawing_prompt(ctx, call, ["src/main.js", "style.css"], diag["target"], before))
    assert (path in reads) == (path in sources) == ("c.fillRect" in prompt) == expected
