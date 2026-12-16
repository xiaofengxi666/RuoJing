"""One validated submission contract for every frontend and scheduled occurrence."""
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .capabilities import MAX_SELECTED_EXPERTS
from .library import MAX_SELECTED_SKILLS, LibraryConflict
from .skill_parameters import SkillFormInput
from .quality import Quality
from .iteration import CreationStage, ValidationBrief
from .tuning_impact import Revision, TuningReview
from .runtime.adapters import RuntimeId
from .runtime.computer_use import computer_use_request, computer_use_route
from .runtime.production_routes import ProductionRoute
from .runtime.creation_policy import GenerationOptions, validate_runtime_limits, validate_runtime_mode


class AttachmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["asset", "file"]
    ref: str = Field(min_length=1, max_length=300)
    effect_usage: str | None = Field(None, min_length=1, max_length=240)


class RunInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=2, max_length=8000)
    conversation_id: str | None = Field(None, pattern=r"^chat_[a-f0-9]{12}$")
    queue_after_run_id: str | None = Field(None, pattern=r"^run_[a-f0-9]{12,32}$")
    mode: Literal["agent", "auto", "team", "expert"] = "team"
    runtime: RuntimeId = "native"
    expert_roles: list[str] | None = Field(None, min_length=1, max_length=MAX_SELECTED_EXPERTS)
    generation_options: GenerationOptions | None = None
    tool_profile: Literal["dsl_repair"] | None = None
    role: str | None = None
    team_id: str | None = Field(None, min_length=1, max_length=100)
    harness_id: str = Field("default", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    skill_ids: list[str] | None = Field(None, max_length=MAX_SELECTED_SKILLS)
    skill_inputs: list[SkillFormInput] = Field(default_factory=list, max_length=12)
    quality: Quality | None = None
    max_run_tokens: int | None = Field(None, strict=True, ge=1, le=100_000_000)
    review_plan: bool = False
    goal_mode: bool = False
    knowledge_enabled: bool = True
    game_wiki_enabled: bool | None = None
    game_wiki_revision: str | None = Field(None, pattern=r"^(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})$")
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
        validate_runtime_mode(self.runtime, self.mode)
        validate_runtime_limits(self.runtime, self.permission_mode,
                                self.max_run_tokens or (self.validation_brief and self.validation_brief.max_tokens))
        if self.mode == "agent" and (self.role or self.team_id or self.expert_roles is not None):
            raise ValueError("单智能体模式不指定专家或专家团")
        if self.expert_roles is not None:
            if self.mode not in {"auto", "team"} or self.team_id:
                raise ValueError("勾选专家仅用于自动安排或默认专家团，请取消自定义专家团")
            if len(set(self.expert_roles)) != len(self.expert_roles):
                raise ValueError("专家不能重复选择")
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
    tuning_review: TuningReview | None = None
    expected_game_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_canvas_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    request_id: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    channel: Literal["web", "cli", "im", "mcp"] = "web"


class CallResolution(BaseModel):
    session_id: str = Field(min_length=1, max_length=200)
    key: str = Field(min_length=1, max_length=100)
    # allow_run：允许本次调用，并在本次运行内持续允许同类操作（仅 pending_calls 标明 run_grantable 的审批）。
    decision: Literal["retry", "skip", "answer", "reconnect", "allow_run", "revise"]
    value: str = Field("", max_length=4000)


class ResumeIn(BaseModel):
    resolutions: list[CallResolution] = Field(default_factory=list, max_length=100)
    max_run_tokens: int | None = Field(None, strict=True, ge=1, le=100_000_000)
    stage_tokens: dict[str, Annotated[int, Field(strict=True, ge=1, le=100_000_000)]] = Field(default_factory=dict, max_length=100)


class PlanDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["approve", "revise"]
    review_hash: Revision | None = None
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
        if isinstance(body, Submission) and body.tuning_review is not None:
            payload["tuning_review"] = body.tuning_review.model_dump()
        if payload.get("generation_options") is not None:
            payload["generation_options"] = {k: v for k, v in payload["generation_options"].items() if v is not None}
        # Preserve idempotency for requests saved before harness selection existed.
        fingerprint_payload = {key: value for key, value in payload.items()
                               if key != "full_access_confirmed"
                               and not (key == "skill_inputs" and not value)
                               and not (key == "harness_id" and value == "default")
                               and not (key == "permission_mode" and value == "auto")
                               and not (key in {"creation_stage", "validation_brief", "feedback_id", "conversation_id", "queue_after_run_id"} and value is None)}
        fingerprint_payload = {key: value for key, value in fingerprint_payload.items()
                               if not (key in {"expert_roles", "generation_options", "max_run_tokens", "tool_profile",
                                               "game_wiki_enabled", "game_wiki_revision"} and value is None)}
        if fingerprint_payload.get("runtime") == "native":
            fingerprint_payload.pop("runtime")  # Older clients omitted the native runtime selector.
        if revision := getattr(body, "expected_game_revision", None):
            fingerprint_payload["expected_game_revision"] = revision
            payload["persist_project_settings"] = False
        fingerprint_payload["attachments"] = [{k: v for k, v in item.items() if v is not None}
                                              for item in payload["attachments"]]
        def start(metadata, identity):
            if before_start:
                before_start()
            request = computer_use_request(payload["prompt"])
            if request is not None:
                route = computer_use_route(request, self.services.library, payload["permission_mode"], payload["runtime"])
                payload.update(prompt=request["task"], team_id=None, expert_roles=None, workflow="auto",
                               workflow_steps=[], persist_project_settings=False, **route)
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
