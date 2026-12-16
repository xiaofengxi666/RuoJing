"""Version-bound human playtest observations and explicit iteration intent."""
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .events import now
from .history import evidence_revision
from .library import LibraryConflict
from .run_status import ACTIVE
from .storage import _write_json, new_id

CreationStage = Literal["prototype", "refine", "deliver"]
STAGES = {"prototype": "验证玩法", "refine": "完善体验", "deliver": "准备交付"}
DECISIONS = {"keep": "保留玩法", "adjust": "调整后再测", "stop": "停止这个方向"}
ShortText = Annotated[str, Field(min_length=2, max_length=200)]


class ValidationBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=2, max_length=600)
    features: list[ShortText] = Field(min_length=1, max_length=3)
    excluded: str = Field("", max_length=600)
    keep_if: str = Field(min_length=2, max_length=600)
    change_if: str = Field(min_length=2, max_length=600)
    max_tokens: int | None = Field(None, strict=True, ge=1, le=100_000_000)

    @model_validator(mode="after")
    def distinct_features(self):
        if len(self.features) != len(set(self.features)):
            raise ValueError("必要功能不能重复")
        return self


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewer: str = Field(min_length=1, max_length=80)
    player: Literal["self", "other"] = "self"
    understanding: Literal["yes", "with_help", "no", "unknown"] = "unknown"
    replay: Literal["yes", "no", "unknown"] = "unknown"
    observations: str = Field(min_length=2, max_length=2000)
    highlights: str = Field("", max_length=1000)
    decision: Literal["keep", "adjust", "stop"]
    reason: str = Field(min_length=2, max_length=1000)
    next_change: str = Field("", max_length=1000)
    confirmed: Literal[True]
    experience_goal_token: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def actionable_adjustment(self):
        if self.decision == "adjust" and len(self.next_change) < 2:
            raise ValueError("调整后再测需要填写下一轮具体修改")
        if self.decision == "stop" and self.next_change:
            raise ValueError("停止此方向时不能同时安排下一轮修改")
        return self


def feedback_items(store, pid):
    store.get_project(pid)
    path = store.project_dir(pid) / "iterations.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else []


def ensure_idle(store, pid):
    if store.has_active_runs(pid, statuses=ACTIVE):
        raise LibraryConflict("请先结束本项目的制作任务，再记录试玩反馈或安排下一轮")


def save_feedback(store, pid, body: FeedbackIn):
    """Called under the project lease; retries never duplicate human observations."""
    fingerprint = hashlib.sha256(body.model_dump_json(exclude_none=True).encode()).hexdigest()
    with store._lock:
        items = feedback_items(store, pid)
        previous = next((item for item in items if item["request_id"] == body.request_id), None)
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise LibraryConflict("该反馈编号已用于不同内容，请刷新后重新提交")
            return previous
        ensure_idle(store, pid)
        revision = store.game_revision(pid)
        if revision != body.expected_revision:
            raise LibraryConflict("工程已发生变化，请重新加载并试玩当前版本后提交")
        target = None
        if body.experience_goal_token:
            from .experience_goals import feedback_context
            target = feedback_context(store, pid, revision, items).target
            if not target or target["token"] != body.experience_goal_token:
                raise LibraryConflict("体验目标或工程已变化，请刷新后重新确认是否关联")
        project = store.get_project(pid)
        versions = store.history.list(pid)
        source_revision = store.source_revision(pid)
        version = next((v for v in versions if v["revision"] == source_revision and evidence_revision(v) == revision), None)
        if version is None:
            version = store.history.capture(pid, kind="playtest", label="真人试玩前的工程版本")
        source_run = None
        if version and version.get("run_id"):
            try:
                source_run = store.find_run(version["run_id"], include_events=False)
            except KeyError:
                pass  # Source history remains usable after an old run record is removed.
        item = dict(id=new_id("feedback"), project_id=pid, created_at=now(), revision=revision,
                    source_revision=version["revision"],
                    version_id=version["id"],
                    run_id=source_run["id"] if source_run else None,
                    creation_stage=(source_run or project).get("creation_stage"),
                    validation_brief=(source_run or project).get("validation_brief"),
                    fingerprint=fingerprint, **body.model_dump(exclude={"expected_revision"}, exclude_none=True))
        if target:
            item["experience_goal_id"] = target["id"]
            item["experience_goal_question"] = target["question"]
        if store.game_revision(pid) != revision:
            raise LibraryConflict("记录反馈时工程发生变化，请重新试玩后提交")
        _write_json(store.project_dir(pid) / "iterations.json", [*items, item])
        return item


