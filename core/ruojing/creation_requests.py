"""Durable admission for project creation and local attachment uploads.

The receipt reserves an identity and path before effects. It lives outside the
project so deleting a resource never turns a retry into a new creation.
"""
import json
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import NotRequired, TypedDict

from .events import now
from .iteration import CreationStage, ValidationBrief
from .quality import PROFILES, Quality
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, _atomic_write, _write_json, content_revision, new_id, safe_join


RequestId = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")]


class ProjectDetails(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=4000)


class ProjectIn(ProjectDetails):
    plugin_type: str | None = Field(None, pattern=r"^plug_[a-f0-9]{12}/[a-z][a-z0-9_-]{0,39}$")
    engine: Literal["godot", "web", "dsl", "aot", "wechat", "android", "cocos", "unity", "unreal"]
    dimension: Literal["2d", "3d"]
    quality: Quality | None = None
    parent_directory: str | None = Field(None, max_length=2000)
    creation_stage: CreationStage = "prototype"
    validation_brief: ValidationBrief | None = None
    request_id: RequestId | None = None


class ProjectRecord(TypedDict):
    id: str
    name: str
    engine: str
    dimension: Literal["2d", "3d"]
    description: str
    created_at: str
    updated_at: str
    preview_url: str | None
    directory: NotRequired[str]
    workspace_path: NotRequired[str | None]
    source: NotRequired[Literal["created", "existing"]]
    quality: NotRequired[Quality]
    creation_stage: NotRequired[CreationStage]


class CreationConflict(FileConflictError):
    pass


def _fingerprint(payload):
    return content_revision(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                       separators=(",", ":")).encode("utf-8"))


def _valid_resource(operation, resource, payload):
    if not isinstance(resource, dict):
        return False
    identity = resource.get("id")
    prefix = "prj" if operation == "project" else "ast"
    if not isinstance(identity, str) or not re.fullmatch(prefix + r"_[a-f0-9]{12}", identity):
        return False
    if operation == "project":
        fields = ("name", "engine", "dimension", "description", "quality", "created_at", "updated_at", "source")
        return (all(isinstance(resource.get(field), str) for field in fields)
                and resource["engine"] and resource["dimension"] in {"2d", "3d"}
                and resource["quality"] in PROFILES
                and resource["source"] in {"created", "existing"}
                and (resource.get("workspace_path") is None or
                     isinstance(resource["workspace_path"], str) and bool(resource["workspace_path"])))
    folder = {"image": "images", "model": "models", "video": "videos"}.get(payload["kind"], "files")
    relative = f"assets/{folder}/{identity}{Path(payload['name']).suffix.lower()}"
    preview = str(Path(relative).with_name(identity + "_preview.png")).replace("\\", "/") if payload["preview_sha256"] else None
    return (resource.get("path") == relative and resource.get("preview") == preview
            and isinstance(resource.get("created_at"), str) and bool(resource["created_at"]))


@contextmanager
def _request(storage, operation, request_id, payload, *, project_id=None):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", request_id):
        raise ValueError("请求编号无效")
    key = _fingerprint([operation, project_id, request_id])
    root = storage.root.parent / "runtime" / "creation_requests"
    with storage._lock:
        try:
            lease = RunLease(root)
        except RecoveryRequired as error:
            raise CreationConflict("创建或上传请求正在由另一核心进程处理，请稍后重试原请求") from error
        try:
            path = root / f"{key}.json"
            fingerprint = _fingerprint(payload)
            record = None
            if path.exists():
                try:
                    record = json.loads(path.read_text("utf-8"))
                    phases = ({"reserved", "materializing", "registered", "scaffolding", "installing_starter", "done"}
                              if operation == "project" else {"reserved", "materializing", "registering", "done"})
                    if (type(record["schema"]) is not int or record["schema"] != 1 or record["operation"] != operation
                            or record.get("project_id") != project_id or not isinstance(record["resource"], dict)
                            or not re.fullmatch(r"[a-f0-9]{64}", record["fingerprint"])
                            or record["phase"] not in phases):
                        raise ValueError("请求记录不完整")
                except (ValueError, KeyError, TypeError, OSError) as error:
                    raise CreationConflict("请求记录无法读取，已停止重复创建；请检查本地运行数据") from error
                if record["fingerprint"] != fingerprint:
                    raise CreationConflict("该请求编号已用于不同内容，请使用新的请求编号")
                if not _valid_resource(operation, record["resource"], payload):
                    raise CreationConflict("请求记录无法读取，已停止重复创建；请检查本地运行数据")

            def save(resource=None, phase=None):
                nonlocal record
                record = {**(record or dict(schema=1, operation=operation, project_id=project_id,
                                            fingerprint=fingerprint, phase="reserved")),
                          **({"resource": resource} if resource is not None else {}),
                          **({"phase": phase} if phase is not None else {})}
                _write_json(path, record)

            yield key, record, save
        finally:
            lease.close()


