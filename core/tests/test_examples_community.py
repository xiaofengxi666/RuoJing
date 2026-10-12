import io
import zipfile

import pytest


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as client:
        yield client


def test_examples_list_without_store_internals(creator):
    examples = creator.get("/api/examples").json()
    assert {e["id"] for e in examples} == {"meteor-dodge", "neon-breakout", "memory-match"}
    for example in examples:
        assert example["price_cents"] > 0 and example["name"] and example["accent"].startswith("#")
        assert "product" not in example


@pytest.mark.parametrize("example_id", ["meteor-dodge", "neon-breakout", "memory-match"])
def test_remix_creates_playable_project_with_trial_store_and_history(creator, example_id):
    project = creator.post(f"/api/examples/{example_id}/remix").json()
    pid = project["id"]
    assert project["engine"] == "web" and project["example_id"] == example_id
    assert project["preview_url"] == f"/play/{pid}/index.html"

    storage = creator.app.state.services.storage
    game = storage.game_dir(pid)
    assert (game / "src" / "main.js").is_file()
    assert "TRIAL = false" in (game / "src" / "config.js").read_text("utf-8")
    assert "TRIAL = true" in (game / "trial" / "src" / "config.js").read_text("utf-8")
    assert not (game / "trial" / "trial").exists()

    commerce = creator.get(f"/api/projects/{pid}/commerce").json()
    assert commerce["product"]["id"] == pid and commerce["trial"] is True and commerce["issues"] == []
    archive = zipfile.ZipFile(io.BytesIO(creator.get(f"/api/projects/{pid}/commerce/download").content))
    names = set(archive.namelist())
    assert {"game/full/index.html", "game/trial/index.html", "game/trial/src/config.js"} <= names

    versions = storage.history.list(pid)
    assert len(versions) == 1 and versions[0]["kind"] == "example"


def test_remix_twice_gives_independent_projects(creator):
    first = creator.post("/api/examples/memory-match/remix").json()["id"]
    second = creator.post("/api/examples/memory-match/remix").json()["id"]
    assert first != second
    storage = creator.app.state.services.storage
    storage.write_game_file(first, "src/config.js", "export const TRIAL = false // edited\n")
    assert "edited" not in (storage.game_dir(second) / "src" / "config.js").read_text("utf-8")


def test_unknown_example_is_404(creator):
    # Ids are looked up among the example directories, never joined onto a path.
    from ruojing.examples_api import _example_dirs
    assert set(_example_dirs()) == {"meteor-dodge", "neon-breakout", "memory-match"}
    for example_id in ("missing", "__pycache__", "%2E%2E"):
        assert creator.post(f"/api/examples/{example_id}/remix").status_code == 404
    assert creator.app.state.services.storage.list_projects() == []


def test_community_publish_browse_and_store_status(creator):
    pid = creator.post("/api/examples/neon-breakout/remix").json()["id"]
    assert creator.get("/api/community/posts").json() == []

    body = {"title": "我的打砖块", "description": "三关霓虹砖墙", "project_id": pid, "tags": ["街机", " 街机 ", ""]}
    post = creator.post("/api/community/posts", json=body).json()
    assert post["tags"] == ["街机"] and post["author"] == "本机创作者"
    assert post["store_ready"] is True and post["price_cents"] == 600 and post["playable"] is True

    # Republishing the same project updates its post rather than duplicating it.
    again = creator.post("/api/community/posts", json=dict(body, title="新标题")).json()
    assert again["id"] == post["id"] and again["title"] == "新标题"
    assert len(creator.get("/api/community/posts").json()) == 1
    assert creator.get("/api/community/posts", params={"tag": "益智"}).json() == []

    assert creator.get(f"/api/community/posts/{post['id']}").json()["views"] == 1
    assert creator.post(f"/api/community/posts/{post['id']}/like").json() == {"likes": 1, "liked": True}
    assert creator.post(f"/api/community/posts/{post['id']}/like").json() == {"likes": 0, "liked": False}

    comment = creator.post(f"/api/community/posts/{post['id']}/comments", json={"content": " 好玩 "}).json()
    assert comment["content"] == "好玩"
    assert creator.post(f"/api/community/posts/{post['id']}/comments", json={"content": " "}).status_code == 422
    assert [c["id"] for c in creator.get(f"/api/community/posts/{post['id']}/comments").json()] == [comment["id"]]
    assert creator.get("/api/community/posts").json()[0]["comments"] == 1

    # Price edits show up live; a deleted project leaves the post but marks it unavailable.
    product = creator.get(f"/api/projects/{pid}/commerce").json()["product"]
    fields = {k: v for k, v in product.items() if k != "id"}
    creator.put(f"/api/projects/{pid}/commerce", json=dict(fields, price_cents=990))
    assert creator.get("/api/community/posts").json()[0]["price_cents"] == 990
    creator.app.state.services.storage.delete_project(pid)
    gone = creator.get("/api/community/posts").json()[0]
    assert gone["project_available"] is False and gone["store_ready"] is False

    assert creator.delete(f"/api/community/posts/{post['id']}").status_code == 204
    assert creator.get(f"/api/community/posts/{post['id']}").status_code == 404
    assert creator.get(f"/api/community/posts/{post['id']}/comments").status_code == 404


def test_community_rejects_unknown_project_and_invalid_input(creator):
    assert creator.post("/api/community/posts", json={"title": "x", "description": "y", "project_id": "prj_missing"}).status_code == 404
    pid = creator.post("/api/projects", json={"name": "空项目", "engine": "web", "dimension": "2d"}).json()["id"]
    assert creator.post("/api/community/posts", json={"title": "", "description": "y", "project_id": pid}).status_code == 422
    assert creator.post("/api/community/posts", json={"title": "x", "description": "y", "project_id": pid,
                                                      "tags": ["长" * 21]}).status_code == 422
    post = creator.post("/api/community/posts", json={"title": "x", "description": "y", "project_id": pid}).json()
    # No product saved yet, so the store is not ready even though the game is playable.
    assert post["price_cents"] is None and post["store_ready"] is False
