import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest

from ruojing import game_wiki as wiki


OLD = "a" * 40
NEW = "b" * 40


@pytest.fixture
def atomgit(monkeypatch):
    state = {"revision": OLD, "offline": False, "requests": [], "before_manifest": None}

    def respond(request):
        path = request.url.path
        revision = request.url.params.get("ref")
        state["requests"].append((path, revision))
        if state["offline"]:
            return httpx.Response(503)
        if path.endswith("/branches/main"):
            return httpx.Response(200, json={"commit": {"id": state["revision"]}})
        name = path.split("/contents/")[1]
        if name == "search/unity/manifest.json" and state["before_manifest"]:
            state["before_manifest"]()
        files = {
            "search/index.json": [{"title": "Player", "topic": "movement", "excerpt": revision,
                                   "url": "https://docs.godotengine.org/en/stable/classes/class_node.html"}],
            "search/unity/manifest.json": ["search/unity/1.json"],
            "search/unity/1.json": [{"title": "Player", "topic": "movement", "excerpt": revision,
                                     "path": "engines/unity/player.md"}],
        }
        raw = json.dumps(files[name]).encode()
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        return httpx.Response(200, json={"type": "file", "path": name, "encoding": "base64",
                                         "sha": blob, "content": base64.b64encode(raw).decode()})

    monkeypatch.setattr(wiki, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(wiki, "_head", ("", 0.0))
    wiki._index.cache_clear()
    wiki._task_index.cache_clear()
    yield state
    wiki._index.cache_clear()
    wiki._task_index.cache_clear()


def test_queries_keep_original_commit_even_when_loaded_after_branch_moves(atomgit):
    frozen = wiki.resolve_revision()
    atomgit["revision"] = NEW
    assert wiki.resolve_revision() == NEW
    current = wiki.search("Player", revision=NEW)
    original = wiki.search("Player", revision=frozen)
    assert current["results"][0]["excerpt"] == NEW
    assert original["results"][0] == {
        "title": "Player", "excerpt": OLD, "url": "https://docs.godotengine.org/en/4.7/classes/class_node.html",
        "index_url": f"{wiki.WIKI_URL}/blob/{OLD}/search/index.json",
    }
    assert original["version"] == "4.7"
    assert [ref for path, ref in atomgit["requests"]] == [None, None, NEW, OLD]


def test_cached_index_survives_failed_head_lookup_without_substituting_another_commit(atomgit, monkeypatch):
    original = wiki.search("Player")
    assert wiki.search("Player") == original
    assert len(atomgit["requests"]) == 2
    atomgit["offline"] = True
    assert wiki.search("Player", revision=OLD) == original
    assert len(atomgit["requests"]) == 2
    monkeypatch.setattr(wiki, "HEAD_CACHE_SECONDS", 0)
    assert wiki.search("Player") == original
    assert atomgit["requests"][-1][0].endswith("/branches/main")
    with pytest.raises(RuntimeError):
        wiki.search("Player", revision=NEW)
    assert atomgit["requests"][-1][1] == NEW


def test_task_can_resume_from_verified_disk_index_without_network(atomgit, tmp_path):
    cache = tmp_path / "game-wiki"
    hits = wiki.search("Player", revision=OLD, cache_dir=cache)
    wiki._index.cache_clear()
    wiki._task_index.cache_clear()
    atomgit["offline"] = True
    atomgit["requests"].clear()
    assert wiki.search("Player", revision=OLD, cache_dir=cache) == hits
    assert not atomgit["requests"]
    with pytest.raises(RuntimeError):
        wiki.search("Player", revision=NEW, cache_dir=cache)
    path = cache / OLD / "godot" / "4.7.cache"
    path.write_bytes(path.read_bytes()[:-4])
    wiki._index.cache_clear()
    wiki._task_index.cache_clear()
    with pytest.raises(RuntimeError):
        wiki.search("Player", revision=OLD, cache_dir=cache)
    atomgit["offline"] = False
    assert wiki.search("Player", revision=OLD, cache_dir=cache) == hits


def test_cached_godot_query_finishes_during_unity_download(atomgit):
    expected = wiki.search("Player", revision=OLD)
    started, release = Event(), Event()

    def wait_for_release():
        started.set()
        assert release.wait(5)

    atomgit["before_manifest"] = wait_for_release
    with ThreadPoolExecutor(2) as workers:
        unity = workers.submit(wiki.search, "Player", "unity", revision=OLD)
        try:
            assert started.wait(2)
            godot = workers.submit(wiki.search, "Player", revision=OLD)
            assert godot.result(timeout=2) == expected
        finally:
            release.set()
        assert unity.result(timeout=2)["results"][0]["url"] == f"{wiki.WIKI_URL}/blob/{OLD}/engines/unity/player.md"


@pytest.mark.parametrize(("platform", "version", "original", "pinned"), [
    ("godot", "3.6", "docs.godotengine.org/zh-cn/latest/a.html#t", "docs.godotengine.org/zh-cn/3.6/a.html#t"),
    ("blender", "4.5", "docs.blender.org/manual/en/latest/a.html", "docs.blender.org/manual/en/4.5/a.html"),
    ("blender", "5.3", "docs.blender.org/api/current/a.html", "docs.blender.org/api/5.3/a.html"),
    ("unity", "6000.3", "docs.unity3d.com/Manual/a.html", "docs.unity3d.com/6000.3/Documentation/Manual/a.html"),
    ("unity", "6000.3", "docs.unity3d.com/6000.0/Documentation/Manual/a.html", "docs.unity3d.com/6000.0/Documentation/Manual/a.html"),
    ("cocos", "3.8", "docs.cocos.com/creator/manual/en/a.html", "docs.cocos.com/creator/3.8/manual/en/a.html"),
    ("unreal", "5.6", "dev.epicgames.com/documentation/en-us/unreal-engine/a?lang=en#b",
     "dev.epicgames.com/documentation/en-us/unreal-engine/a?lang=en&application_version=5.6#b"),
])
def test_publisher_release_urls(platform, version, original, pinned):
    assert wiki._official_url("https://" + original, platform, version) == "https://" + pinned
