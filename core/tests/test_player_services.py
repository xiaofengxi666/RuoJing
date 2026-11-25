"""Published games have their own player identities and atomic shared state."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from test_api import client


def published(http, name):
    pid = http.post("/api/examples/memory-match/remix").json()["id"]
    post = http.post("/api/community/posts", json=dict(title=name, description=name, project_id=pid)).json()
    revision = http.app.state.services.storage.game_revision(pid)
    release_url = f"/api/community/posts/{post['id']}/releases"
    release_body = dict(expected_revision=revision, scope="trial", public_content_confirmed=True)
    http.post(release_url, json=release_body).raise_for_status()
    return post["id"], release_url, release_body


def test_player_auth_saves_scores_rooms_and_withdrawal(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as creator:
        public = TestClient(creator.app)
        post, releases, release = published(creator, "联机游戏")
        other, _, _ = published(creator, "其他作品")
        base = f"/community/play/{post}/player"
        other_base = f"/community/play/{other}/player"
        alice = dict(name="玩家Alice", password="test-player-secret-a")
        bob = dict(name="玩家Bob", password="test-player-secret-b")

        def register(details):
            response = public.post(base + "/register", json=details)
            assert response.status_code == 201, response.text
            return {"Authorization": "Bearer " + response.json()["token"]}

        a, b = register(alice), register(bob)
        assert public.post(base + "/register", json={**alice, "name": "玩家ALICE"}).status_code == 409
        assert public.post(base + "/login", json={**alice, "password": bob["password"]}).status_code == 401
        assert public.get(base + "/me", headers=a).json()["name"] == alice["name"]
        assert public.get(other_base + "/me", headers=a).status_code == 401
        assert public.get("/api/projects", headers=a).status_code == 401
        assert creator.get(base + "/me").status_code == 401
        assert public.get(base + "/saves", headers={**a, "Origin": "null"}).status_code == 403

        slot = base + "/saves/main"
        write = dict(expected_revision=0, data={"level": 3})
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _: public.put(slot, headers=a, json=write).status_code, range(2))) == [200, 409]
        assert public.get(slot, headers=b).json() == {"revision": 0, "data": None}
        assert public.get(base + "/saves", headers=a).json() == [{"slot": "main", "revision": 1}]
        board = base + "/boards/main"
        for headers, score, best in [(a, 30, 30), (b, 50, 50), (a, 5, 30)]:
            assert public.post(board, headers=headers, json={"score": score}).json() == {"score": best}
        assert public.get(board).json() == [{"name": bob["name"], "score": 50}, {"name": alice["name"], "score": 30}]

        rooms = base + "/rooms"
        room = public.post(rooms, headers=a, json={"capacity": 2}).json()
        endpoint = rooms + "/" + room["code"]
        update = dict(expected_revision=room["revision"], data={"turn": 1})
        assert public.put(endpoint, headers=b, json=update).status_code == 403
        joined = public.post(endpoint + "/join", headers=b).json()
        assert len(joined["members"]) == 2 and joined["revision"] > room["revision"]
        assert public.post(endpoint + "/join", headers=b).json() == joined
        c = register(dict(name="玩家C", password="test-player-secret-c"))
        assert public.post(endpoint + "/join", headers=c).status_code == 409
        assert public.put(endpoint, headers=a, json=update).status_code == 409
        state = public.put(endpoint, headers=b, json={**update, "expected_revision": joined["revision"]}).json()
        assert state["data"] == update["data"]
        assert public.get(base + "/room", headers=a).json() == state
        assert public.delete(endpoint + "/membership", headers=b).status_code == 204
        assert public.get(base + "/room", headers=b).json() is None
        assert public.delete(endpoint + "/membership", headers=a).status_code == 204
        assert public.post(endpoint + "/join", headers=a).status_code == 404

        creator.post(releases, json=release).raise_for_status()
        assert public.get(slot, headers=a).json() == {"revision": 1, "data": write["data"]}
        public.delete(base + "/session", headers=a).raise_for_status()
        assert public.get(slot, headers=a).status_code == 401
    with client(tmp_path, monkeypatch) as restarted:
        public = TestClient(restarted.app)
        token = public.post(base + "/login", json=alice).json()["token"]
        assert public.get(slot, headers={"Authorization": "Bearer " + token}).json()["data"] == write["data"]
        restarted.delete("/api/community/posts/" + post).raise_for_status()
        assert public.get(board).status_code == 404
        assert public.post(base + "/login", json=alice).status_code == 404