def create_project(services, payload, request_id):
    storage = services.storage
    with _request(storage, "project", request_id, payload) as (key, record, save):
        if record is None:
            fields = dict(payload)
            reference = fields.pop("plugin_type", None)
            starter = services.library.project_type(reference) if reference else None
            if starter and (starter["engine"], starter["dimension"]) != (fields["engine"], fields["dimension"]):
                raise ValueError("项目引擎或维度与所选插件类型不符")
            fields["quality"] = fields.get("quality") or services.settings.get("creation.quality", "high")
            if fields.get("parent_directory") is None:
                fields["parent_directory"] = services.settings.get("creation.project_directory", "")
            project = storage.prepare_project(**fields)
            if starter:
                project["plugin_type"] = {"id": reference, "name": starter["name"]}
                project["starter_files"] = starter["files"]
            save(project)
            phase = "reserved"
        else:
            project, phase = record["resource"], record["phase"]
        pid = project["id"]
        directory = storage.project_dir(pid)
        if (directory / "project.json").is_file():
            current = storage.get_project(pid)
            if (current.get("workspace_path") != project.get("workspace_path")
                    or current["engine"] != project["engine"] or current["dimension"] != project["dimension"]):
                raise CreationConflict("原项目已改变所属目录或类型，请检查原项目")
            if phase == "done":
                return current
            if phase == "installing_starter":
                return _install_starter(services, project, save)
            if phase == "scaffolding":
                # Web refresh_preview is the final scaffold step. Its saved URL
                # confirms completion without copying vendor files again.
                if (current.get("plugin_type_ready") or
                        (not project.get("plugin_type") and current["engine"] == "web"
                         and current.get("preview_url") == f"/play/{pid}/index.html"
                         and (storage.game_dir(pid) / "index.html").is_file())):
                    save(phase="done")
                    return current
                raise CreationConflict("工程已创建，但初始化结果尚不明确；请打开原项目检查，不会重新写入工程")
        elif phase in {"registered", "scaffolding", "installing_starter", "done"}:
            raise CreationConflict("该请求创建的项目已删除，不会通过重试重新创建")
        else:
            if phase != "reserved" and not directory.is_dir():
                raise CreationConflict("项目创建结果无法确认，不会另建副本；请检查原保存位置")
            save(phase="materializing")
            try:
                metadata = {k: v for k, v in project.items() if k != "starter_files"}
                storage.materialize_project(metadata, request_key=key, resume=phase != "reserved")
            except FileConflictError as error:
                raise CreationConflict(str(error)) from error
        # A completed registration remains durable if scaffolding or the HTTP response fails.
        save(phase="registered")
        save(phase="scaffolding")
        services.ensure_scaffold(pid)
        if "starter_files" in project:
            baseline = {}
            for name in project["starter_files"]:
                try:
                    baseline[name] = storage.game_file_digest(pid, name)[0]
                except FileNotFoundError:
                    baseline[name] = None
            project["starter_baseline"] = baseline
            save(project, phase="installing_starter")
            return _install_starter(services, project, save)
        save(phase="done")
        return storage.get_project(pid)


def _install_starter(services, project, save):
    pid = project["id"]
    storage = services.storage
    if not storage.get_project(pid).get("plugin_type_ready"):
        writes = [(name, content.encode("utf-8"), project["starter_baseline"][name])
                  for name, content in project["starter_files"].items()]
        try:
            storage.write_game_files(pid, writes, allow_identical=True)
        except FileConflictError as error:
            raise CreationConflict(str(error)) from error
        services.refresh_preview(pid)
        storage.update_project(pid, plugin_type_ready=True)
    save(phase="done")
    return storage.get_project(pid)


def _matching_file(path, data):
    if path.exists():
        if not path.is_file() or content_revision(path.read_bytes()) != content_revision(data):
            raise CreationConflict("预留的附件文件已改变，已停止覆盖；请检查原资产")
    else:
        _atomic_write(path, data)


def _existing_upload(storage, pid, resource, content, preview_data):
    try:
        asset = storage.get_asset(pid, resource["id"])
        target = safe_join(storage.project_dir(pid), resource["path"])
        if asset["path"] != resource["path"] or not target.is_file() or content_revision(target.read_bytes()) != content_revision(content):
            raise ValueError("资产内容已改变")
        if preview_data is not None:
            preview = safe_join(storage.project_dir(pid), resource["preview"])
            if not preview.is_file() or content_revision(preview.read_bytes()) != content_revision(preview_data):
                raise ValueError("预览已改变")
        return asset
    except (KeyError, ValueError, OSError) as error:
        raise CreationConflict("该请求的附件已删除或改变，不会重新上传；请检查原资产") from error


def upload_asset(storage, pid, request_id, *, name, kind, content, source, metadata, preview_data=None):
    payload = dict(name=name, kind=kind, sha256=content_revision(content), source=source, metadata=metadata,
                   preview_sha256=content_revision(preview_data) if preview_data is not None else None)
    with _request(storage, "upload", request_id, payload, project_id=pid) as (_, record, save):
        storage.get_project(pid)
        if record is None:
            identity = new_id("ast")
            folder = {"image": "images", "model": "models", "video": "videos"}.get(kind, "files")
            relative = f"assets/{folder}/{identity}{Path(name).suffix.lower()}"
            resource = dict(id=identity, path=relative, created_at=now(),
                            preview=str(Path(relative).with_name(identity + "_preview.png")).replace("\\", "/")
                            if preview_data is not None else None)
            save(resource)
            phase = "reserved"
        else:
            resource, phase = record["resource"], record["phase"]
        if phase in {"registering", "done"}:
            asset = _existing_upload(storage, pid, resource, content, preview_data)
            save(phase="done")
            return asset, False
        save(phase="materializing")
        path = safe_join(storage.project_dir(pid), resource["path"])
        _matching_file(path, content)
        preview = safe_join(storage.project_dir(pid), resource["preview"]) if preview_data is not None else None
        if preview is not None:
            _matching_file(preview, preview_data)
        # If a crash occurs during index publication, only a present matching asset
        # can establish success. An absent entry could have been deliberately removed.
        save(phase="registering")
        asset = storage.add_asset(pid, kind, path, name=name, source=source, preview=preview, meta=metadata,
                                  identity=resource["id"], created_at=resource["created_at"])
        save(phase="done")
        return asset, True
