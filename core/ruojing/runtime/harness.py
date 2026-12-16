"""Versioned prompt/role configuration, frozen independently for each run.

The editable surface is deliberately small: roles, shared prose and engine guides.
Tool implementations, permission enforcement and scheduling remain runtime code.
"""
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..capabilities import ENGINE_IDS, ROLE_IDS, SPECIALIST_SPECS
from .roles import ROLES_DIR, Role, load_roles, shared_prompt
from .tool_guides import ToolGuide, read_book
from .hooks import HookRule, hooks
from .peer_review import PeerReviewConfig
from .permissions import PermissionRule

HARNESS_ID = r"^[a-z][a-z0-9_-]{0,63}$"
ENGINE_ROLES = frozenset({"godot_engineer", "web_engineer", "dsl_engineer", "engine_engineer", "architect", "sound_designer",
                          "vfx_engineer", "motion_designer", "qa", "playtester"})


def role_guide(text: str, engine: str, dimension: str, role: str) -> str:
    """Keep shared contracts, omitting only known rendering recipes irrelevant to this role."""
    if engine != "web" or role not in {"playtester", "web_engineer"}:
        return text
    sections = re.split(r"(?m)(?=^#{1,2} )", text)
    recipes = {"## 2D（Canvas 2D）": "2d", "## 3D（three.js）": "3d"}
    return "".join(section for section in sections
                   if not (target := recipes.get(section.partition("\n")[0].rstrip()))
                   or (role == "web_engineer" and target == dimension))


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class HarnessCaps(BaseModel):
    model_config = ConfigDict(extra="forbid")
    static_chars: int = Field(16000, strict=True, ge=1, le=200000)
    static_tokens: int = Field(24000, strict=True, ge=1, le=200000)


class HarnessManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1, 2] = 2
    id: str = Field(pattern=HARNESS_ID)
    caps: HarnessCaps = Field(default_factory=HarnessCaps)


class StageBudgetRatios(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verification_reserve: float = Field(strict=True, ge=0, le=0.5)
    repair_reserve: float = Field(strict=True, ge=0, le=0.5)

    @model_validator(mode="after")
    def leaves_build_share(self):
        if self.verification_reserve + self.repair_reserve >= 1:
            raise ValueError("阶段预算须为制作保留额度")
        return self


class HarnessContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1, 2] = 2
    shared_md: str = Field(min_length=1)
    roles: dict[str, Role]
    guides: dict[str, str]
    caps: HarnessCaps = Field(default_factory=HarnessCaps)
    tool_guides: dict[str, ToolGuide] = Field(default_factory=dict)
    hooks: list[HookRule] = Field(default_factory=list, max_length=32)
    permission_rules: list[PermissionRule] = Field(default_factory=list, max_length=128)
    peer_review: PeerReviewConfig = Field(default_factory=PeerReviewConfig)
    stage_budget: StageBudgetRatios | None = None
    web_route: Literal["auto", "engine", "html"] | None = None

    @model_validator(mode="after")
    def complete(self):
        if self.version == 1 and (self.tool_guides or self.hooks or self.permission_rules or self.stage_budget or self.web_route
                                  or self.peer_review != PeerReviewConfig()):
            raise ValueError("工具指南、Hook 和互评配置需要 Harness v2")
        hooks.validate([rule.model_dump() for rule in self.hooks])
        if self.roles.keys() not in (ROLE_IDS, ROLE_IDS - SPECIALIST_SPECS.keys()):
            raise ValueError("harness 必须包含全部内置角色或完整的历史基础阵容：" + ", ".join(sorted(ROLE_IDS)))
        for identity, role in self.roles.items():
            if identity != role.id or not role.prompt.strip() or not role.name.strip():
                raise ValueError(f"角色 {identity} 的 id、名称或正文无效")
            if not set(role.engines) <= ENGINE_IDS:
                raise ValueError(f"角色 {identity} 包含未知引擎")
        if not self.shared_md.strip():
            raise ValueError("共享提示词不能为空")
        from ..engines import ENGINE_TYPES
        expected = {f"{name}/{dimension}" for name, engine in ENGINE_TYPES.items() for dimension in engine.dimensions}
        if set(self.guides) != expected or any(not text.strip() for text in self.guides.values()):
            raise ValueError("harness 的引擎指南缺失、为空或包含未知引擎/维度")
        return self


class LifecycleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    hooks: list[HookRule] = Field(default_factory=list, max_length=32)
    permission_rules: list[PermissionRule] = Field(default_factory=list, max_length=128)
    peer_review: PeerReviewConfig = Field(default_factory=PeerReviewConfig)


@dataclass(frozen=True)
class HarnessSnapshot:
    id: str
    _content: str  # Immutable serialized content; callers only receive detached copies.

    @classmethod
    def create(cls, identity, content):
        if not isinstance(identity, str) or not re.fullmatch(HARNESS_ID, identity):
            raise ValueError("harness id 须为小写字母开头的字母、数字、下划线或连字符，最多 64 字符")
        value = HarnessContent.model_validate(content).model_dump(mode="json")
        # Optional policies do not change the checksums of historical snapshots.
        for key in ("stage_budget", "web_route"):
            if value[key] is None:
                value.pop(key)
        if not value["permission_rules"]:
            value.pop("permission_rules")
        if value["version"] == 1:
            # Preserve the canonical v1 bytes and checksum for historical runs.
            for key in ("tool_guides", "hooks", "peer_review"):
                value.pop(key)
        return cls(identity, canonical(value))

    @classmethod
    def restore(cls, data):
        try:
            snapshot = cls.create(data["id"], data["content"])
            if snapshot.sha256 != data["sha256"]:
                raise ValueError("harness 快照校验和不匹配")
            return snapshot
        except (KeyError, TypeError) as error:
            raise ValueError("harness 快照不完整") from error

    @property
    def sha256(self):
        # A display-name change alone does not create a different behavioral variant.
        return hashlib.sha256(self._content.encode("utf-8")).hexdigest()

    @property
    def content(self):
        return json.loads(self._content)

    @property
    def roles(self):
        return {key: Role(**value) for key, value in self.content["roles"].items()}

    @property
    def shared_md(self):
        return self.content["shared_md"]

    @property
    def tool_guides(self):
        return self.content.get("tool_guides", {})

    def guide(self, engine, dimension):
        return self.content["guides"][f"{engine}/{dimension}"]

    def to_dict(self):
        return dict(id=self.id, sha256=self.sha256, content=self.content)


def load_harness(identity=None, *, directory: Path | None = None, roles=None, engines=None):
    """Load bundled defaults or a materialized bundle. No model or service is started."""
    from ..engines import create_engines
    engines = engines if engines is not None else create_engines(None)
    if directory is None:
        if identity not in (None, "default"):
            raise ValueError("非默认 harness 需要指定目录")
        manifest = HarnessManifest(id="default")
        role_map = roles if roles is not None else load_roles()
        shared = shared_prompt()
        guides = {f"{name}/{dimension}": engine.guide(dimension)
                  for name, engine in engines.items() for dimension in engine.dimensions}
    else:
        directory = Path(directory)
        if (directory / "snapshot.json").is_file():
            snapshot = HarnessSnapshot.restore(json.loads((directory / "snapshot.json").read_text("utf-8")))
            if identity is not None and snapshot.id != identity:
                raise ValueError(f"目录中的 harness id 为 {snapshot.id}，与请求 {identity} 不一致")
            return snapshot
        manifest = HarnessManifest.model_validate_json((directory / "harness.json").read_text("utf-8-sig"))
        if identity is not None and manifest.id != identity:
            raise ValueError(f"目录中的 harness id 为 {manifest.id}，与请求 {identity} 不一致")
        role_map = load_roles(directory / "roles")
        shared = shared_prompt(directory / "roles")
        guides = {f"{name}/{dimension}": (directory / "guides" / f"{name}-{dimension}.md").read_text("utf-8")
                  for name, engine in engines.items() for dimension in engine.dimensions}
    extra = {}
    if manifest.version == 2:
        root = directory if directory is not None else ROLES_DIR.parent
        lifecycle = LifecycleConfig.model_validate_json((root / "lifecycle.json").read_text("utf-8-sig"))
        extra = dict(tool_guides=read_book(root / "tool-guides.json").model_dump()["guides"],
                     hooks=[rule.model_dump() for rule in lifecycle.hooks], peer_review=lifecycle.peer_review.model_dump(),
                     permission_rules=[rule.model_dump() for rule in lifecycle.permission_rules])
    return HarnessSnapshot.create(manifest.id, dict(version=manifest.version, shared_md=shared,
        roles={k: asdict(v) for k, v in role_map.items()}, guides=guides, caps=manifest.caps.model_dump(), **extra))


