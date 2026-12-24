import asyncio
import base64
import io
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from PIL import Image

from conftest import creator_client
from ruojing.cloud_model import Login, ModelOffer, PointPackage, manage, recharge
from ruojing.cloud_model.catalog import MAAS_MODELS, offers_from_env
from ruojing.cloud_model.gateway import MAAS_CHAT, _chat_body, create_gateway
from ruojing.cloud_model.ledger import AdmissionError, Ledger
from ruojing.cloud_model.recharge import Recharges
from ruojing.payments.alipay import Alipay, PayConfig, PaymentError, canonical
from test_gateway_recovery import settled

OFFER = ModelOffer(model="deepseek-v4.1-flash-1017", max_output_tokens=1024, input_points_per_1k=10,
                   cached_points_per_1k=2, output_points_per_1k=20, run_limit_points=3000)
TEXT_OFFER = ModelOffer(model="glm-5.3", label="GLM-5.3", vision=False, max_output_tokens=512,
                        input_points_per_1k=20, cached_points_per_1k=4, output_points_per_1k=40, run_limit_points=3000)
VISION_OFFER = ModelOffer(**{**OFFER.model_dump(), "model": "glm-5.4", "label": "GLM-5.4", "output_points_per_1k": 30})
ALICE = {"username": "trial-alice", "password": "fixture-password-alice"}
BOB = {"username": "trial-bob", "password": "fixture-password-bob"}
FIXTURE_KEY = "gateway-only-maas-fixture-key"
USAGE = {"prompt_tokens": 1000, "completion_tokens": 500, "prompt_tokens_details": {"cached_tokens": 500}}


def chunk(delta, finish=None):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def sse(*events):
    return "".join(f"data: {json.dumps(event) if isinstance(event, dict) else event}\n\n" for event in events).encode()


def response(*events):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(*events))


def login(http, user=ALICE):
    result = http.post("/v1/login", json=user).raise_for_status().json()
    return {"Authorization": f"Bearer {result['token']}"}


def chat(http, headers, reference, *, run="run_test", **payload):
    return http.post("/v1/chat/completions", headers={**headers, "Idempotency-Key": reference, "X-Ruojing-Run-ID": run},
                     json={"model": OFFER.model, "stream": True, "max_tokens": 1024,
                           "messages": [{"role": "user", "content": "测试"}], **payload})


def image_message(mime="png"):
    image = io.BytesIO()
    Image.new("RGB", (64, 64)).save(image, mime.upper())
    url = f"data:image/{mime};base64," + base64.b64encode(image.getvalue()).decode()
    return {"role": "user", "content": [{"type": "text", "text": "查看图片"},
                                        {"type": "image_url", "image_url": {"url": url}}]}