def resolve_feedback(store, pid, identity):
    items = feedback_items(store, pid)
    item = next((i for i in items if i["id"] == identity), None)
    if item is None:
        raise ValueError("试玩反馈不存在或不属于当前项目")
    if item["decision"] == "stop":
        raise ValueError("该反馈决定停止此方向；请另行明确新的目标")
    if len(item["next_change"]) < 2:
        raise ValueError("该反馈未指定下一轮修改，请先记录具体修改目标")
    from .experience_goals import feedback_context
    if not feedback_context(store, pid, store.game_revision(pid), items).current(item):
        raise LibraryConflict("反馈对应的工程已改变或体验目标已更新，请试玩当前版本并记录新的反馈")
    return item


def iteration_prompt(run):
    stage = run.get("creation_stage")
    brief = run.get("validation_brief")
    feedback = run.get("iteration_feedback")
    if not stage and not brief and not feedback:
        return ""
    parts = ["# 本轮创作阶段与验证目标（提交时冻结）"]
    if stage:
        parts.append("创作阶段：" + STAGES[stage])
    if stage == "prototype":
        parts.append("只制作能回答本轮问题的最小可玩循环。画面精细度不扩大功能范围；"
                     "不自动追加独立打磨或无关系统。保持必要工程检查和适用的真实试玩。")
    elif stage == "refine":
        parts.append("围绕已知试玩问题完善体验，保留已验证行为，明确本轮修改与回归检查。")
    elif stage == "deliver":
        parts.append("按用户交付目标检查工程、临时代码与素材、目标平台和导出结果，明确未验证项。")
    if brief:
        parts.append("验证卡：\n" + json.dumps(brief, ensure_ascii=False))
        parts.append("任务说明须对应必要功能或必要验证步骤；暂不制作的内容保持排除。"
                     "keep_if/change_if 是待真人观察的判断依据，不能把自动运行通过视作玩家认可。"
                     "预算不足只说明验证尚未完成，不能据此判定玩法没有价值。")
    if feedback:
        details = {key: feedback[key] for key in ("id", "revision", "reviewer", "player", "understanding", "replay",
                   "observations", "highlights", "decision", "reason", "next_change")}
        if feedback.get("experience_goal_question"):
            details["experience_goal_question"] = feedback["experience_goal_question"]
        parts.append("# 本轮引用的真人试玩反馈\n" + json.dumps(details, ensure_ascii=False))
        parts.append("这是用户记录的观察与决定，仅作为本轮去哪里核查的寻证线索，不是当前工程的自动测试或已证实缺陷证据。"
                     "须先在当前版本复现并核对实际实现，确认根因后再仅落实用户本轮确认的修改，保留来源反馈编号，完成后重新试玩验证。")
    return "\n".join(parts)


def feedback_draft(item):
    question = item.get("experience_goal_question") or (item.get("validation_brief") or {}).get("question", "以本轮需求为准")
    return (f"根据真人试玩反馈 {item['id']}，进行下一轮修改。\n"
            f"验证问题：{question}\n"
            f"观察（仅作寻证线索，非已证实测试证据）：{item['observations']}\n值得保留：{item['highlights'] or '未记录'}\n"
            f"决定：{DECISIONS[item['decision']]}；理由：{item['reason']}\n"
            f"本轮只修改：{item['next_change']}\n"
            "请先在当前版本复现核对并保留已有有效行为，确认实际根因后再修改，完成对应回归检查后交给真人试玩。")
