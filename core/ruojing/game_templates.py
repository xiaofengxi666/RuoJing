"""Immutable games from the built-in library or from accepted project versions."""
from io import BytesIO
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .capabilities import ENGINE_IDS
from .engines.web import MEADOW_MODULES, VENDOR_DIR
from .events import now
from .history import manifest_revision
from .library import LibraryConflict, SkillInput
from .paths import filesystem_path, sensitive_project_file
from .storage import TEXT_SUFFIXES, _atomic_write, _write_json, content_revision, new_id, safe_join, scan_text_lines
from .workspaces import WorkspaceSkillInput

MAX_TEMPLATE_BYTES = 128 * 1024 * 1024
MAX_TEMPLATE_FILES = 2000
MAX_TEMPLATES = 100
MEADOW_TEMPLATE_ID = "tpl_00000000ead0"
MEADOW_VENDOR_FILES = frozenset("vendor/" + name for name in (
    *MEADOW_MODULES, "ruojing-movement.js", "three/three.core.js", "three/three.module.js", "three/LICENSE"))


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
    target_engine: str | None = Field(default=None, min_length=1, max_length=40)
    target_dimension: Literal["2d", "3d"] | None = None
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
    kind: Literal["project", "builtin"] = "project"
    project_id: str
    project_name: str
    version_id: str
    run_id: str | None
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    accepted: bool = True

    @model_validator(mode="after")
    def check_acceptance_source(self):
        expected = self.kind == "project"
        if self.accepted != expected:
            raise ValueError("模板来源类型与验收状态不符")
        return self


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
        self.builtin_root = filesystem_path(Path(__file__).with_name("game_starters"))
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
                "size": sum(item.size for item in record.files.values()),
                "is_builtin": record.source.kind == "builtin"}

    def _builtin(self, identity):
        directory = self.builtin_root / identity
        metadata_path = directory / "template.json"
        game_root = directory / "game"
        is_link = lambda path: path.is_symlink() or getattr(path, "is_junction", lambda: False)()
        if (is_link(directory) or not metadata_path.is_file() or is_link(metadata_path)
                or not game_root.is_dir() or is_link(game_root)):
            return None
        record = TemplateRecord.model_validate_json(metadata_path.read_text("utf-8"))
        if record.id != identity or record.source.kind != "builtin":
            raise ValueError("内置模板元数据无效")
        return record

    def get(self, identity):
        path = self._directory(identity) / "template.json"
        if not path.is_file():
            builtin = self._builtin(identity)
            if builtin is not None:
                return builtin
            raise KeyError(identity)
        record = TemplateRecord.model_validate_json(path.read_text("utf-8"))
        if record.id != identity:
            raise ValueError("模板标识与目录不一致")
        return record

    def list(self):
        with self.storage._lock:
            items = [self.public(self.get(path.parent.name)) for path in self.root.glob("tpl_*/template.json")]
            for path in self.builtin_root.glob("tpl_*/template.json"):
                record = self._builtin(path.parent.name)
                if record is not None:
                    items.append(self.public(record))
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
        return {name: self._read_record_file(record, name) for name in record.files}

    def _read_record_file(self, record, name):
        entry = record.files[name]
        if record.source.kind != "builtin":
            path = safe_join(self._directory(record.id) / "game", name)
        elif record.id == MEADOW_TEMPLATE_ID and name in MEADOW_VENDOR_FILES:
            path = safe_join(VENDOR_DIR, name.removeprefix("vendor/"))
        else:
            path = safe_join(self.builtin_root / record.id / "game", name)
        if path.stat().st_size != entry.size:
            raise ValueError("模板文件大小已改变，请检查模板")
        data = path.read_bytes()
        if content_revision(data) != entry.hash:
            raise ValueError("模板文件校验失败，请检查模板")
        return data

    def ultra_reference(self):
        record = self._builtin(MEADOW_TEMPLATE_ID)
        if record is not None:
            return dict(id=record.id, name=record.name, revision=record.source.revision)

    def quality_reference_page(self, reference, name, offset, limit):
        record = self._builtin(reference["id"])
        if record is None or record.source.revision != reference["revision"]:
            raise ValueError("本次运行引用的制作模板版本不可用")
        if name == ".":
            names = sorted(name for name in record.files if not name.startswith("vendor/three/"))
            return names[offset:offset + limit], len(names)
        entry = record.files.get(name)
        if entry is None or name.startswith("vendor/three/"):
            raise ValueError("参考中没有该文件，请先读取目录")
        if PurePosixPath(name).suffix.lower() not in TEXT_SUFFIXES:
            return None, entry.size
        lines = []
        with BytesIO(self._read_record_file(record, name)) as stream:
            total = scan_text_lines(stream, entry.size, lambda _, line: lines.append(line), offset=offset, limit=limit)
        return lines, total

    def remove(self, identity):
        with self.storage._lock:
            record = self.get(identity)
            if record.source.kind == "builtin":
                raise ValueError("内置模板不能移除")
            shutil.rmtree(self._directory(identity))

    def remix_prompt(self, record, body, engine, dimension):
        fields = {item.key: item for item in record.customizations}
        if set(body.values) - fields.keys():
            raise ValueError("改造项已改变，请重新打开模板")
        changes = [f"- {fields[key].label}：{value}" for key, value in body.values.items()
                   if value and value != fields[key].default_value]
        if body.changes:
            changes.append(body.changes)
        if (engine.id, dimension) != (record.engine, record.dimension):
            source = self.services.engines[record.engine].name
            return "\n\n".join(part for part in (
                f"参考「{record.name}」的 {source} {record.dimension.upper()} 版本，"
                f"用 {engine.name} 制作 {dimension.upper()} 游戏。",
                "\n".join(changes),
                "请查阅本项目保存的原版工程与模板说明，按上述要求还原玩法、操作反馈和关卡流程，完成后校验并试玩。",
            ) if part)
        if not changes:
            return ""
        validation_note = ("来源版本的验收不代表本轮修改已经通过验收。"
                           if record.source.kind == "project"
                           else "这个内置模板只提供起始工程，复制后的项目仍需重新校验与试玩。")
        return (f"在已复制的「{record.name}」游戏工程上继续改造，保留未要求变更的玩法。\n\n"
                + "\n".join(changes) + (f"\n\n模板使用说明：\n{record.instructions}" if record.instructions else "")
                + f"\n\n完成后重新校验并试玩；{validation_note}")

    def remix(self, identity, body: TemplateRemix):
        with self.storage._lock:
            record = self.get(identity)
            engine = self.services.engines.get(body.target_engine or record.engine)
            dimension = body.target_dimension or record.dimension
            if engine is None:
                raise ValueError("请选择受支持的制作引擎")
            porting = (engine.id, dimension) != (record.engine, record.dimension)
            if porting and dimension not in engine.dimensions:
                raise ValueError(f"{engine.name} 不支持所选的 {dimension.upper()} 维度")
            prompt = self.remix_prompt(record, body, engine, dimension)
            files = self.files(record)
            parent_directory = self.services.settings.get("creation.project_directory", "")
            project = self.storage.create_project(body.name, engine.id, dimension, record.description,
                self.services.settings.get("creation.quality", "high"),
                parent_directory=parent_directory)
            pid = project["id"]
            try:
                if porting:
                    self.services.ensure_scaffold(pid)
                    with zipfile.ZipFile(self._reference_path(pid), "x") as archive:
                        for name, data in files.items():
                            archive.writestr(name, data)
                else:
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
                    source_revision=record.source.revision, source_version_id=record.source.version_id,
                    source_kind=record.source.kind, source_engine=record.engine, source_dimension=record.dimension,
                    **({"reference_archive": "template-source.zip", "instructions": record.instructions} if porting else {})))
                self.storage.history.capture(pid, kind="template", label=f"从模板创建：{record.name}")
                return dict(project=self.services.refresh_preview(pid), prompt=prompt)
            except Exception:
                self.storage.discard_project_copy(project, parent_directory)
                raise

    def _reference_path(self, pid):
        return filesystem_path(self.storage.project_dir(pid) / "template-source.zip")

    def reference_page(self, pid, name, offset, limit):
        """Page the project's frozen source without exposing it to the target engine's importer."""
        path = self._reference_path(pid)
        if not path.is_file() or path.is_symlink():
            raise ValueError("此项目没有跨引擎模板参考")
        with zipfile.ZipFile(path) as archive:
            if name == ".":
                names = sorted(archive.namelist())
                return names[offset:offset + limit], len(names)
            try:
                entry = archive.getinfo(name)
            except KeyError:
                raise ValueError("模板参考中没有该文件，请先读取目录") from None
            if PurePosixPath(name).suffix.lower() not in TEXT_SUFFIXES:
                return None, entry.file_size
            lines = []
            with archive.open(entry) as stream:
                total = scan_text_lines(stream, entry.file_size, lambda _, line: lines.append(line),
                                        offset=offset, limit=limit)
            return lines, total
