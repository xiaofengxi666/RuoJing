"""Private, immutable game templates copied from accepted source-history versions."""
import re
import shutil
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .capabilities import ENGINE_IDS
from .events import now
from .history import manifest_revision
from .library import LibraryConflict, SkillInput
from .paths import filesystem_path, sensitive_project_file
from .storage import _atomic_write, _write_json, content_revision, new_id, safe_join
from .workspaces import WorkspaceSkillInput

MAX_TEMPLATE_BYTES = 128 * 1024 * 1024
MAX_TEMPLATE_FILES = 2000
MAX_TEMPLATES = 100


class Customization(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    label: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=200)
    default_value: str = Field(default="", max_length=300)


class TemplateFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    instructions: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=6)
    customizations: list[Customization] = Field(default_factory=list, max_length=8)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, values):
        tags = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 24 for value in tags):
            raise ValueError("每个标签最多 24 个字符")
        return tags

    @model_validator(mode="after")
    def unique_customizations(self):
        if len({item.key for item in self.customizations}) != len(self.customizations):
            raise ValueError("改造项标识不能重复")
        return self


class TemplateSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_version_id: str = Field(pattern=r"^ver_[a-f0-9]{12}$")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class SkillSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^wsk_[A-Za-z0-9_]+$")
    version: int = Field(ge=1)


class TemplateCreate(TemplateFields, TemplateSelection):
    skills: list[SkillSelection] = Field(default_factory=list, max_length=20)


class TemplateRemix(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    values: dict[str, str] = Field(default_factory=dict, max_length=8)
    changes: str = Field(default="", max_length=2000)
    include_skills: bool = True

    @field_validator("values")
    @classmethod
    def bounded_values(cls, values):
        if any(len(value) > 600 for value in values.values()):
            raise ValueError("每个改造项最多 600 个字符")
        return {key: value.strip() for key, value in values.items()}


class TemplateFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    size: int = Field(ge=0, le=MAX_TEMPLATE_BYTES)


class TemplateSkill(SkillInput):
    source_id: str
    source_version: int = Field(ge=1)


class TemplateOrigin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str
    project_name: str
    version_id: str
    run_id: str | None
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    accepted: Literal[True] = True


class TemplateRecord(TemplateFields):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=r"^tpl_[a-f0-9]{12}$")
    created_at: str
    engine: str
    dimension: Literal["2d", "3d"]
    source: TemplateOrigin
    files: dict[str, TemplateFile] = Field(min_length=1, max_length=MAX_TEMPLATE_FILES)
    skills: list[TemplateSkill] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_files(self):
        if self.engine not in ENGINE_IDS:
            raise ValueError("模板使用了未知引擎")
        for name in self.files:
            parts = PurePosixPath(name).parts
            if not parts or name.startswith("/") or "\\" in name or any(part in {".", ".."} or ":" in part for part in parts):
                raise ValueError("模板文件路径无效")
        if sum(item.size for item in self.files.values()) > MAX_TEMPLATE_BYTES:
            raise ValueError("模板资源总量不能超过 128 MiB")
        if manifest_revision({name: item.model_dump() for name, item in self.files.items()}) != self.source.revision:
            raise ValueError("模板工程清单与来源版本不一致")
        return self


