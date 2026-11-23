"""Observed operation outcomes, separate from configuration and declared support.

Only compact, allowlisted metadata is retained in memory. Prompts, credentials, provider bodies and
URLs never enter this view. Durable task evidence still belongs to the existing rollout/QA journal.
"""
import asyncio
import copy
import hashlib
import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import httpx

from .credentials import redact_strings


class OperationError(RuntimeError):
    def __init__(self, message, *, error_code="EXECUTION_FAILED", uncertain=False):
        super().__init__(message)
        self.error_code = error_code
        self.uncertain = uncertain


def http_error_code(status):
    return ("AUTHENTICATION_FAILED" if status in {401, 403} else "RATE_LIMITED" if status == 429
            else "PROVIDER_FAILED")


def error_code(error):
    if code := getattr(error, "error_code", None):
        return code
    if isinstance(error, asyncio.CancelledError):
        return "CANCELLED"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "TIMEOUT"
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return http_error_code(status)
    if isinstance(error, httpx.RequestError):
        return "CONNECTION_FAILED"
    if code := getattr(error, "code", None):
        return str(code).upper()
    if isinstance(error, (ValueError, KeyError)):
        return "INVALID_ARGUMENTS"
    if isinstance(error, FileNotFoundError):
        return "NOT_FOUND"
    return "EXECUTION_FAILED"


def error_category(code):
    code = (code or "").upper()
    if not code:
        return None
    if "CANCEL" in code:
        return "cancelled"
    if "TIMEOUT" in code or "TIME_BUDGET" in code:
        return "timeout"
    if "UNSUPPORTED" in code or "CAPABILITY" in code:
        return "unsupported"
    if "UNAVAILABLE" in code or "NOT_CONFIGURED" in code:
        return "configuration"
    if "PERMISSION" in code or "AUTHENTICATION" in code:
        return "permission"
    if "ARGUMENT" in code or "INVALID_PROJECT" in code:
        return "input"
    if "CONNECTION" in code:
        return "connection"
    if "RATE_LIMIT" in code or "QUOTA" in code:
        return "capacity"
    return "execution"


def fingerprint(configuration):
    return hashlib.sha256(json.dumps(configuration, sort_keys=True, default=str).encode()).hexdigest()


class OperationMonitor:
    """Latest completed call per capability/action/target; never a QA success cache."""
    def __init__(self):
        self._records = {}
        self._lock = threading.Lock()

    @contextmanager
    def track(self, capability, operation, configuration, *, remote=False, project_id=None, target=None):
        signature = fingerprint(configuration)
        started = time.monotonic()
        # invoked distinguishes cancellation in a local queue from an in-flight request.
        record = dict(operation=operation, target=target, project_id=project_id, status="succeeded",
                      error_code=None, uncertain=False, artifacts=[], usage={}, invoked=False, connected=False)
        save = True
        try:
            yield record
        except BaseException as error:
            from .runtime.rollout import RecoveryRequired, JournalError
            from .runtime.budget import RunBudgetPause
            if isinstance(error, (RecoveryRequired, JournalError, RunBudgetPause)):
                save = False
                raise
            record.update(status="cancelled" if isinstance(error, asyncio.CancelledError) else "failed",
                          error_code=error_code(error))
            record["uncertain"] = bool(getattr(error, "uncertain", False) or
                (remote and record["invoked"] and isinstance(error, (asyncio.CancelledError,
                                                                     TimeoutError, httpx.RequestError))))
            error.operation_artifacts = list(record["artifacts"])
            error.operation_usage = dict(record["usage"])
            error.operation_uncertain = record["uncertain"]
            raise
        finally:
            invoked, connected = record.pop("invoked"), record.pop("connected")
            record.update(dispatched=invoked, finished_at=datetime.now(timezone.utc).isoformat(),
                          elapsed_ms=round((time.monotonic() - started) * 1000),
                          error_category=error_category(record["error_code"]))
            if not remote:
                connection = "not_required"
            elif connected or (invoked and record["status"] == "succeeded") or record["error_code"] in {
                    "AUTHENTICATION_FAILED", "RATE_LIMITED", "PROVIDER_FAILED"}:
                connection = "reachable"
            elif record["error_code"] == "CONNECTION_FAILED":
                connection = "unreachable"
            else:
                connection = "unknown"
            if save:
                with self._lock:
                    key = (capability, operation, record["target"], signature)
                    self._records[key] = (signature, time.monotonic(), connection, copy.deepcopy(record))
                    # Bound model/target identities supplied over a long-lived session.
                    while len(self._records) > 256:
                        del self._records[min(self._records, key=lambda k: self._records[k][1])]

    def view(self, capability, configuration, *, remote=False, target=None):
        signature = fingerprint(configuration)
        with self._lock:
            records = sorted((value for key, value in self._records.items()
                              if key[0] == capability and value[0] == signature and (target is None or key[2] == target)),
                             key=lambda item: item[1])
            recent = copy.deepcopy(records[-1]) if records else None
            executions = [copy.deepcopy(value[3]) for value in records]
        connection = "unknown" if remote else "not_required"
        if remote and recent and time.monotonic() - recent[1] <= 300:
            connection = recent[2]
        return dict(connection=connection,
                    connection_checked_at=recent[3]["finished_at"] if recent and remote and recent[3]["dispatched"] else None,
                    last_execution=recent[3] if recent else None, executions=executions)


class ObservedModel:
    """Transparent model adapter: observe requests without changing retries or token accounting."""
    def __init__(self, model, settings, monitor, *, redact=None, configuration=None):
        self._model, self._settings, self._monitor = model, settings, monitor
        self._redact = redact
        self._configuration = configuration

    def for_connection(self, config):
        bind = getattr(self._model, "for_connection", None)
        model = bind(config) if bind else self._model
        return ObservedModel(model, self._settings, self._monitor, redact=self._redact, configuration=config)

    def __getattr__(self, name):
        return getattr(self._model, name)

    def __setattr__(self, name, value):
        if name.startswith("_") or hasattr(type(self), name):
            object.__setattr__(self, name, value)
        else:
            setattr(self._model, name, value)

    async def chat(self, messages, tools=None, **kwargs):
        if self._redact:
            messages = redact_strings(messages, self._redact)
            tools = redact_strings(tools, self._redact)
        cfg = self._configuration or self._settings.section("llm")
        model = kwargs.get("model") or cfg["model"]
        with self._monitor.track("llm", "chat", cfg, remote=True, target=model) as observation:
            observation["invoked"] = True
            result = await self._model.chat(messages, tools, **kwargs)
            observation["usage"] = {key: value for key, value in result.usage.items()
                                    if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                                    and type(value) is int and value >= 0}
            return result