def test_image_tools_and_cache_charge_and_missing_usage(tmp_path):
    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    ledger.create_account(Login(**BOB))
    assert ledger.grant(ALICE["username"], 1000, "trial")
    assert not ledger.grant(ALICE["username"], 1000, "trial")
    request_bodies = []

    def upstream(request):
        assert str(request.url) == MAAS_CHAT and request.headers["Authorization"] == f"Bearer {FIXTURE_KEY}"
        request_bodies.append(json.loads(request.content))
        if len(request_bodies) == 1:
            tool = {"index": 0, "id": "call_demo", "type": "function", "function": {"name": "inspect", "arguments": "{}"}}
            return response(chunk({"tool_calls": [tool]}, "tool_calls"), {"choices": [], "usage": USAGE}, "[DONE]")
        return response(chunk({"content": "前缀"}), chunk({}, "stop"), "[DONE]")

    gateway = create_gateway(ledger.path, OFFER, FIXTURE_KEY, transport=httpx.MockTransport(upstream))
    with TestClient(gateway) as http:
        assert chat(http, {}, "unauthorized").status_code == 401
        headers = login(http)
        tool = {"type": "function", "function": {"name": "inspect", "parameters": {"type": "object"}}}
        picture = image_message()
        first = chat(http, headers, "billable", messages=[picture], tools=[tool]).raise_for_status()
        assert '"finish_reason": "tool_calls"' in first.text and "data: [DONE]" in first.text
        assert request_bodies[0]["messages"] == [picture] and request_bodies[0]["tool_choice"] == "auto"
        assert request_bodies[0]["stream_options"] == {"include_usage": True}
        assert chat(http, headers, "billable").status_code == 409
        bad_media = {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://example.invalid/photo.png"}}]}
        assert chat(http, headers, "bad_image", messages=[bad_media]).status_code == 422
        second = chat(http, headers, "missing_usage").raise_for_status()
        assert "cloud_model_upstream" in second.text and "data: [DONE]" not in second.text
        wallet = http.get("/v1/wallet", headers=headers).raise_for_status().json()
        assert (wallet["available"], wallet["reserved"]) == (984, 0)
        records = {entry["reference"]: entry for entry in wallet["entries"]}
        assert records["billable"]["cached_tokens"] == 500 and records["billable"]["points"] == -16
        assert records["missing_usage"]["points"] == 0 and records["missing_usage"]["prompt_tokens"] is None
        assert wallet["runs"][0]["run"] == "run_test" and wallet["runs"][0]["spent"] == 16
        route = "/v1/runs/run_test/charges"
        assert http.get(route).status_code == 401
        assert http.get(route, headers=login(http, BOB)).json() == {"calls": 0, "spent": 0, "entries": []}
        pages = [http.get(route, headers=headers, params={"offset": offset, "limit": 1}).raise_for_status().json()
                 for offset in range(2)]
        assert all(page["spent"] == 16 and page["calls"] == 2 for page in pages)
        assert {page["entries"][0]["reference"] for page in pages} == {"billable", "missing_usage"}
        assert len(request_bodies) == 2


def test_catalog_prices_and_run_limit_apply_across_models(tmp_path):
    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    ledger.grant(ALICE["username"], 1000, "trial")
    captured = []

    def upstream(request):
        captured.append(json.loads(request.content))
        return response(chunk({"content": "完成"}, "stop"), {"choices": [], "usage": USAGE}, "[DONE]")

    offers = [item.model_copy(update={"run_limit_points": 60}) for item in (OFFER, TEXT_OFFER, VISION_OFFER)]
    gateway = create_gateway(ledger.path, offers[0], FIXTURE_KEY, additional_offers=offers[1:],
                             transport=httpx.MockTransport(upstream))
    with TestClient(gateway) as http:
        headers = login(http)
        assert chat(http, headers, "unknown", model="not-in-catalog").status_code == 422
        assert chat(http, headers, "text_limit", model=TEXT_OFFER.model).status_code == 422
        assert chat(http, headers, "text_image", model=TEXT_OFFER.model, max_tokens=512,
                    messages=[image_message()]).status_code == 422
        assert chat(http, headers, "glm_gif", model=VISION_OFFER.model, messages=[image_message("gif")]).status_code == 422
        chat(http, headers, "default").raise_for_status()
        chat(http, headers, "text", model=TEXT_OFFER.model, max_tokens=512,
             messages=[{"role": "user", "content": "测试" * 60}]).raise_for_status()
        limited = chat(http, headers, "run_limit", model=VISION_OFFER.model)
        assert limited.status_code == 402 and limited.json()["error"]["code"] == "cloud_run_limit"
        assert [item["model"] for item in captured] == [OFFER.model, TEXT_OFFER.model]
        assert captured[1]["max_completion_tokens"] == 512 and "max_tokens" not in captured[1]
        wallet = http.get("/v1/wallet", headers=headers).raise_for_status().json()
        assert [item["model"] for item in wallet["offers"]] == [item.model for item in offers]
        assert wallet["available"] == 952 and wallet["runs"][0]["spent"] == 48
        assert {entry["model"]: entry["points"] for entry in wallet["entries"] if entry["kind"] == "model"} == {
            OFFER.model: -16, TEXT_OFFER.model: -32}


def test_configured_catalog_uses_documented_capabilities(monkeypatch):
    monkeypatch.setenv("RUOJING_MAAS_RUN_LIMIT_POINTS", "3000")
    monkeypatch.delenv("RUOJING_MAAS_MODEL", raising=False)
    rates = {"input_points_per_1k": 10, "cached_points_per_1k": 2, "output_points_per_1k": 20}
    rows = [{"model": model, **rates} for model in reversed(MAAS_MODELS)]
    monkeypatch.setenv("RUOJING_MAAS_MODELS", json.dumps(rows))
    offers = offers_from_env()
    assert offers[0].model == OFFER.model and len(offers) == len(MAAS_MODELS)
    assert {offer.model for offer in offers if offer.vision} == {OFFER.model, VISION_OFFER.model}
    monkeypatch.setenv("RUOJING_MAAS_MODEL", TEXT_OFFER.model)
    assert offers_from_env()[0].model == TEXT_OFFER.model
    monkeypatch.setenv("RUOJING_MAAS_MODELS", json.dumps(rows + rows[:1]))
    with pytest.raises(ValueError):
        offers_from_env()


def test_gateway_only_forwards_exact_flash_image_switch_without_changing_hold():
    off = {"type": "disabled"}
    base = dict(stream=True, messages=[image_message()], max_completion_tokens=512)
    normal, hold = _chat_body(base, OFFER)
    payload, actual = _chat_body(dict(base, thinking=off, reasoning_effort="max"), OFFER)
    assert actual == hold and payload == {**normal, "thinking": off}
    assert "thinking" not in normal
    for settings, offer in [(dict(thinking=off), VISION_OFFER),
                            (dict(thinking=off, messages=[dict(role="user", content="hi")]), OFFER),
                            (dict(thinking={"type": "disabled", "extra": 1}), OFFER),
                            (dict(thinking={"type": "enabled"}), OFFER)]:
        assert "thinking" not in _chat_body({**base, **settings}, offer)[0]


def test_glm54_places_images_before_text_without_reordering_either_kind():
    caption, png = image_message()["content"]
    jpeg = image_message("jpeg")["content"][1]
    question = {"type": "text", "text": "比较第一张和第二张图片"}
    parts = [caption, png, question, jpeg]
    message = {"role": "user", "content": parts}
    payload, _ = _chat_body({"stream": True, "messages": [message]}, VISION_OFFER)
    assert payload["messages"][0]["content"] == [png, jpeg, caption, question]
    assert message["content"] == [caption, png, question, jpeg]


def test_media_gateway_scopes_accounts_tasks_and_upstream_requests(tmp_path):
    ledger = Ledger(tmp_path / "media.db")
    for user in (ALICE, BOB):
        ledger.create_account(Login(**user))
    calls = []

    def upstream(request):
        assert request.url.host == "api.modelarts-maas.com"
        assert request.headers["Authorization"] == "Bearer " + FIXTURE_KEY
        calls.append(request.url.path)
        if request.method == "GET":
            return httpx.Response(200, json={"task_id": "video_1", "status": "succeeded",
                                             "content": {"result_url": "https://example.com/boat.mp4"}})
        if request.url.path == "/v1/images/generations":
            assert json.loads(request.content)["response_format"] == "b64_json"
            return httpx.Response(200, json={"data": [{"b64_json": "image-bytes"}]})
        assert json.loads(request.content) == {"model": "pixverse/pixverse-v6-it2v",
            "input": {"prompt": "boat", "media": [{"type": "image_url", "url": "https://example.com/frame.jpg"}]},
            "parameters": {"duration": 4, "resolution": "720p", "ratio": "16:9"}}
        return httpx.Response(200, json={"task_id": "video_1"})

    app = create_gateway(ledger.path, OFFER, FIXTURE_KEY, media_accounts=[ALICE["username"]],
                         transport=httpx.MockTransport(upstream))
    with TestClient(app) as http:
        alice, bob = login(http), login(http, BOB)
        start = "/v1/media/video/generations"
        body = {"model": "pixverse/pixverse-v6-it2v", "prompt": "boat", "seconds": 4,
                "size": "1280x720", "image": "https://example.com/frame.jpg"}
        assert http.get("/v1/wallet", headers=alice).json()["media_enabled"]
        assert not http.get("/v1/wallet", headers=bob).json()["media_enabled"]
        assert http.post(start, json=body).status_code == 401
        assert http.post(start, headers=bob, json=body).status_code == 403
        assert http.post(start, headers=alice, json={**body, "image": "data:image/png;base64,AA=="}).status_code == 422
        assert http.post(start, headers=alice, json=body).json()["task_id"] == "video_1"
        assert http.get(start + "/unknown", headers=alice).status_code == 404
        assert http.get(start + "/video_1", headers=alice).json()["url"] == "https://example.com/boat.mp4"
        image = http.post("/v1/media/images/generations", headers=alice,
                          json={"model": "qwen-image", "prompt": "boat", "size": "1024x1024"})
        assert image.json() == {"data": [{"b64_json": "image-bytes"}]}
    assert calls == ["/v1/video/generations", "/v1/video/generations/video_1", "/v1/images/generations"]
    # Refreshing permissions on restart must not transfer earlier tasks to another account.
    with TestClient(create_gateway(ledger.path, OFFER, FIXTURE_KEY, media_accounts=[BOB["username"]],
                                   transport=httpx.MockTransport(upstream))) as http:
        assert http.get(start + "/video_1", headers=login(http, BOB)).status_code == 404


def test_arkts_legacy_config_and_request_use_provider_id(monkeypatch, tmp_path):
    old, current = "glm-5.2-arkts-spark", "glm.5.2-arkts-spark"
    rates = {"input_points_per_1k": 16, "cached_points_per_1k": 4, "output_points_per_1k": 32}
    monkeypatch.setenv("RUOJING_MAAS_RUN_LIMIT_POINTS", "3000")
    monkeypatch.setenv("RUOJING_MAAS_MODEL", old)
    row = {"model": old, **rates}
    monkeypatch.setenv("RUOJING_MAAS_MODELS", json.dumps([row]))
    offer, = offers_from_env()
    assert offer.model == current

    def upstream(request):
        body = json.loads(request.content)
        assert body["model"] == current and body["max_completion_tokens"] == 1024
        return response(chunk({"content": "OK"}, "stop"), {"choices": [], "usage": USAGE}, "[DONE]")

    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    ledger.grant(ALICE["username"], 1000, "trial")
    with TestClient(create_gateway(ledger.path, offer, FIXTURE_KEY, transport=httpx.MockTransport(upstream))) as http:
        headers = login(http)
        completed = chat(http, headers, "old_session", model=old).raise_for_status()
        assert "data: [DONE]" in completed.text
        charges = http.get("/v1/runs/run_test/charges", headers=headers).raise_for_status().json()
        assert charges["entries"][0]["model"] == current

    monkeypatch.setenv("RUOJING_MAAS_MODELS", json.dumps([row, {**row, "model": current}]))
    with pytest.raises(ValueError, match="重复"):
        offers_from_env()


def test_concurrent_holds_and_expiry(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    account, _ = ledger.sign_in(Login(**ALICE))
    ledger.grant(ALICE["username"], 1000, "grant")

    def admit(reference):
        try:
            ledger.reserve(account, reference, "run", OFFER, 800, 10)
            return "held"
        except AdmissionError as error:
            return error.code

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(admit, ["a", "b"]))
    assert sorted(results) == ["cloud_insufficient_points", "held"]
    assert ledger.wallet(account, OFFER).model_dump()["reserved"] == 800
    timestamp = time.time()
    monkeypatch.setattr("ruojing.cloud_model.ledger.time.time", lambda: timestamp + 11)
    wallet = ledger.wallet(account, OFFER)
    assert (wallet.available, wallet.reserved) == (1000, 0)
    admitted = "a" if results[0] == "held" else "b"
    assert not ledger.settle(account, admitted, OFFER, (1000, 500, 500))
    with pytest.raises(AdmissionError, match="上限"):
        ledger.reserve(account, "huge", "run", OFFER, 3001, 10)


@pytest.fixture
def live_gateway():
    running = []

    def start(app):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, ws="none"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        running.append((server, worker, sock))
        worker.start()
        for _ in range(100):
            if server.started:
                return f"http://127.0.0.1:{port}"
            time.sleep(0.025)
        raise RuntimeError("cloud gateway fixture did not start")

    yield start
    for server, worker, sock in running:
        server.should_exit = True
        worker.join(10)
        sock.close()


def test_disconnected_stream_still_settles(tmp_path, live_gateway):
    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    ledger.grant(ALICE["username"], 100, "trial")
    release = threading.Event()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sse(chunk({"content": "部分输出"}))
            assert await asyncio.to_thread(release.wait, 8)
            yield sse(chunk({}, "stop"), {"choices": [], "usage": USAGE}, "[DONE]")

    upstream = httpx.MockTransport(lambda _: httpx.Response(200, stream=Stream()))
    base = live_gateway(create_gateway(ledger.path, OFFER, FIXTURE_KEY, transport=upstream))
    with httpx.Client(base_url=base, timeout=10, trust_env=False) as http:
        headers = login(http)
        body = {"model": OFFER.model, "messages": [{"role": "user", "content": "测试中断"}], "stream": True}
        with http.stream("POST", "/v1/chat/completions", headers=headers, json=body) as streamed:
            assert next(streamed.iter_lines()).startswith("data: ")
            assert http.get("/v1/wallet", headers=headers).json()["reserved"] > 0
        release.set()
        for _ in range(100):
            wallet = http.get("/v1/wallet", headers=headers).json()
            if not wallet["reserved"]:
                break
            time.sleep(0.025)
        assert wallet["available"] == 84 and wallet["reserved"] == 0


def test_native_run_pauses_for_points_and_resumes_on_cloud(tmp_path, monkeypatch, live_gateway):
    ledger = Ledger(tmp_path / "cloud.db")
    ledger.create_account(Login(**ALICE))
    captured = []

    def upstream(request):
        body = json.loads(request.content)
        captured.append(body)
        if len(captured) == 1:
            create = {"index": 0, "id": "write_cloud_fixture", "type": "function", "function": {
                "name": "write_file", "arguments": json.dumps({"path": "cloud-check.html", "content": "<h1>Cloud fixture</h1>"})}}
            return response(chunk({"tool_calls": [create]}, "tool_calls"), {"choices": [], "usage": USAGE}, "[DONE]")
        tool_results = [message["tool_call_id"] for message in body["messages"] if message["role"] == "tool"]
        if len(captured) == 2:
            assert tool_results == ["write_cloud_fixture"]
            validate = {"index": 0, "id": "validate_cloud_fixture", "type": "function", "function": {
                "name": "engine_validate", "arguments": "{}"}}
            return response(chunk({"tool_calls": [validate]}, "tool_calls"), {"choices": [], "usage": USAGE}, "[DONE]")
        if len(captured) == 3:
            assert tool_results == ["write_cloud_fixture", "validate_cloud_fixture"]
            inspect_image = {"index": 0, "id": "view_cloud_fixture", "type": "function", "function": {
                "name": "view_image", "arguments": json.dumps({"asset_id": asset["id"]})}}
            return response(chunk({"tool_calls": [inspect_image]}, "tool_calls"), {"choices": [], "usage": USAGE}, "[DONE]")
        if len(captured) == 4:
            assert body["model"] == OFFER.model
            assert body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
            return response(chunk({"content": "画面是一张纯色参考图。"}, "stop"), {"choices": [], "usage": USAGE}, "[DONE]")
        assert tool_results == ["write_cloud_fixture", "validate_cloud_fixture", "view_cloud_fixture"]
        assert "纯色参考图" in body["messages"][-1]["content"]
        return response(chunk({"content": "完成检查。"}, "stop"), {"choices": [], "usage": USAGE}, "[DONE]")

    gateway = create_gateway(ledger.path, OFFER, FIXTURE_KEY, additional_offers=[TEXT_OFFER, VISION_OFFER],
                             transport=httpx.MockTransport(upstream))
    monkeypatch.setenv("RUOJING_CLOUD_URL", live_gateway(gateway))
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    with creator_client(monkeypatch) as http:
        assert http.get("/api/cloud-model").json()["signed_in"] is False
        invalid = http.post("/api/cloud-model/session", json={**ALICE, "password": "wrongpass"})
        assert invalid.status_code == 400 and "wrongpass" not in invalid.text
        status = http.post("/api/cloud-model/session", json=ALICE).raise_for_status().json()
        assert status["active"] and status["signed_in"] and status["model"] == OFFER.model and status["username"] == ALICE["username"]
        token = http.app.state.services.settings.cloud.session.token
        assert token not in http.get("/api/settings").text and token not in http.get("/api/settings/export").text
        assert http.get("/api/settings/models").json() == {"models": [OFFER.model, TEXT_OFFER.model, VISION_OFFER.model]}
        assert http.put("/api/cloud-model/model", json={"model": "not-in-catalog"}).status_code == 404
        selected = http.put("/api/cloud-model/model", json={"model": TEXT_OFFER.model}).raise_for_status().json()
        assert (selected["model"], selected["vision_model"]) == (TEXT_OFFER.model, OFFER.model)
        project = http.post("/api/projects", json={"name": "云模型验收", "engine": "web", "dimension": "2d"}).raise_for_status().json()
        encoded = image_message()["content"][1]["image_url"]["url"].split(",", 1)[1]
        asset = http.post(f"/api/projects/{project['id']}/uploads", json={"name": "reference.png", "data": encoded}).raise_for_status().json()
        run = http.post(f"/api/projects/{project['id']}/runs", json={"mode": "expert", "role": "web_engineer",
                       "prompt": "写入并校验 cloud-check.html，然后查看参考图",
                       "attachments": [{"kind": "asset", "ref": asset["id"]}]}).raise_for_status().json()
        rid = run["id"]
        paused = settled(http, rid)
        assert paused["status"] == "interrupted" and paused["pause_reason"] == "quota_exceeded" and not captured
        ledger.grant(ALICE["username"], 5000, "grant-resume")
        http.post(f"/api/runs/{rid}/resume", json={}).raise_for_status()
        resumed = settled(http, rid)
        assert resumed["status"] == "completed", resumed["error"]
        assert "Cloud fixture" in http.app.state.services.storage.read_game_file(project["id"], "cloud-check.html")
        wallet = http.get("/api/cloud-model/wallet").raise_for_status().json()
        assert wallet["runs"][0]["run"] == rid and wallet["available"] == 5000 - 144
        assert wallet["model"] == TEXT_OFFER.model
        charges = http.get(f"/api/cloud-model/runs/{rid}/charges").raise_for_status().json()
        assert charges["spent"] == 144 and charges["calls"] == 5
        assert sorted((entry["model"], entry["points"]) for entry in charges["entries"]) == [
            (OFFER.model, -16), *((TEXT_OFFER.model, -32),) * 4]
        assert [item["model"] for item in captured] == [TEXT_OFFER.model] * 3 + [OFFER.model, TEXT_OFFER.model]
        assert http.put("/api/cloud-model/active", json={"active": False}).json()["active"] is False
        assert http.get("/api/settings").json()["llm"]["api_key"] == ""
    with creator_client(monkeypatch) as http:
        status = http.get("/api/cloud-model", params={"refresh": True}).raise_for_status().json()
        assert status["signed_in"] and status["model"] == TEXT_OFFER.model
        assert http.delete("/api/cloud-model/session").json()["signed_in"] is False
        assert ledger.authenticate(token) is None


def pay_provider(mode="sandbox"):
    app_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    provider = Alipay(PayConfig(mode=mode, app_id="123456", seller_id="7890", public_url="https://cloud.example.test",
        private_key=app_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()).decode(),
        alipay_public_key=signing_key.public_key().public_bytes(serialization.Encoding.PEM,
                                                               serialization.PublicFormat.SubjectPublicKeyInfo).decode()))
    return provider, signing_key


