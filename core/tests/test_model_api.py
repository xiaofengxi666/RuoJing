import json

import httpx
import pytest

from test_api import client


@pytest.fixture
def mock_provider(monkeypatch):
    original_client = httpx.AsyncClient
    calls = []
    options = []

    def install(handler):
        def respond(request):
            calls.append(request)
            return handler(request)

        def make_client(**kwargs):
            options.append(kwargs)
            return original_client(transport=httpx.MockTransport(respond), **kwargs)

        monkeypatch.setattr("ruojing.model_api.httpx.AsyncClient", make_client)
        return calls, options

    return install


def test_models_use_saved_service_and_filter_ids_without_changing_settings(tmp_path, monkeypatch, mock_provider):
    payload = {"data": [{"id": " first "}, {"id": "second"}, {"id": "first"}, {"id": ""},
                        {"id": "  "}, {"id": 42}, None, "invalid", {"id": "x" * 201},
                        {"id": "y" * 200}], "private_provider_field": "test-secret"}
    calls, options = mock_provider(lambda request: httpx.Response(200, json=payload))
    with client(tmp_path, monkeypatch) as http:
        assert http.put("/api/settings", json={"llm": {"base_url": "https://example.test/v1/",
                                                       "api_key": "test-secret", "model": "custom-current"}}).status_code == 200
        before = (tmp_path / "settings.json").read_bytes()
        response = http.get("/api/settings/models")
        assert response.status_code == 200
        assert response.json() == {"models": ["first", "second", "y" * 200]}
        assert "test-secret" not in response.text
        assert (tmp_path / "settings.json").read_bytes() == before
        assert http.get("/api/settings").json()["llm"]["model"] == "custom-current"
    assert len(calls) == 1 and calls[0].method == "GET"
    assert str(calls[0].url) == "https://example.test/v1/models"
    assert calls[0].headers["Authorization"] == "Bearer test-secret"
    assert options[0]["timeout"].connect == 3 and options[0]["timeout"].read == 6
    assert options[0]["follow_redirects"] is False


@pytest.mark.parametrize("base_url", ["http://localhost:11434/v1", "http://127.0.0.1:8000/v1",
                                      "http://[::1]:8000/v1"])
def test_local_models_allow_no_api_key(tmp_path, monkeypatch, mock_provider, base_url):
    calls, _ = mock_provider(lambda request: httpx.Response(200, json={"data": [{"id": "local-model"}]}))
    with client(tmp_path, monkeypatch) as http:
        assert http.put("/api/settings", json={"llm": {"base_url": base_url, "api_key": ""}}).status_code == 200
        assert http.get("/api/settings/models").json() == {"models": ["local-model"]}
    assert len(calls) == 1 and "Authorization" not in calls[0].headers


@pytest.mark.parametrize("base_url, status", [("", 400), ("file:///private", 422), ("https://", 422),
                                            ("https://example.test:wrong/v1", 422),
                                            ("https://secret@example.test/v1", 422),
                                            ("https://example.test/v1?key=secret", 422),
                                            ("https://example.test/v1#secret", 422),
                                            ("https://example.test/secr\net", 422),
                                            ("http://192.168.1.20:8000/v1", 400),
                                            ("https://localhost.example.test/v1", 400)])
def test_missing_or_invalid_service_does_not_request_provider(tmp_path, monkeypatch, mock_provider, base_url, status):
    calls, _ = mock_provider(lambda request: pytest.fail("Invalid settings must not send a provider request"))
    # Legacy files can predate the settings form's URL validation.
    (tmp_path / "settings.json").write_text(json.dumps({"llm": {"base_url": base_url, "api_key": ""}}), "utf-8")
    with client(tmp_path, monkeypatch) as http:
        response = http.get("/api/settings/models")
    assert response.status_code == status and isinstance(response.json()["detail"], str)
    assert "secret" not in response.text and not calls


@pytest.mark.parametrize("status, expected", [(401, 400), (403, 400), (404, 502), (405, 502),
                                            (501, 502), (500, 502), (302, 502)])
def test_provider_http_errors_are_safe_and_redirects_are_not_followed(tmp_path, monkeypatch, mock_provider, status, expected):
    calls, _ = mock_provider(lambda request: httpx.Response(status, text="test-secret private provider response",
                                                           headers={"Location": "https://other.test/secret"}))
    with client(tmp_path, monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"base_url": "https://example.test/v1", "api_key": "test-secret"}})
        response = http.get("/api/settings/models")
    assert response.status_code == expected and len(calls) == 1
    assert "test-secret" not in response.text and "private provider response" not in response.text
    assert list(response.json()) == ["detail"]


@pytest.mark.parametrize("exception, expected", [(httpx.ConnectError, 502), (httpx.ReadTimeout, 504),
                                               (TimeoutError, 504), (httpx.LocalProtocolError, 502)])
def test_network_errors_are_safe(tmp_path, monkeypatch, mock_provider, exception, expected):
    def fail(request):
        raise exception("test-secret private provider response")

    mock_provider(fail)
    with client(tmp_path, monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"base_url": "https://example.test/v1", "api_key": "test-secret"}})
        response = http.get("/api/settings/models")
    assert response.status_code == expected
    assert "test-secret" not in response.text and "private provider response" not in response.text


@pytest.mark.parametrize("body", [b"not JSON test-secret", b"null", b"[]", b'{}', b'{"data": {"id": "test-secret"}}'])
def test_incompatible_model_lists_are_safe(tmp_path, monkeypatch, mock_provider, body):
    mock_provider(lambda request: httpx.Response(200, content=body))
    with client(tmp_path, monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"base_url": "https://example.test/v1", "api_key": "test-secret"}})
        response = http.get("/api/settings/models")
    assert response.status_code == 502 and "格式不兼容" in response.json()["detail"]
    assert "test-secret" not in response.text


def test_empty_provider_list_is_valid(tmp_path, monkeypatch, mock_provider):
    mock_provider(lambda request: httpx.Response(200, json={"data": []}))
    with client(tmp_path, monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"base_url": "http://localhost:8000/v1"}})
        response = http.get("/api/settings/models")
    assert response.status_code == 200 and response.json() == {"models": []}
