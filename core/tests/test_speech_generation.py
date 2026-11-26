import base64
import io
import json
import wave

import httpx
import msgpack
import pytest

from test_api import client

MP3 = b"\xff\xfb\x90\x64" + bytes(413)
PCM = b"\x01\x02" * 24


def stream(*events):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                          text="".join(f"data: {json.dumps(event)}\n\n" for event in events))


def mock_service(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))


@pytest.mark.parametrize("provider,path", [
    ("fishaudio", "/v1/tts"), ("minimax", "/v1/t2a_v2"), ("volcengine", "/api/v3/tts/unidirectional/sse"),
    ("qwentts", "/api/v1/services/aigc/multimodal-generation/generation")])
def test_speech_settings_preview_and_project_asset(tmp_path, monkeypatch, provider, path):
    def handle(req):
        assert req.method == "POST" and req.url.path == path
        if provider == "fishaudio":
            assert req.headers["Content-Type"] == "application/msgpack"
            body = msgpack.unpackb(req.content, raw=False)
        else:
            body = json.loads(req.content)
        if provider == "volcengine":
            assert req.headers["X-Api-Key"] == "fixture-token" and req.headers["X-Api-Resource-Id"] == "seed-tts-2.0"
            assert body["req_params"]["speaker"] == "voice-a" and body["req_params"]["text"] == "你好"
            return stream({"code": 0, "data": base64.b64encode(MP3[:6]).decode()},
                          {"code": 0, "data": base64.b64encode(MP3[6:]).decode()}, {"code": 20000000, "data": None})
        assert req.headers["Authorization"] == "Bearer fixture-token"
        if provider == "fishaudio":
            assert req.headers["model"] and body == {"text": "你好", "format": "mp3", "reference_id": "voice-a"}
            return httpx.Response(200, content=MP3)
        if provider == "minimax":
            assert body["voice_setting"]["voice_id"] == "voice-a" and body["text"] == "你好" and body["model"]
            return httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {"audio": MP3.hex()}})
        assert req.headers["X-DashScope-SSE"] == "enable" and body["input"]["text"] == "你好" and body["input"]["voice"] == "voice-a"
        return stream({"output": {"audio": {"data": base64.b64encode(PCM).decode()}, "finish_reason": None}},
                      {"output": {"audio": {"data": "", "url": "https://example.invalid/unneeded"}, "finish_reason": "stop"}})

    mock_service(monkeypatch, handle)
    with client(tmp_path, monkeypatch) as http:
        cfg = {"default": provider, provider: {"base_url": "https://speech.test", "api_key": "fixture-token", "voice": "voice-a"}}
        settings = http.put("/api/settings", json={"tts": cfg})
        assert settings.json()["tts"][provider]["api_key"] == "***" and "fixture-token" not in settings.text
        assert "fixture-token" not in http.get("/api/settings/export").text
        response = http.post("/api/settings/tts/preview", json={"text": "你好"})
        assert response.is_success, response.text
        if provider == "qwentts":
            assert response.headers["content-type"] == "audio/wav"
            with wave.open(io.BytesIO(response.content)) as audio:
                assert audio.getframerate() == 24000 and audio.getsampwidth() == 2
                assert audio.readframes(audio.getnframes()) == PCM
        else:
            assert response.headers["content-type"] == "audio/mpeg" and response.content == MP3
        pid = http.post("/api/projects", json={"name": "配音", "engine": "web", "dimension": "2d"}).json()["id"]
        asset = http.post(f"/api/projects/{pid}/speech", json={"text": "你好", "provider": provider}).json()
        assert asset["kind"] == "audio" and asset["source"] == provider and asset["meta"]["voice"] == "voice-a"
        assert http.app.state.services.storage.asset_path(pid, asset).read_bytes() == response.content
        assert http.get(f"/api/projects/{pid}/assets").json() == [asset]
        changed = http.put("/api/settings", json={"tts": {provider: {"base_url": "https://another.test", "api_key": "***"}}})
        assert changed.json()["tts"][provider]["api_key"] == ""


def test_speech_refuses_unconfigured_failed_and_partial_audio(tmp_path, monkeypatch):
    def fail(req):
        assert req.headers["X-Api-App-Id"] == "app" and req.headers["X-Api-Access-Key"] == "private-token"
        assert "X-Api-Key" not in req.headers
        return stream({"code": 0, "data": base64.b64encode(MP3).decode()})
    mock_service(monkeypatch, fail)
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json={"name": "配音", "engine": "web", "dimension": "2d"}).json()["id"]
        url = f"/api/projects/{pid}/speech"
        assert "请先在设置" in http.post(url, json={"text": "hello"}).json()["detail"]
        http.put("/api/settings", json={"tts": {"volcengine": {"api_key": "private-token", "app_id": "app"}}})
        result = http.post(url, json={"provider": "volcengine", "text": "hello"})
        assert result.status_code == 400 and "未完整" in result.text and "private-token" not in result.text
        assert http.post(url, json={"provider": "other", "text": "hello"}).status_code == 422
        assert http.post(url, json={"text": "   "}).status_code == 422
        assert not http.get(f"/api/projects/{pid}/assets").json()