class GameTemplates:
    def __init__(self, services):
        self.services = services
        self.storage = services.storage
        self.root = filesystem_path(self.storage.root.parent / "templates")
        self.root.mkdir(parents=True, exist_ok=True)

    def _directory(self, identity):
        if not re.fullmatch(r"tpl_[a-f0-9]{12}", identity):
            raise KeyError(identity)
        path = self.root / identity
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("模板目录不可用")
        return path

    @staticmethod
    def public(record):
        return {**record.model_dump(exclude={"files"}), "file_count": len(record.files),
                "size": sum(item.size for item in record.files.values())}

    def get(self, identity):
        path = self._directory(identity) / "template.json"
        if not path.is_file():
            raise KeyError(identity)
        record = TemplateRecord.model_validate_json(path.read_text("utf-8"))
        if record.id != identity:
            raise ValueError("模板标识与目录不一致")
        return record

    def list(self):
        with self.storage._lock:
            items = [self.public(self.get(path.parent.name)) for path in self.root.glob("tpl_*/template.json")]
        return sorted(items, key=lambda item: (item["created_at"], item["id"]), reverse=True)

    def sources(self, pid):
        with self.storage._lock:
            project = self.storage.get_project(pid)
            versions = [version for version in self.storage.history.list(pid)
                        if version["accepted"] and version.get("run_status") == "completed"]
            skills = self.services.workspaces.get(pid)["skills"]
            return dict(project=project, versions=versions[:30], total_versions=len(versions), skills=skills)

    def source(self, pid, body: TemplateSelection):
        project = self.storage.get_project(pid)
        version = self.storage.history.get(pid, body.source_version_id)
        if version["revision"] != body.expected_revision:
            raise LibraryConflict("来源版本已改变，请重新选择")
        if not (version["accepted"] and version.get("evidence", {}).get("accepted")
                and version.get("run_status") == "completed"):
            raise ValueError("请选择已完成且验收通过的工程版本")
        files = version["files"]
        if not files or len(files) > MAX_TEMPLATE_FILES or sum(item["size"] for item in files.values()) > MAX_TEMPLATE_BYTES:
            raise ValueError("模板需包含 1–2000 个文件，资源总量不超过 128 MiB")
        if any(sensitive_project_file(name) for name in files):
            raise ValueError("该版本包含环境凭据或密钥文件，请移出工程并重新验收后再保存模板")
        return project, version

    def create(self, pid, body: TemplateCreate):
        with self.storage._lock:
            if len(list(self.root.glob("tpl_*/template.json"))) >= MAX_TEMPLATES:
                raise ValueError("最多保存 100 个模板，请先移除不再使用的模板")
            project, version = self.source(pid, body)
            available = {skill["id"]: skill for skill in self.services.workspaces.get(pid)["skills"]}
            selected, seen = [], set()
            for choice in body.skills:
                skill = available.get(choice.id)
                if not skill or skill["version"] != choice.version:
                    raise LibraryConflict("关联技能已更新或移除，请刷新后重新选择")
                if choice.id in seen:
                    raise ValueError("不能重复关联同一个技能")
                seen.add(choice.id)
                selected.append(TemplateSkill(**{key: skill[key] for key in SkillInput.model_fields
                                                 if key in skill and key != "expected_version"},
                                              source_id=choice.id, source_version=choice.version))
            identity = new_id("tpl")
            record = TemplateRecord(**{key: getattr(body, key) for key in TemplateFields.model_fields},
                id=identity, created_at=now(), engine=project["engine"], dimension=project["dimension"],
                source=TemplateOrigin(project_id=pid, project_name=project["name"], version_id=version["id"],
                    run_id=version.get("run_id"), revision=version["revision"]), files=version["files"], skills=selected)
            stage = Path(tempfile.mkdtemp(prefix=".template-", dir=self.root))
            try:
                for name, entry in version["files"].items():
                    _atomic_write(safe_join(stage / "game", name), self.storage.history.blob(pid, entry))
                _write_json(stage / "template.json", record.model_dump())
                target = self._directory(identity)
                for attempt in range(5):
                    try:
                        stage.rename(target)
                        break
                    except PermissionError as error:
                        # Match atomic file publication: Windows readers/indexers
                        # can briefly deny rename without delete-sharing handles.
                        # Retry the same staged directory, preserving a real denial.
                        if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 4:
                            raise
                        time.sleep(.02 * (2 ** attempt))
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
            return self.public(record)

    def files(self, record):
        root = self._directory(record.id) / "game"
        files = {}
        for name, entry in record.files.items():
            path = safe_join(root, name)
            if path.stat().st_size != entry.size:
                raise ValueError("模板文件大小已改变，请从来源版本重新保存模板")
            data = path.read_bytes()
            if content_revision(data) != entry.hash:
                raise ValueError("模板文件校验失败，请从来源版本重新保存模板")
            files[name] = data
        return files

    def remove(self, identity):
        with self.storage._lock:
            self.get(identity)
            shutil.rmtree(self._directory(identity))

    @staticmethod
    def remix_prompt(record, body):
        fields = {item.key: item for item in record.customizations}
        if set(body.values) - fields.keys():
            raise ValueError("改造项已改变，请重新打开模板")
        changes = [f"- {fields[key].label}：{value}" for key, value in body.values.items()
                   if value and value != fields[key].default_value]
        if body.changes:
            changes.append(body.changes)
        if not changes:
            return ""
        return (f"在已复制的「{record.name}」游戏工程上继续改造，保留未要求变更的玩法。\n\n"
                + "\n".join(changes) + (f"\n\n模板使用说明：\n{record.instructions}" if record.instructions else "")
                + "\n\n完成后重新校验并试玩；来源版本的验收不代表本轮修改已经通过。")

    def remix(self, identity, body: TemplateRemix):
        with self.storage._lock:
            record = self.get(identity)
            prompt = self.remix_prompt(record, body)
            files = self.files(record)
            project = self.storage.create_project(body.name, record.engine, record.dimension, record.description,
                self.services.settings.get("creation.quality", "high"),
                parent_directory=self.services.settings.get("creation.project_directory", ""))
            pid = project["id"]
            try:
                for name, data in files.items():
                    self.storage.write_game_bytes(pid, name, data)
                if body.include_skills:
                    for skill in record.skills:
                        fields = skill.model_dump(include=set(SkillInput.model_fields), exclude={"expected_version"})
                        fields.update(activation="on_demand")
                        self.services.workspaces.save_skill(pid, WorkspaceSkillInput(**fields), origin=dict(
                            template_id=record.id, template_name=record.name, source_skill_id=skill.source_id,
                            source_skill_version=skill.source_version, actor="user"))
                self.storage.update_project(pid, template_source=dict(id=record.id, name=record.name,
                    source_revision=record.source.revision, source_version_id=record.source.version_id))
                self.storage.history.capture(pid, kind="template", label=f"从模板创建：{record.name}")
            except Exception:
                self.storage.delete_project(pid)
                # Only the newly allocated directory is owned by this operation; never touch the source game.
                if project.get("workspace_path"):
                    directory = Path(project["workspace_path"])
                    parent = Path(self.services.settings.get("creation.project_directory", "")).resolve()
                    if directory.resolve().parent == parent and not directory.is_symlink() and not getattr(directory, "is_junction", lambda: False)():
                        shutil.rmtree(filesystem_path(directory))
                raise
            return dict(project=self.services.refresh_preview(pid), prompt=prompt)
