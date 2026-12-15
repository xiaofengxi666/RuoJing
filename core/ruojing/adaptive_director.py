"""A creator-approved, reversible Web game module. Player consent is separate."""
import json
from contextlib import closing
from html.parser import HTMLParser
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .director_api import ASSETS, CreativePreview, _operation
from .example_tuning import TuningRevision
from .game_tuning import head_version, read_tuning
from .history import evidence_revision
from .history_api import storage
from .iteration import ensure_idle
from .runtime.rollout import RunLease
from .storage import FileConflictError, content_revision
from .verification import assert_revision

router = APIRouter(prefix="/api/projects/{pid}/adaptive-director", tags=["game-tuning"])
ENTRY = "index.html"
FILE = "ruojing-director.js"
TAG = '<script defer src="ruojing-director.js" data-ruojing-director="1"></script>'
PREFIX = "// RuoJing adaptive v1 "
PLACEHOLDER = "__RUOJING_DIRECTOR_CONFIG__"
# Exact normalized bodies of older releases that can be updated or removed.
LEGACY_TEMPLATES = frozenset({
    "b586cd8b243810c259bf8383b3c8ef05939809d84885055790ae1c40f22ff158",
    "c518c4e2c6c886bb64a14de56e9bb2e58e8fdee25637282bab46ed9ca2971ace",
})


