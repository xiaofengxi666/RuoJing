import io
import json
import shutil
import zipfile
from urllib.request import urlopen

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
    assert {e["id"] for e in examples} == {"tile-stack", "fog-tide", "merge-drop"}
    for example in examples:
        assert example["price_cents"] > 0 and example["name"] and example["accent"].startswith("#")
        assert "product" not in example


@pytest.mark.parametrize("example_id", ["tile-stack", "fog-tide", "merge-drop"])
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
    assert not versions[0]["accepted"] and storage.list_runs(pid) == []
    regression = storage.baselines.regression_status(pid)
    assert regression["report"] is None
    assert {row["scenario"]["device"] for row in regression["items"]} == {"desktop", "mobile"}
    for row in regression["items"]:
        assert row["source"] == "example" and row["evidence_id"] is None
        assert row["version_id"] == versions[0]["id"] and row["source_revision"] == regression["current_revision"]


def test_legacy_neon_copy_still_offers_both_routes(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("旧版副本", "web", "2d")["id"]
    store.update_project(pid, example_id="neon-breakout")
    rows = store.baselines.regression_items(pid)
    assert {row["id"] for row in rows} == {"neon-breakout-desktop", "neon-breakout-mobile"}


@pytest.mark.parametrize("relative,endpoint", [
    ("cover.webp", "cover"), ("game/src/main.js", "remix"), ("playtests/mobile.json", "remix"),
])
def test_bundled_file_tampering_is_rejected(creator, tmp_path, monkeypatch, relative, endpoint):
    from ruojing import examples_api
    example = "tile-stack"
    bundle = tmp_path / "bundled" / example
    shutil.copytree(examples_api.EXAMPLES / example, bundle)
    monkeypatch.setattr(examples_api, "EXAMPLES", bundle.parent)
    target = bundle / relative
    data = target.read_bytes()
    target.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    request = creator.get if endpoint == "cover" else creator.post
    assert request(f"/api/examples/{example}/{endpoint}").status_code == 422
    assert creator.get("/api/projects").json() == []


def test_remix_twice_gives_independent_projects(creator):
    first = creator.post("/api/examples/tile-stack/remix").json()["id"]
    second = creator.post("/api/examples/tile-stack/remix").json()["id"]
    assert first != second
    storage = creator.app.state.services.storage
    storage.write_game_file(first, "src/config.js", "export const TRIAL = false // edited\n")
    assert "edited" not in (storage.game_dir(second) / "src" / "config.js").read_text("utf-8")


def test_breakout_tuning_preview_save_undo_and_stale_revision(creator):
    from ruojing.example_tuning import MAIN, speed_value

    store = creator.app.state.services.storage
    pid = store.create_project("霓虹打砖块副本", "web", "2d")["id"]
    store.update_project(pid, example_id="neon-breakout")
    rules = ("function launch(game) {\n  const { ball } = game\n  if (!ball.stuck || game.phase !== 'playing') return\n"
             "  const speed = 360 + game.level * 50\n  ball.vy = -speed\n}\n")
    for prefix in ("", "trial/"):
        store.write_game_file(pid, prefix + "index.html", '<script type="module" src="src/rules.js"></script>')
        store.write_game_file(pid, prefix + MAIN, rules)
    endpoint = f"/api/projects/{pid}/example-tuning"
    initial = creator.get(endpoint).json()
    assert initial["speed"] == 410 and initial["undo_speed"] is None
    original = store.read_game_bytes_snapshot(pid, MAIN)[0]
    versions = len(store.history.list(pid))
    assert creator.put(endpoint, json={"speed": 701, "expected_revision": initial["current_revision"]}).status_code == 422
    body = {"speed": 328, "expected_revision": initial["current_revision"]}
    draft = creator.post(endpoint + "/preview", json=body)
    assert draft.status_code == 200, draft.text
    with urlopen(draft.json()["url"].removesuffix("index.html") + MAIN, timeout=5) as response:
        assert speed_value(response.read()) == 328
    assert store.read_game_bytes_snapshot(pid, MAIN)[0] == original
    assert store.game_revision(pid) == initial["current_revision"]
    assert len(store.history.list(pid)) == versions

    saved = creator.put(endpoint, json=body)
    assert saved.status_code == 200, saved.text
    state = saved.json()
    assert state["speed"] == 328 and state["undo_speed"] == 410
    assert state["current_revision"] != initial["current_revision"]
    assert creator.get(endpoint).json() == state
    for path in (MAIN, f"trial/{MAIN}"):
        assert speed_value(store.read_game_bytes_snapshot(pid, path)[0]) == 328
    assert creator.put(endpoint, json=body).status_code == 409

    restored = creator.post(endpoint + "/undo", json={"expected_revision": state["current_revision"]})
    assert restored.status_code == 200, restored.text
    assert restored.json() == initial
    assert store.read_game_bytes_snapshot(pid, MAIN)[0] == original
    assert {"example_tuning", "example_tuning_undo"} <= {version["kind"] for version in store.history.list(pid)}

    store.write_game_file(pid, f"trial/{MAIN}", original.decode("utf-8").replace("const speed = 360", "const speed = 410"))
    assert creator.get(endpoint).status_code == 409


def test_old_breakout_copies_keep_their_editable_launch_speed(creator):
    from ruojing.example_tuning import LEGACY_MAIN, speed_value

    store = creator.app.state.services.storage
    pid = store.create_project("旧打砖块", "web", "2d")["id"]
    store.update_project(pid, example_id="neon-breakout")
    legacy = ("function launch() {\n  const { ball } = game\n  if (!ball.stuck || game.phase !== 'playing') return\n"
              "  const speed = 360 + game.level * 50\n  ball.vy = -speed\n}\n")
    for prefix in ("", "trial/"):
        store.write_game_file(pid, prefix + "index.html", '<script src="src/main.js"></script>')
        store.write_game_file(pid, prefix + LEGACY_MAIN, legacy)
    url = f"/api/projects/{pid}/example-tuning"
    body = {"speed": 300, "expected_revision": store.game_revision(pid)}
    preview = creator.post(url + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    with urlopen(preview.json()["url"].removesuffix("index.html") + LEGACY_MAIN, timeout=5) as response:
        assert speed_value(response.read()) == 300
    saved = creator.put(url, json=body)
    assert saved.status_code == 200 and saved.json()["undo_speed"] == 410
    restored = creator.post(url + "/undo", json={"expected_revision": saved.json()["current_revision"]})
    assert restored.status_code == 200 and restored.json()["speed"] == 410


def test_fixed_release_public_confirmation_is_bound_to_its_https_url(creator, monkeypatch):
    monkeypatch.delenv("RUOJING_COMMUNITY_PUBLIC_URL", raising=False)
    pid = creator.post("/api/examples/fog-tide/remix").json()["id"]
    store = creator.app.state.services.storage
    post = creator.post("/api/community/posts", json={"title": "固定版本", "description": "试玩", "project_id": pid}).json()
    endpoint = f"/api/community/posts/{post['id']}"
    body = {"scope": "trial", "expected_revision": store.game_revision(pid), "public_content_confirmed": True}
    first = creator.post(endpoint + "/releases", json=body).json()["latest_release"]
    confirmation = f"{endpoint}/releases/{first['id']}/confirm-public-play"
    assert first["share_access"] == "local"
    assert creator.post(confirmation, json={"expected_url": first["url"], "public_play_confirmed": True}).status_code == 409

    monkeypatch.setenv("RUOJING_COMMUNITY_PUBLIC_URL", "https://games.example.org")
    first = creator.get(endpoint).json()["latest_release"]
    assert first["share_access"] == "pending"
    assert creator.post(confirmation, json={"expected_url": first["url"], "public_play_confirmed": False}).status_code == 422
    assert creator.post(confirmation, json={"expected_url": "https://old.example.org/", "public_play_confirmed": True}).status_code == 409
    response = creator.post(confirmation, json={"expected_url": first["url"], "public_play_confirmed": True})
    assert response.status_code == 200, response.text
    verified = response.json()["latest_release"]
    assert verified["share_access"] == "verified" and verified["public_verified_at"]

    second = creator.post(endpoint + "/releases", json=body).json()
    assert second["releases"][0] == verified and second["latest_release"]["share_access"] == "pending"
    monkeypatch.setenv("RUOJING_COMMUNITY_PUBLIC_URL", "https://new-games.example.org")
    assert all(release["share_access"] == "pending" for release in creator.get(endpoint).json()["releases"])


def test_unknown_example_is_404(creator):
    # Ids are looked up among the example directories, never joined onto a path.
    from ruojing.examples_api import _example_dirs
    assert set(_example_dirs()) == {"tile-stack", "fog-tide", "merge-drop"}
    for example_id in ("missing", "__pycache__", "%2E%2E"):
        assert creator.post(f"/api/examples/{example_id}/remix").status_code == 404
    assert creator.app.state.services.storage.list_projects() == []


def test_community_publish_browse_and_store_status(creator):
    pid = creator.post("/api/examples/fog-tide/remix").json()["id"]
    assert creator.get("/api/community/posts").json() == []

    body = {"title": "我的雾潮突围", "description": "雾中高架跑道射击", "project_id": pid, "tags": ["动作", " 动作 ", ""]}
    post = creator.post("/api/community/posts", json=body).json()
    assert post["tags"] == ["动作"] and post["author"] == "本机创作者"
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


def test_community_releases_are_immutable_public_and_revocable(creator):
    from fastapi.testclient import TestClient

    anonymous = TestClient(creator.app, headers={"Authorization": ""}, follow_redirects=False)
    directory = "/community/play/"
    pid = creator.post("/api/examples/fog-tide/remix").json()["id"]
    store = creator.app.state.services.storage
    game = store.game_dir(pid)
    post = creator.post("/api/community/posts", json={
        "title": "雾潮 <突围>", "description": '试玩 "A&B"', "project_id": pid,
    }).json()
    assert "暂时没有已发布的作品" in anonymous.get(directory).text
    assert post["id"] not in anonymous.get(directory).text

    stale_revision = store.game_revision(pid)
    config_path = game / "trial" / "src" / "config.js"
    store.write_game_file(pid, "trial/src/config.js", config_path.read_text("utf-8") + "\n// edit after reading revision\n")
    stale_response = creator.post(f"/api/community/posts/{post['id']}/releases", json={
        "expected_revision": stale_revision, "scope": "trial", "public_content_confirmed": True,
    })
    assert stale_response.status_code == 409

    revision = store.game_revision(pid)
    first_response = creator.post(f"/api/community/posts/{post['id']}/releases", json={
        "expected_revision": revision, "scope": "trial", "public_content_confirmed": True,
    })
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    first_release_id = first["latest_release"]["id"]
    share_url = first["share_url"]
    assert share_url.endswith(f"/community/play/{post['id']}/")
    updated = creator.patch(f"/api/community/posts/{post['id']}", json={
        "title": "雾潮突围：公开试玩", "description": "公开试玩说明已更新",
        "project_id": pid, "tags": ["动作"],
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["latest_release"]["id"] == first_release_id
    assert updated.json()["share_url"] == share_url

    gallery = anonymous.get(directory, headers={"Sec-Fetch-Site": "cross-site"})
    assert gallery.status_code == 200
    assert "雾潮 &lt;突围&gt;" in gallery.text and "试玩 &quot;A&amp;B&quot;" in gallery.text
    assert pid not in gallery.text and "公开试玩说明已更新" not in gallery.text
    assert anonymous.get(directory + "gallery.js").headers["content-type"].startswith("text/javascript")
    assert anonymous.get(directory + "gallery.css").headers["content-type"].startswith("text/css")
    # A pre-directory release only has the confirmed title/description in its landing page.
    path = creator.app.state.services.settings.path.parent / "community.json"
    data = json.loads(path.read_text("utf-8"))
    legacy = data["posts"][0]["releases"][0]
    del legacy["title"], legacy["description"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert anonymous.get(directory).text == gallery.text
    redirect = anonymous.get(share_url)
    assert redirect.status_code == 302
    cross_site_redirect = anonymous.get(share_url, headers={
        "Sec-Fetch-Site": "cross-site", "Referer": "https://outside.example/",
    })
    assert cross_site_redirect.status_code == 302
    assert anonymous.get("/api/community/posts").status_code == 401
    release_root = f"/community/play/{post['id']}/releases/{first_release_id}/"
    assert redirect.headers["location"].endswith(release_root)
    release_page = anonymous.get(release_root)
    assert release_page.status_code == 302
    assert release_page.headers["location"].endswith(release_root + "index.html")
    assert 'href="/community/play/"' in anonymous.get(release_root + "index.html").text
    old_asset_url = release_root + "play/src/config.js"
    old_asset = anonymous.get(old_asset_url)
    assert old_asset.status_code == 200
    assert anonymous.get(old_asset_url, headers={"Origin": "null"}).status_code == 200
    first_config = old_asset.content

    store.write_game_file(pid, "trial/src/config.js", config_path.read_text("utf-8") + "\n// next release\n")
    next_revision = store.game_revision(pid)
    second_response = creator.post(f"/api/community/posts/{post['id']}/releases", json={
        "expected_revision": next_revision, "scope": "trial", "public_content_confirmed": True,
    })
    assert second_response.status_code == 200, second_response.text
    second = second_response.json()
    second_release_id = second["latest_release"]["id"]
    assert second_release_id != first_release_id
    assert len(second["releases"]) == 2
    assert anonymous.get(old_asset_url).content == first_config

    latest_redirect = anonymous.get(share_url)
    assert latest_redirect.status_code == 302
    second_release_root = f"/community/play/{post['id']}/releases/{second_release_id}/"
    assert latest_redirect.headers["location"].endswith(second_release_root)
    updated_gallery = anonymous.get(directory).text
    assert updated_gallery.count('class="card"') == 1 and "公开试玩说明已更新" in updated_gallery
    assert second_release_id in updated_gallery and first_release_id not in updated_gallery
    latest_asset = anonymous.get(second_release_root + "play/src/config.js")
    assert latest_asset.status_code == 200
    assert b"next release" in latest_asset.content

    # A downloaded version survives source edits and removal of the author's original project.
    assert creator.delete(f"/api/projects/{pid}").is_success
    assert anonymous.get(directory).text == updated_gallery
    download = f"/api/community/posts/{post['id']}/releases/{first_release_id}/download"
    assert anonymous.get(download).status_code == 401
    player = creator.get(download)
    player.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(player.content)) as archive:
        assert archive.read("play/src/config.js") == first_config
        assert {"index.html", "README.txt", "play/index.html"} <= set(archive.namelist())
        assert all(name in {"README.txt", "index.html", "cover.jpg"} or name.startswith("play/")
                   for name in archive.namelist())

    assert creator.delete(f"/api/community/posts/{post['id']}").status_code == 204
    assert post["id"] not in anonymous.get(directory).text
    assert anonymous.get(share_url).status_code == 404
    assert anonymous.get(old_asset_url).status_code == 404
    assert creator.get(download).status_code == 404
    assert anonymous.get(second_release_root + "play/src/config.js").status_code == 404
