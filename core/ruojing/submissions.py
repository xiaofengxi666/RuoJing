"""One validated submission contract for every frontend and scheduled occurrence."""
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .library import MAX_SELECTED_SKILLS, LibraryConflict
from .quality import Quality
from .iteration import CreationStage, ValidationBrief
from .runtime.production_routes import ProductionRoute


class AttachmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["asset", "file"]
    ref: str = Field(min_length=1, max_length=300)


class RunInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=2, max_length=8000)
    conversation_id: str | None = Field(None, pattern=r"^chat_[a-f0-9]{12}$")
    mode: Literal["auto", "team", "expert"] = "team"
    role: str | None = None
    team_id: str | None = Field(None, min_length=1, max_length=100)
    harness_id: str = Field("default", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    skill_ids: list[str] | None = Field(None, max_length=MAX_SELECTED_SKILLS)
    quality: Quality | None = None
    review_plan: bool = False
    goal_mode: bool = False
    knowledge_enabled: bool = True
    permission_mode: Literal["ask", "auto", "full"] = "auto"
    full_access_confirmed: bool = False
    attachments: list[AttachmentIn] = Field(default_factory=list, max_length=10)
    workflow: Literal["auto", "direct", "default", "custom"] = "auto"
    workflow_steps: list[Literal["design", "model", "viewer", "audio"]] = Field(default_factory=list, max_length=4)
    production_route: ProductionRoute | None = None
    creation_stage: CreationStage | None = None
    validation_brief: ValidationBrief | None = None
    feedback_id: str | None = Field(None, pattern=r"^feedback_[a-f0-9]{12}$")

    @model_validator(mode="after")
    def validate_workflow(self):
        if self.permission_mode == "full" and not self.full_access_confirmed:
            raise ValueError("启用完全访问前必须明确确认本机文件与命令执行风险")
        if self.workflow == "direct" and (self.mode == "expert" or self.role or self.team_id):
            raise ValueError("快速直出使用网页工程师与验收流程，请取消指定专家或自定义专家团")
        if self.workflow == "custom" and not self.workflow_steps:
            raise ValueError("自定义制作流程至少选择一项")
        if len(set(self.workflow_steps)) != len(self.workflow_steps):
            raise ValueError("制作流程不能重复选择")
        return self


class Submission(RunInput):
    expected_canvas_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    request_id: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    channel: Literal["web", "cli", "im", "mcp"] = "web"


class CallResolution(BaseModel):
    session_id: str = Field(min_length=1, max_length=200)
    key: str = Field(min_length=1, max_length=100)
    # allow_run：允许本次调用，并在本次运行内持续允许同类操作（仅 pending_calls 标明 run_grantable 的审批）。
    decision: Literal["retry", "skip", "answer", "reconnect", "allow_run"]
    value: str = Field("", max_length=4000)


class ResumeIn(BaseModel):
    resolutions: list[CallResolution] = Field(default_factory=list, max_length=100)
    max_run_tokens: int | None = Field(None, strict=True, ge=1, le=100_000_000)
    stage_tokens: dict[str, Annotated[int, Field(strict=True, ge=1, le=100_000_000)]] = Field(default_factory=dict, max_length=100)


class PlanDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["approve", "revise"]
    feedback: str = Field("", max_length=2000)
    answers: dict[str, int] = Field(default_factory=dict, max_length=3)


class TaskGateway:
    def __init__(self, services, team):
        self.services, self.team = services, team

    @staticmethod
    def identity(pid, channel, request_id):
        return "run_" + hashlib.sha256(json.dumps([pid, channel, request_id]).encode()).hexdigest()[:32]

    def submit(self, pid, body: RunInput, *, channel="web", request_id=None, before_start=None):
        self.services.storage.get_project(pid)
        payload = RunInput.model_validate(body.model_dump(include=set(RunInput.model_fields))).model_dump()
        # Preserve idempotency for requests saved before harness selection existed.
        fingerprint_payload = {key: value for key, value in payload.items()
                               if key != "full_access_confirmed"
                               and not (key == "harness_id" and value == "default")
                               and not (key == "permission_mode" and value == "auto")
                               and not (key in {"creation_stage", "validation_brief", "feedback_id", "conversation_id"} and value is None)}
        def start(metadata, identity):
            if before_start:
                before_start()
            return self.team.start(pid, **payload, submission=metadata, identity=identity)
        return self.start_once(pid, fingerprint_payload, channel=channel, request_id=request_id, start=start)

    def start_once(self, pid, payload, *, channel, request_id, start):
        """Share admission identity with specialized entries such as compiled canvas plans."""
        self.services.storage.get_project(pid)
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        identity = None
        if request_id:
            identity = self.identity(pid, channel, request_id)
        # No await between checking and saving. All transports submit in the core event loop.
        with self.services.storage._lock:
            if identity:
                try:
                    old = self.team.get(identity)
                except KeyError:
                    pass
                else:
                    if old.get("submission", {}).get("fingerprint") != fingerprint:
                        raise LibraryConflict("该请求编号已用于不同内容，请使用新的请求编号")
                    return old
            metadata = dict(channel=channel, request_id=request_id, fingerprint=fingerprint)
            return start(metadata, identity)