def export_default(directory: Path, identity: str):
    """Create a complete editable bundle; never overwrite an existing directory."""
    manifest = HarnessManifest(id=identity)
    if identity == "default":
        raise ValueError("default 保留给内置配置，请为变体选择其他名称")
    snapshot = load_harness()
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "roles").mkdir()
    (directory / "guides").mkdir()
    for path in sorted(ROLES_DIR.glob("*.md")):
        (directory / "roles" / path.name).write_text(path.read_text("utf-8"), encoding="utf-8", newline="\n")
    for key, text in snapshot.content["guides"].items():
        (directory / "guides" / (key.replace("/", "-") + ".md")).write_text(text, encoding="utf-8", newline="\n")
    for name in ("tool-guides.json", "lifecycle.json"):
        (directory / name).write_text((ROLES_DIR.parent / name).read_text("utf-8"), encoding="utf-8", newline="\n")
    (directory / "harness.json").write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")


def runtime_fingerprint():
    """Source identity, separate from editable text and from an evaluation suite."""
    root = Path(__file__).resolve().parents[1]
    code = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        code.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        code.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return code.hexdigest()


def web_runtime_files():
    """Additional comparison evidence, separate from the Python resume check."""
    root = Path(__file__).resolve().parents[1]
    files = [root / name for name in ("game_probe.js", "key_source_probe.js", "engines/scripts/web_navigation.cjs")]
    files.extend(path for path in (root / "engines/vendor").glob("ruojing-*") if path.suffix in {".js", ".css"})
    hashes = {}
    for path in sorted(files):
        try:
            value = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            value = None
        hashes[path.relative_to(root).as_posix()] = value
    return hashes


def web_runtime_fingerprint(files):
    # A snapshot with unreadable probes cannot establish comparability.
    if not files.get("engines/vendor/ruojing-bootstrap.js") or not all(files.values()):
        return None
    return digest(files)


def experiment_config(run, llm):
    """Use an allow-list. Provider settings, prompts and paths never enter the card."""
    from ..agent_features import AGENT_FEATURES

    settings = run.get("runtime_settings", {})
    policy = run.get("game_production") or {}
    return dict(version=1,
                model={k: llm[k] for k in ("model", "vision_model", "protocol", "reasoning_effort",
                                           "temperature", "max_tokens") if k in llm},
                switches={k: settings.get(k, spec.default) for k, spec in AGENT_FEATURES.items()
                          if spec.stage not in ("已移除", "弃用")},
                active={k: v for k, v in policy.items() if type(v) is bool},
                limits={k: settings[k] for k in ("max_run_tokens", "max_task_seconds", "max_task_output_tokens",
                                                 "budget_cost_weighted") if k in settings},
                execution={k: run.get(k) for k in ("mode", "runtime", "quality", "creation_stage", "production_route")})
