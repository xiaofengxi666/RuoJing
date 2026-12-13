"""Embedded native client. No HTTP server, background scheduler or automatic run resumption."""
import asyncio
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter

from . import creation_requests
from .harness.metrics import task_steps
from .llm import ChatModel
from .runtime.computer_use import computer_use_request
from .runtime.rollout import RunLease
from .runtime.team import Team
from .services import Services
from .submissions import RunInput
from .tools import builtin as _builtin


@dataclass(frozen=True)
class RunStatus:
    run_id: str
    project_id: str
    status: str
    summary: str
    error: str
    pause_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    task_steps: int | None


class RuoJingClient:
    """Use as an async context manager with a dedicated profile. Injected models are caller-owned."""

    def __init__(self, root: str | Path, *, model: ChatModel | None = None):
        self.root = Path(root).expanduser().resolve()
        self._model = model
        self._resources = None
        self._team = None

    async def __aenter__(self):
        if self._resources is not None:
            raise RuntimeError("客户端已打开")
        async with AsyncExitStack() as stack:
            lease = RunLease(self.root)
            stack.callback(lease.close)
            services = Services.create(self.root, model=self._model)
            team = None

            async def close_runtime():
                await services.close_runtime(team, close_model=self._model is None)

            stack.push_async_callback(close_runtime)
            stack.callback(services.market_login.close)
            team = Team(services)
            self._team = team
            self._resources = stack.pop_all()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.aclose()

    async def aclose(self):
        resources, self._resources = self._resources, None
        self._team = None
        if resources is not None:
            await resources.aclose()

    @property
    def _runtime(self) -> Team:
        if self._team is None:
            raise RuntimeError("请在 async with RuoJingClient(...) 内调用")
        return self._team

    async def create_project(self, name: str, *, engine="web", dimension="2d", request_id: str | None = None) -> str:
        services = self._runtime.services
        project = creation_requests.ProjectIn(name=name, engine=engine, dimension=dimension, parent_directory="",
                                              request_id=request_id)
        if project.dimension not in services.engines[project.engine].dimensions:
            raise ValueError("该引擎不支持所选维度")
        payload = project.model_dump(exclude={"request_id", "plugin_type"})
        created = creation_requests.create_project(services, payload, project.request_id or uuid.uuid4().hex)
        return created["id"]

    async def submit(self, project_id: str, prompt: str, *, mode="agent", role: str | None = None,
                     max_run_tokens: int | None = None, request_id: str | None = None) -> str:
        team = self._runtime
        body = RunInput(prompt=prompt, mode=mode, role=role, max_run_tokens=max_run_tokens,
                        runtime="native", permission_mode="auto", game_wiki_enabled=False,
                        generation_options={"image": False, "model3d": False})
        if computer_use_request(body.prompt) is not None:
            raise ValueError("嵌入式客户端不支持应用控制，请在桌面端确认")
        if request_id is not None:
            request_id = TypeAdapter(creation_requests.RequestId).validate_python(request_id)
        run = team.gateway.submit(project_id, body, channel="sdk", request_id=request_id)
        return run["id"]

    def status(self, run_id: str) -> RunStatus:
        team = self._runtime
        run = team.get(run_id, include_events=False)
        usage = run.get("usage") or {}
        return RunStatus(run_id=run["id"], project_id=run["project_id"], status=run["status"],
                         summary=team.services.redact(run.get("summary") or ""),
                         error=team.services.redact(run.get("error") or ""), pause_reason=run.get("pause_reason"),
                         prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                         task_steps=task_steps(run.get("tasks", [])))

    async def wait(self, run_id: str, *, timeout: float | None = None) -> RunStatus:
        """Wait for this execution to stop. A timeout never cancels the underlying run."""
        task = self._runtime.active.get(run_id)
        if task is not None:
            _, pending = await asyncio.wait({task}, timeout=timeout)
            if pending:
                raise TimeoutError(f"运行 {run_id} 仍在执行")
        return self.status(run_id)

    async def cancel(self, run_id: str) -> bool:
        return await self._runtime.cancel(run_id)
