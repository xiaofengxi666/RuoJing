"""Async JSON-RPC transport for a Codex App Server child process."""
import asyncio
import inspect
import json
import math
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from ..sandbox import start_process
from .adapters import AgentRuntimeError


class CodexAppServerError(AgentRuntimeError):
    """Base error for App Server transport failures."""


class CodexAppServerClosedError(CodexAppServerError):
    """The App Server stopped before a request received a response."""


class CodexAppServerProtocolError(CodexAppServerError):
    """The App Server sent a malformed JSON-RPC message."""


class CodexAppServerRpcError(CodexAppServerError):
    """A remote JSON-RPC method returned an error object."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(f"Codex App Server error {code}: {message}")
        self.code = code
        self.message = message
        self.data = data


ServerRequestHandler = Callable[[str, Any], Awaitable[Any]]
NotificationHandler = Callable[[str, Any], Any]


class CodexAppServerTransport:
    """Own a JSONL stdio process and correlate its JSON-RPC messages."""

    def __init__(self, command: Sequence[str], *, cwd: str | os.PathLike | None = None,
                 env: Mapping[str, str] | None = None, stream_limit: int = 16 * 1024 * 1024):
        invalid_command = (isinstance(command, (str, bytes)) or not command
                           or any(not isinstance(part, str) or not part for part in command))
        if invalid_command:
            raise ValueError("command must contain a non-empty executable and string arguments")
        if stream_limit < 1:
            raise ValueError("stream_limit must be positive")
        self.command = tuple(command)
        self.cwd = os.fspath(cwd) if cwd is not None else None
        self.env = dict(env) if env is not None else None
        self.stream_limit = stream_limit

        self._process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None
        self._notification_task: asyncio.Task | None = None
        self._notifications: asyncio.Queue = asyncio.Queue()
        self._handler_tasks: set[asyncio.Task] = set()
        self._pending: dict[int, asyncio.Future] = {}
        self._request_id = 0
        self._write_lock = asyncio.Lock()
        self._lifecycle_lock = asyncio.Lock()
        self._close_lock = asyncio.Lock()
        self._stop_lock = asyncio.Lock()
        self._server_request_handler: ServerRequestHandler | None = None
        self._notification_handler: NotificationHandler | None = None
        self._failure: BaseException | None = None
        self._failure_event = asyncio.Event()
        self._started = False
        self._closing = False

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    @property
    def returncode(self) -> int | None:
        return self._process.returncode if self._process is not None else None

    def register_server_request_handler(self, handler: ServerRequestHandler) -> None:
        if self._server_request_handler is not None:
            raise RuntimeError("a server-request handler is already registered")
        if not callable(handler):
            raise TypeError("server-request handler must be callable")
        self._server_request_handler = handler

    def register_notification_handler(self, handler: NotificationHandler) -> None:
        if self._notification_handler is not None:
            raise RuntimeError("a notification handler is already registered")
        if not callable(handler):
            raise TypeError("notification handler must be callable")
        self._notification_handler = handler

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._started or self._closing:
                raise RuntimeError("Codex App Server transport can only be started once")
            self._started = True
            try:
                self._process = await start_process(
                    *self.command,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self.cwd,
                    env=self.env,
                    limit=self.stream_limit,
                )
            except OSError as error:
                self._failure = CodexAppServerError("could not start Codex App Server")
                raise self._failure from error
            self._reader_task = asyncio.create_task(self._read_stdout())
            self._stderr_task = asyncio.create_task(self._drain_stderr())
            self._notification_task = asyncio.create_task(self._process_notifications())

    async def request(self, method: str, params: Any = None, timeout: float = 30) -> Any:
        self._validate_method(method)
        valid_timeout = (isinstance(timeout, (int, float)) and not isinstance(timeout, bool)
                         and math.isfinite(timeout) and timeout > 0)
        if not valid_timeout:
            raise ValueError("timeout must be a positive finite number of seconds")
        self._ensure_running()

        self._request_id += 1
        request_id = self._request_id
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        try:
            await self._send(message)
            return await asyncio.wait_for(future, timeout=float(timeout))
        except asyncio.TimeoutError:
            raise TimeoutError(f"Codex App Server request timed out: {method}") from None
        except BaseException:
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()
            raise
        finally:
            self._pending.pop(request_id, None)

    async def notify(self, method: str, params: Any = None) -> None:
        self._validate_method(method)
        self._ensure_running()
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        await self._send(message)

    async def drain_notifications(self) -> None:
        """Wait until notifications received before this call have been dispatched."""
        await self._notifications.join()

    async def wait_closed(self) -> None:
        """Wait for transport failure or closure, then raise the recorded cause."""
        await self._failure_event.wait()
        if self._failure is not None:
            raise self._failure
        raise CodexAppServerClosedError("Codex App Server transport is closed")

    async def close(self) -> None:
        async with self._lifecycle_lock:
            async with self._close_lock:
                if not self._closing:
                    self._closing = True
                    self._fail_pending(CodexAppServerClosedError("Codex App Server transport is closed"))
                await self._stop_process()

                current = asyncio.current_task()
                tasks = [self._reader_task, self._stderr_task, self._notification_task, *self._handler_tasks]
                for task in tasks:
                    if task is not None and task is not current and not task.done():
                        task.cancel()
                await asyncio.gather(*(task for task in tasks if task is not None and task is not current),
                                     return_exceptions=True)
                if self._process is not None:
                    process_transport = getattr(self._process, "_transport", None)
                    if process_transport is not None:
                        for descriptor in (0, 1, 2):
                            pipe = process_transport.get_pipe_transport(descriptor)
                            if pipe is not None:
                                pipe.close()
                        await asyncio.sleep(0)
                        await asyncio.sleep(0)

    async def _send(self, message: dict) -> None:
        self._ensure_running()
        process = self._process
        assert process is not None and process.stdin is not None
        try:
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            encoded = (payload + "\n").encode("utf-8")
        except (TypeError, ValueError) as error:
            raise ValueError("JSON-RPC message is not JSON serializable") from error
        try:
            async with self._write_lock:
                process.stdin.write(encoded)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as error:
            failure = CodexAppServerClosedError("Codex App Server stdin closed")
            await self._abort(failure)
            raise failure from error

    async def _read_stdout(self) -> None:
        process = self._process
        assert process is not None and process.stdout is not None
        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    if not self._closing:
                        await self._abort(CodexAppServerClosedError("Codex App Server closed stdout"))
                    return
                if not line.endswith(b"\n"):
                    await self._abort(CodexAppServerProtocolError("unterminated JSONL message from Codex App Server"))
                    return
                try:
                    message = json.loads(line.decode("utf-8"))
                    self._dispatch_message(message)
                except (UnicodeDecodeError, json.JSONDecodeError, CodexAppServerProtocolError):
                    await self._abort(CodexAppServerProtocolError("malformed JSON-RPC message from Codex App Server"))
                    return
        except asyncio.CancelledError:
            raise
        except (OSError, ValueError):
            if not self._closing:
                await self._abort(CodexAppServerProtocolError("failed reading Codex App Server stdout"))

    async def _drain_stderr(self) -> None:
        process = self._process
        assert process is not None and process.stderr is not None
        try:
            while await process.stderr.read(8192):
                pass
        except asyncio.CancelledError:
            raise

    def _dispatch_message(self, message: Any) -> None:
        if (not isinstance(message, dict)
                or message.get("jsonrpc") not in {None, "2.0"}):
            raise CodexAppServerProtocolError("invalid JSON-RPC envelope")

        if "method" in message:
            method = message["method"]
            if not isinstance(method, str) or not method:
                raise CodexAppServerProtocolError("invalid JSON-RPC method")
            params = message.get("params")
            if "params" in message and not isinstance(params, (dict, list)):
                raise CodexAppServerProtocolError("invalid JSON-RPC params")
            if "id" in message:
                request_id = message["id"]
                if not self._valid_id(request_id):
                    raise CodexAppServerProtocolError("invalid JSON-RPC request id")
                self._schedule_handler(self._answer_server_request(request_id, method, params))
            else:
                self._notifications.put_nowait((method, params))
            return

        request_id = message.get("id")
        if not self._valid_id(request_id):
            raise CodexAppServerProtocolError("invalid JSON-RPC response id")
        has_result = "result" in message
        has_error = "error" in message
        if has_result == has_error:
            raise CodexAppServerProtocolError("JSON-RPC response must contain exactly one of result or error")
        error = message.get("error") if has_error else None
        if has_error and (not isinstance(error, dict) or isinstance(error.get("code"), bool)
                          or not isinstance(error.get("code"), int) or not isinstance(error.get("message"), str)):
            raise CodexAppServerProtocolError("invalid JSON-RPC error object")
        future = self._pending.get(request_id)
        if future is None or future.done():
            return
        if has_error:
            future.set_exception(CodexAppServerRpcError(error["code"], error["message"], error.get("data")))
        else:
            future.set_result(message["result"])

    async def _answer_server_request(self, request_id: str | int, method: str, params: Any) -> None:
        handler = self._server_request_handler
        if handler is None:
            response = self._error_response(request_id, -32601, "Method not found")
        else:
            try:
                result = await handler(method, params)
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
            except CodexAppServerRpcError as error:
                response = self._error_response(request_id, error.code, error.message, error.data)
            except Exception:
                response = self._error_response(request_id, -32603, "Internal error")
        if not self._closing:
            await self._send(response)

    async def _deliver_notification(self, method: str, params: Any) -> None:
        handler = self._notification_handler
        if handler is None:
            return
        result = handler(method, params)
        if inspect.isawaitable(result):
            await result

    async def _process_notifications(self):
        while True:
            method, params = await self._notifications.get()
            try:
                await self._deliver_notification(method, params)
            except asyncio.CancelledError:
                raise
            except Exception:
                self._fail_pending(CodexAppServerError("Codex App Server notification callback failed"))
            finally:
                self._notifications.task_done()

    def _schedule_handler(self, coroutine: Awaitable[None]) -> None:
        task = asyncio.create_task(coroutine)
        self._handler_tasks.add(task)
        task.add_done_callback(self._handler_tasks.discard)
        task.add_done_callback(self._handler_finished)

    def _handler_finished(self, task: asyncio.Task) -> None:
        if task.cancelled() or self._closing:
            return
        error = task.exception()
        if error is not None:
            self._fail_pending(CodexAppServerError("Codex App Server callback failed"))

    async def _abort(self, error: BaseException) -> None:
        self._fail_pending(error)
        await self._stop_process()

    def _fail_pending(self, error: BaseException) -> None:
        if self._failure is None:
            self._failure = error
        self._failure_event.set()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(self._failure)

    async def _stop_process(self) -> None:
        async with self._stop_lock:
            process = self._process
            if process is None or process.returncode is not None:
                return
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=1)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

    def _ensure_running(self) -> None:
        if not self._started or self._process is None:
            raise CodexAppServerClosedError("Codex App Server transport has not been started")
        if self._failure is not None:
            raise self._failure
        if self._closing or self._process.returncode is not None:
            raise CodexAppServerClosedError("Codex App Server process is not running")

    @staticmethod
    def _validate_method(method: str) -> None:
        if not isinstance(method, str) or not method:
            raise ValueError("JSON-RPC method must be a non-empty string")

    @staticmethod
    def _valid_id(request_id: Any) -> bool:
        return isinstance(request_id, str) or (isinstance(request_id, int) and not isinstance(request_id, bool))

    @staticmethod
    def _error_response(request_id: str | int, code: int, message: str, data: Any = None) -> dict:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}