@pytest.mark.parametrize(("mode", "host"), [("sandbox", "openapi-sandbox.dl.alipaydev.com"),
                                           ("production", "openapi.alipay.com")])
def test_recharge_signed_amount_order_owner_replay_and_full_refund(tmp_path, monkeypatch, mode, host):
    path = tmp_path / "cloud.db"
    ledger = Ledger(path)
    for user in (ALICE, BOB):
        ledger.create_account(Login(**user))
    provider, signing_key = pay_provider(mode)
    gateway = create_gateway(path, OFFER, FIXTURE_KEY, configure_recharges=lambda path: Recharges(path, provider,
        [PointPackage(id="trial-pack", points=500, price_cents=125)]))

    def post_notification(http, **params):
        params["sign_type"] = "RSA2"
        params["sign"] = base64.b64encode(signing_key.sign(canonical(params, notify=True), padding.PKCS1v15(), hashes.SHA256())).decode()
        return http.post("/recharge/notify", data=params)

    with TestClient(gateway, base_url=provider.config.public_url) as http:
        headers, others = login(http), login(http, BOB)
        pack = {"package": "trial-pack"}
        order = http.post("/v1/recharges", headers=headers, json=pack).raise_for_status().json()
        oid = order["id"]
        assert http.post("/v1/recharges", headers=headers, json=pack).json()["id"] == oid
        assert http.post(f"/v1/recharges/{oid}/refresh", headers=others).status_code == 404
        page = http.get(httpx.URL(order["checkout_url"]).path).raise_for_status()
        cashier_domain = "alipaydev.com" if mode == "sandbox" else "alipay.com"
        assert f"form-action https://*.{cashier_domain};" in page.headers["Content-Security-Policy"]
        checkout = page.text
        assert f"https://{host}/gateway.do" in checkout and "alipay.trade.page.pay" in checkout
        assert "%2Frecharge%2Freturn%2F" + oid in checkout and "%2Frecharge%2Fnotify" in checkout
        assert "请回到若境刷新订单" in http.get("/recharge/return", params={"trade_status": "TRADE_SUCCESS"}).text
        assert http.get("/v1/wallet", headers=headers).json()["available"] == 0
        params = {"app_id": "123456", "seller_id": "7890", "out_trade_no": oid,
                  "trade_no": "trade-fixture", "trade_status": "TRADE_SUCCESS", "total_amount": "1.25"}
        assert http.post("/recharge/notify", data=params).status_code == 400
        assert post_notification(http, **{**params, "total_amount": "1.24"}).status_code == 400
        assert post_notification(http, **{**params, "seller_id": "9999"}).status_code == 400
        assert post_notification(http, **{**params, "trade_status": "NOT_CREATED"}).status_code == 400
        missing_amount = {k: v for k, v in params.items() if k != "total_amount"}
        assert post_notification(http, **{**missing_amount, "trade_status": "TRADE_CLOSED"}).status_code == 400

        async def query(_):
            return params

        monkeypatch.setattr(provider, "query", query)
        landing = "/recharge/return/" + oid
        with TestClient(gateway, base_url=provider.config.public_url) as other_browser:
            assert "请回到若境刷新订单" in other_browser.get(landing, params={"trade_status": "TRADE_SUCCESS"}).text
        assert "已到账 500 积分" in http.get(landing, params={"trade_status": "TRADE_CLOSED"}).text
        assert http.post(f"/v1/recharges/{oid}/refresh", headers=headers).json()["status"] == "paid"
        for notice in ("n1", "n1", "n2"):
            assert post_notification(http, **params, notify_id=notice).text == "success"
        wallet = http.get("/v1/wallet", headers=headers).json()
        assert wallet["available"] == 500 and len(wallet["entries"]) == 1
        assert http.get("/v1/wallet", headers=others).json()["available"] == 0
        assert post_notification(http, **{**params, "trade_status": "TRADE_CLOSED"}, notify_id="refund").text == "success"
        assert post_notification(http, **params, notify_id="late").text == "success"
        assert http.get("/v1/wallet", headers=headers).json()["available"] == 0
        assert "充值订单已关闭" in http.get(landing).text


