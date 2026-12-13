import asyncio

import httpx
import pytest

from ruojing.circuit_breaker import BreakerConfig, BreakerOpenError, CircuitBreaker, CircuitBreakerRegistry
from ruojing.llm import LLMError, OpenAICompatible
from test_llm import event


class FakeClock:
    def __init__(self, start: float = 100.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_circuit_breaker_trips_cools_down_and_recovers():
    clock = FakeClock()
    breaker = CircuitBreaker(
        "https://api.example/v1|m1",
        BreakerConfig(window_seconds=60.0, min_samples=4, error_rate_threshold=0.5, open_duration=10.0),
        clock=clock,
    )
    breaker.record(success=True)
    breaker.record(success=False)
    breaker.record(success=True)
    assert breaker.state == "closed"
    breaker.record(success=False)  # 2/4 = 0.5 -> open
    assert breaker.state == "open"
    with pytest.raises(BreakerOpenError) as exc:
        breaker.check()
    assert 9.5 <= exc.value.retry_after <= 10.0

    clock.advance(10.0)
    breaker.check()  # transitions to half_open and claims the single probe slot
    assert breaker.state == "half_open"
    with pytest.raises(BreakerOpenError):
        breaker.check()  # second concurrent caller is shed while probe is in flight

    breaker.record(success=False)  # probe failed -> re-open
    assert breaker.state == "open"

    clock.advance(10.0)
    breaker.check()
    assert breaker.state == "half_open"
    breaker.record(success=True)  # probe succeeded -> closed
    assert breaker.state == "closed" and breaker.error_rate() == 0.0


def test_circuit_breaker_reclaims_abandoned_half_open_probe():
    clock = FakeClock()
    breaker = CircuitBreaker(
        "endpoint",
        BreakerConfig(min_samples=2, error_rate_threshold=0.5, open_duration=5.0, half_open_max_probes=1),
        clock=clock,
    )
    breaker.record(success=False)
    breaker.record(success=False)
    assert breaker.state == "open"

    clock.advance(5.0)
    breaker.check()  # probe claimed, then caller cancels without calling record()
    with pytest.raises(BreakerOpenError):
        breaker.check()

    clock.advance(5.0)  # abandoned probe is reclaimed after open_duration
    breaker.check()
    breaker.record(success=True)
    assert breaker.state == "closed"


def test_llm_client_fast_fails_when_endpoint_breaker_opens(monkeypatch):
    clock = FakeClock()
    registry = CircuitBreakerRegistry(
        BreakerConfig(window_seconds=60.0, min_samples=2, error_rate_threshold=0.5, open_duration=15.0),
        clock=clock,
    )
    responses = [
        httpx.Response(503),
        httpx.Response(503),
        httpx.Response(200, text=event({"content": "recovered"}, "stop")),
    ]
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        return responses.pop(0)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    model = OpenAICompatible(
        lambda: {"base_url": "http://localhost/v1", "model": "test"},
        retries=0, stream_retries=0, rate_retries=0, circuit_breaker=registry,
    )

    for _ in range(2):
        with pytest.raises(LLMError):
            asyncio.run(model.chat([]))
    assert len(requests) == 2

    # Third call is rejected immediately by the open breaker without touching HTTP.
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "circuit_open"
    assert caught.value.retry_after and caught.value.retry_after > 0
    assert len(requests) == 2

    # After cool-down, half-open probe succeeds and closes the breaker.
    clock.advance(15.0)
    result = asyncio.run(model.chat([]))
    assert result.content == "recovered" and len(requests) == 3


def test_agent_pauses_with_checkpoint_on_circuit_open(services):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.rollout import RunPaused
    from ruojing.runtime.tools import ToolContext, registry

    def broken(messages, tools):
        raise LLMError("端点熔断保护中", code="circuit_open", retry_after=15.0)

    svc = services(broken)
    pid = svc.storage.create_project("熔断暂停", "web", "2d")["id"]
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, pid, run_id="run_cb_pause", task_id="t1", role=role.id)
    with pytest.raises(RunPaused) as paused:
        asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("实现功能"))
    assert paused.value.reason == "circuit_open"
    assert "circuit_open" in RunPaused.MANUAL_RESUME_REASONS

