import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from conftest import creator_client
from ruojing import promo_api, trailer
from ruojing.operations import OperationError
from ruojing.playtesting import ReplayScenario
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import FileConflictError, content_revision


def test_bgm_and_sfx_provider_asset_registration_and_cross_project_reuse(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    content = b"\xff\xfb\x90\x64" + bytes(413)
    sent = []
    client_type = httpx.AsyncClient

    def provider(request):
        sent.append(request)
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg", "request-id": "request-1"}, content=content)

    with creator_client(monkeypatch) as client:
        svc = client.app.state.services
        source = svc.storage.create_project("山村采样", "web", "2d")["id"]
        target = svc.storage.create_project("夜间送信", "web", "2d")["id"]
        svc.settings.update({"game_audio": {
            "music": {"provider": "elevenlabs", "api_key": "fixture-music"},
            "sfx": {"provider": "elevenlabs", "api_key": "fixture-sfx"},
        }})
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_type(transport=httpx.MockTransport(provider), **kwargs))
        request_url = f"/api/projects/{source}/game-audio"
        for kind, name, seconds in (("music", "四拍背景", 12), ("sfx", "邮筒开盖", 1.5)):
            response = client.post(request_url, json=dict(kind=kind, name=name, prompt=name, seconds=seconds))
            assert response.status_code == 201, response.text
            asset = response.json()
            assert asset["source"] == "game_audio" and asset["meta"]["kind"] == kind
            assert asset["meta"]["provider_request_id"] == "request-1"
            assert asset["meta"]["sha256"] == content_revision(content)
            assert svc.storage.asset_path(source, asset).read_bytes() == content

        music, sfx = sent
        assert music.url.path == "/v1/music" and music.headers["xi-api-key"] == "fixture-music"
        assert dict(json.loads(music.content)) == dict(prompt="四拍背景", music_length_ms=12000,
                                                       force_instrumental=True, model_id="music_v1")
        assert sfx.url.path == "/v1/sound-generation" and sfx.headers["xi-api-key"] == "fixture-sfx"
        assert json.loads(sfx.content) == dict(text="邮筒开盖", duration_seconds=1.5, model_id="eleven_text_to_sound_v2")
        for request in sent:
            assert request.url.host == "api.elevenlabs.io" and request.url.params["output_format"] == "mp3_44100_128"
        assert client.post(request_url, json=dict(kind="sfx", prompt="too long", seconds=31)).status_code == 422
        assert len(sent) == 2

        search_url = f"/api/projects/{target}/asset-library"
        matches = client.get(search_url, params={"query": "山村 邮筒", "kind": "audio"}).json()["assets"]
        match, = matches
        assert match["project_id"] == source and match["audio_kind"] == "sfx"
        assert "path" not in match and "url" not in match and "prompt" not in match
        body = dict(source_project_id=source, asset_id=match["id"], expected_sha256=match["sha256"])
        reused = client.post(search_url + "/reuse", json=body)
        assert reused.status_code == 200, reused.text
        assert reused.json() == client.post(search_url + "/reuse", json=body).json()
        saved, = svc.storage.list_assets(target)
        assert saved["meta"]["reused_from"]["asset_id"] == match["id"]
        assert svc.storage.asset_path(target, saved).read_bytes() == content

        svc.storage.asset_path(source, svc.storage.get_asset(source, match["id"])).write_bytes(content + b"x")
        assert client.post(search_url + "/reuse", json=body).status_code == 409
        ctx = ToolContext(svc, target, role="agent")
        ok, result = asyncio.run(registry.call(ctx, "search_game_assets",
            {"scope": "projects", "query": "邮筒", "kind": "audio"}, ["search_game_assets"]))
        assert ok and json.loads(result.text)["assets"][0]["sha256"] == content_revision(content + b"x")