def test_pending_recharge_recovers_after_restart_without_browser(tmp_path, monkeypatch):
    path = tmp_path / "wallet.db"
    ledger = Ledger(path)
    ledger.create_account(Login(**ALICE))
    account, _ = ledger.sign_in(Login(**ALICE))
    provider, _ = pay_provider()
    packages = [PointPackage(id="trial-pack", points=500, price_cents=125)]
    before_restart = Recharges(path, provider, packages)
    order = before_restart.checkout(account, "trial-pack")
    other_provider, _ = pay_provider("production")
    other = Recharges(path, other_provider, packages).checkout(account, "trial-pack")
    with before_restart.orders.connect() as db:
        db.execute("UPDATE orders SET created=created-120")
    received = threading.Event()
    attempts = []

    async def query(row):
        attempts.append(row["id"])
        if len(attempts) == 1:
            raise PaymentError("暂时无法查询")
        received.set()
        return {"out_trade_no": row["id"], "trade_no": "T-retry", "trade_status": "TRADE_SUCCESS", "total_amount": "1.25"}

    monkeypatch.setattr(provider, "query", query)
    monkeypatch.setattr(recharge, "RECHECK_SECONDS", 0.05)
    gateway = create_gateway(path, OFFER, FIXTURE_KEY, configure_recharges=lambda p: Recharges(p, provider, packages))
    with TestClient(gateway):
        assert received.wait(4)
        deadline = time.monotonic() + 4
        while before_restart.orders.get(order.id)["status"] != "paid" and time.monotonic() < deadline:
            time.sleep(0.01)
    assert attempts == [order.id, order.id]
    assert before_restart.orders.get(other.id)["status"] == "pending"
    assert ledger.wallet(account, OFFER).available == 500