class Hints(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    clarity: str = Field(min_length=1, max_length=140)
    strategy: str = Field(min_length=1, max_length=140)
    execution: str = Field(min_length=1, max_length=140)


class Assist(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    value: float = Field(strict=True)


class DirectorPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source: Literal["event", "inspect"]
    threshold: int = Field(ge=1, le=8, strict=True)
    pace: float = Field(ge=1, le=1.5, strict=True)
    hints: Hints
    assist: Assist | None = None
    aid_delay: int = Field(0, ge=0, le=5, strict=True)
    aid_causes: list[Literal["clarity", "strategy", "execution"]] = Field(
        default_factory=lambda: ["clarity", "strategy", "execution"], min_length=1, max_length=3)
    signals: dict[Literal["resource", "challenge", "music", "event", "story"], float] = Field(default_factory=dict)

    @field_validator("signals", mode="before")
    @classmethod
    def supported_signals(cls, value):
        if not isinstance(value, dict) or any(type(v) not in (int, float) or not .5 <= v <= 1.5 for v in value.values()):
            raise ValueError("局内调节倍率须在 0.5 和 1.5 之间。")
        return value

    @field_validator("aid_causes")
    @classmethod
    def distinct_causes(cls, causes):
        if len(set(causes)) != len(causes):
            raise ValueError("辅助原因不能重复。")
        return causes


class DirectorChange(TuningRevision):
    policy: DirectorPolicy


class DirectorInfo(BaseModel):
    revision: str
    installed: DirectorPolicy | None


class _InsertionPoint(HTMLParser):
    def __init__(self):
        super().__init__()
        self.position = None

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "body"} and not self.position:
            self.position = self.getpos(), len(self.get_starttag_text())


def _add(page):
    parser = _InsertionPoint()
    parser.feed(page)
    if not parser.position:
        # An HTML fragment still needs its original doctype ahead of scripts.
        stripped = page.lstrip("\ufeff \t\r\n")
        start = len(page) - len(stripped)
        offset = start + (stripped.find(">") + 1 if stripped.lower().startswith("<!doctype") else 0)
    else:
        (line, column), size = parser.position
        offset = sum(len(item) + 1 for item in page.split("\n")[:line - 1]) + column + size
    return page[:offset] + TAG + page[offset:]


def _encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _render(data):
    encoded = _encode(data)
    template = (ASSETS / "adaptive.js").read_text("utf-8")
    return (PREFIX + encoded + "\n" + template.replace(PLACEHOLDER, encoded)).encode()


def _generated(script, data):
    if script == _render(data):
        return True
    encoded = _encode(data)
    header = (PREFIX + encoded + "\n").encode()
    body = script[len(header):]
    if not script.startswith(header) or body.count(encoded.encode()) != 1:
        return False
    return content_revision(body.replace(encoded.encode(), PLACEHOLDER.encode())) in LEGACY_TEMPLATES


def _build(store, pid, policy):
    data = policy.model_dump(exclude_unset=True)
    if policy.assist:
        document, _, _ = read_tuning(store, pid)
        assist = policy.assist
        document.with_values({assist.id: assist.value})
        parameter = next(p for p in document.parameters if p.id == assist.id)
        if parameter.value == assist.value:
            raise ValueError("辅助值需要与原值不同。")
        data["assist"].update(original=parameter.value, name=parameter.name)
    return _render(data)


def _current(store, pid, revision):
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("局内导演目前支持带 index.html 的 Web 游戏。")
    ensure_idle(store, pid)
    assert_revision(store, pid, revision)
    try:
        raw, _ = store.read_game_bytes_snapshot(pid, ENTRY)
    except FileNotFoundError:
        raise ValueError("请先创建 Web 试玩入口 index.html。") from None
    page = raw.decode("utf-8")
    try:
        script, _ = store.read_game_bytes_snapshot(pid, FILE)
    except FileNotFoundError:
        script = None
    installed = None
    if script is not None or FILE in page or "data-ruojing-director" in page:
        conflict = "检测到同名文件或手工修改的导演模块。请先在工程中核对入口和脚本，未进行覆盖。"
        if (not script or not script.startswith(PREFIX.encode()) or len(script) > 64000
                or page.count(TAG) != 1 or page.count(FILE) != 1):
            raise FileConflictError(conflict)
        try:
            data = json.loads(script.split(b"\n", 1)[0][len(PREFIX):])
            if not isinstance(data, dict) or not _generated(script, data):
                raise ValueError
            if data.get("assist") is not None:
                data["assist"].pop("original")
                data["assist"].pop("name")
            installed = DirectorPolicy.model_validate(data)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise FileConflictError(conflict) from None
    return DirectorInfo(revision=revision, installed=installed), raw, script


@router.get("", response_model_exclude_unset=True)
def get_policy(request: Request, pid: str) -> DirectorInfo:
    with _operation():
        store = storage(request, pid)
        with store._lock:
            return _current(store, pid, store.game_revision(pid))[0]


@router.post("/preview")
def preview(request: Request, pid: str, body: DirectorChange) -> CreativePreview:
    with _operation():
        store = storage(request, pid)
        with store._lock:
            _, raw, old = _current(store, pid, body.expected_revision)
            script = _build(store, pid, body.policy)
            edits = {FILE: script} if old else {ENTRY: _add(raw.decode()).encode()}
            frozen = request.app.state.services.preview.snapshot(pid, ENTRY, request.state.creator_origin,
                overrides=edits, additions=None if old else {FILE: script})
            if frozen["revision"] != body.expected_revision:
                raise FileConflictError("工程已变化，请重新预览。")
            return CreativePreview(url=frozen["url"])


def _write(request, pid, revision, policy):
    store = storage(request, pid)
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")), store._lock:
        current, raw, old = _current(store, pid, revision)
        script = _build(store, pid, policy) if policy else None
        if old == script:
            return current
        name = "移除局内导演" if not script else "更新局内导演" if old else "安装局内导演"
        page = raw if old and script else (
            _add(raw.decode()) if script else raw.decode().replace(TAG, "", 1)).encode()
        head = head_version(store, pid)
        if not head or evidence_revision(head) != revision:
            head = store.history.capture(pid, kind="adaptive_before", label=name + "前")
        assert_revision(store, pid, revision)

        def apply(before, after, previous, updated):
            writes, deletes = [], []
            if before != after:
                writes.append((ENTRY, after, content_revision(before)))
            if updated is not None:
                writes.append((FILE, updated, content_revision(previous) if previous is not None else None))
            else:
                deletes.append((FILE, content_revision(previous)))
            store.apply_game_changes(pid, writes, deletes)

        apply(raw, page, old, script)
        try:
            version = store.history.capture(pid, kind="adaptive_director", label=name, parent_id=head["id"])
        except (OSError, ValueError):
            apply(page, raw, script, old)
            raise
    request.app.state.services.bus.publish("project.version", pid, store.history.public(version))
    return DirectorInfo(revision=evidence_revision(version), installed=policy)


@router.put("", response_model_exclude_unset=True)
def install(request: Request, pid: str, body: DirectorChange) -> DirectorInfo:
    with _operation():
        return _write(request, pid, body.expected_revision, body.policy)


@router.post("/remove")
def remove(request: Request, pid: str, body: TuningRevision) -> DirectorInfo:
    with _operation():
        return _write(request, pid, body.expected_revision, None)