def test_audio_error_leaves_project_asset_index_unchanged(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("无模型调用"))
    pid = svc.storage.create_project("音频错误", "web", "2d")["id"]
    svc.settings.update({"game_audio": {"sfx": {"provider": "elevenlabs", "api_key": "fixture"}}})
    from ruojing.providers.game_audio import GameAudioInput
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(200, headers={"Content-Type": "audio/mpeg"},
                                                             content=b"ID3bad"))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_type(transport=transport, **kwargs))
    with pytest.raises(OperationError, match="格式不符"):
        asyncio.run(svc.generate_game_audio(pid, GameAudioInput(kind="sfx", prompt="木门一响", seconds=1)))
    assert svc.storage.list_assets(pid) == []


def short_scenario():
    return ReplayScenario.model_validate(dict(name="短试玩", steps=[
        dict(action="key", key="ArrowRight", label="前进", expect=dict(area="controls", operator="changed", path="x")),
    ]))


def test_trailer_ignores_visual_setup_and_clips_long_wait():
    scenario = short_scenario().model_dump()
    scenario["steps"].append(dict(action="wait", label="等待", duration_ms=180_000))
    assert len(trailer._clip_route({"scenario": scenario}).steps) == 1
    scenario["visual_setup"] = dict(scene="title", state="paused", camera="front", time_ms=0)
    assert trailer._clip_route({"scenario": scenario}) is None


@pytest.mark.parametrize("change_during", ["replay", "encode"])
def test_revision_change_during_trailer_discards_artifacts(tmp_path, services, monkeypatch, change_during):
    svc = services(lambda *_: pytest.fail("无模型调用"))
    store = svc.storage
    pid = store.create_project("版本边界", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "old game")
    revision = store.game_revision(pid)
    evidence_id = "pt_" + "a" * 32
    monkeypatch.setattr(trailer, "verified_routes", lambda *_: ("run_a", {evidence_id: short_scenario()}))
    monkeypatch.setattr(type(svc.engines["web"]), "browser", lambda _: "browser")
    monkeypatch.setattr(trailer, "media_tools", lambda _: ("ffmpeg", "ffprobe"))
    paths = []

    async def replay(browser, game, output, scenario, *, allowed_files, recording):
        paths.extend((game, output.parent))
        assert (game / "index.html").read_text("utf-8") == "old game"
        recording.seconds = 18
        if change_during == "replay":
            store.write_game_file(pid, "index.html", "new game")
            assert (game / "index.html").read_text("utf-8") == "old game"
        return dict(ok=True, errors=[], checks=[{"passed": True}], input_actions=["key"])

    async def encode(ffmpeg, ffprobe, frames, output, seconds):
        assert change_during == "encode"
        output.write_bytes(b"preverified mp4")
        store.write_game_file(pid, "index.html", "new game")

    monkeypatch.setattr(trailer, "run_scenario", replay)
    monkeypatch.setattr(trailer, "_encode", encode)
    with pytest.raises(FileConflictError, match="变化"):
        asyncio.run(trailer.record_trailer(svc, pid, revision, evidence_id))
    assert paths and all(not path.exists() for path in paths)


def test_request_disconnect_cancels_and_reaps_recording(monkeypatch):
    async def exercise():
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def capture(*_):
            try:
                started.set()
                await asyncio.Future()
            finally:
                stopped.set()

        async def receive():
            await started.wait()
            return {"type": "http.disconnect"}

        monkeypatch.setattr(promo_api, "storage", lambda *_: None)
        monkeypatch.setattr(promo_api, "record_trailer", capture)
        request = SimpleNamespace(receive=receive, app=SimpleNamespace(state=SimpleNamespace(services=None)))
        with pytest.raises(HTTPException) as result:
            await promo_api.trailer("prj_test", promo_api.TrailerIn(expected_revision="a" * 64,
                                    evidence_id="pt_" + "a" * 32), request)
        assert result.value.status_code == 499 and stopped.is_set()

    asyncio.run(exercise())