def test_recharge_operator_checks_config_and_refund_settles_once(tmp_path, monkeypatch, capsys):
    path = tmp_path / "wallet.db"
    monkeypatch.setenv("RUOJING_CLOUD_DB", str(path))
    ledger = Ledger(path)
    ledger.create_account(Login(**ALICE))
    account, _ = ledger.sign_in(Login(**ALICE))
    provider, _ = pay_provider("production")
    packages = [PointPackage(id="pack", points=500, price_cents=125)]
    payments = Recharges(path, provider, packages)
    monkeypatch.setattr(manage, "load_recharges", lambda _: payments)
    manage.main(["check-payment"])
    output = capsys.readouterr().out
    assert "production" in output and "500 积分" in output and "1.25 元" in output and "KEY" not in output
    order = payments.checkout(account, "pack")
    manage.main(["show-recharge", order.id])
    before_payment = capsys.readouterr().out
    assert "待付款确认" in before_payment and "支付宝交易号" not in before_payment
    payments.orders.apply({"out_trade_no": order.id, "trade_no": "T-refund", "trade_status": "TRADE_SUCCESS",
                           "total_amount": "1.25"})
    manage.main(["show-recharge", order.id])
    receipt = capsys.readouterr().out
    assert f"若境订单号 {order.id}" in receipt and "订单状态 已到账" in receipt and "支付宝交易号 T-refund" in receipt
    other_provider, _ = pay_provider("sandbox")
    other_payments = Recharges(path, other_provider, packages)
    other = other_payments.checkout(account, "pack")
    with pytest.raises(SystemExit) as missing:
        manage.main(["show-recharge", other.id])
    assert missing.value.code != 0
    with monkeypatch.context() as scoped:
        scoped.setattr(manage, "load_recharges", lambda _: other_payments)
        other_payments.orders.apply({"out_trade_no": other.id, "trade_no": "T-sandbox", "trade_status": "WAIT_BUYER_PAY",
                                     "total_amount": "1.25"})
        manage.main(["show-recharge", other.id])
        assert "支付宝沙箱交易号 T-sandbox" in capsys.readouterr().out
    requests = []

    async def refund(row, request, amount):
        assert row["id"] == order.id and amount == 125
        requests.append(request)
        return {"out_trade_no": order.id, "fund_change": "N"}

    async def lookup(row, request):
        assert request == requests[0]
        return {"out_trade_no": row["id"], "out_request_no": request, "refund_amount": "1.25",
                "refund_status": "REFUND_SUCCESS"}

    monkeypatch.setattr(provider, "refund", refund)
    monkeypatch.setattr(provider, "refund_query", lookup)
    manage.main(["refund-recharge", order.id])
    manage.main(["refund-recharge", order.id])
    assert len(requests) == 2 and requests[0] == requests[1] and ledger.wallet(account, OFFER).available == 500
    manage.main(["refund-query", order.id])
    manage.main(["refund-query", order.id])
    assert ledger.wallet(account, OFFER).available == 0 and payments.orders.get(order.id)["status"] == "closed"
