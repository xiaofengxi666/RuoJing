"""Move a creator's source, assets and saved work between installations."""
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .history import manifest_revision
from .history_api import storage
from .canvas_media import GENERATION_TYPES, GenerationInput
from .canvas_workflows import CanvasWorkflows
from .paths import filesystem_path
from .run_index import active_corrections, search_fields, summary
from .run_status import TERMINAL
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, _write_json

router = APIRouter(prefix="/api/projects", tags=["project-transfer"])
MANIFEST = "ruojing-project.json"
MAX_ZIP = 1024 * 1024 * 1024
MAX_CONTENT = 2 * MAX_ZIP
MAX_FILES = 100_000
MAX_MANIFEST = 32 * 1024 * 1024
CHUNK = 1024 * 1024
# Do not carry machine-local execution queues, provider profiles, leases or restore transactions.
DOCUMENTS = {"project.json", "workspace.json", "assets.json", "canvas.json", "commerce.json",
             "conversations.json", "iterations.json", "memory.json", "memory_dreams.json",
             "playtest-baselines.json", "runtime/model_imports.json", "runtime/dsl-web-build.json"}
TREES = ("assets", "history/objects", "history/versions", "runs", "character-workflows",
         "canvas-generations", "canvas-workflows",
         "runtime/rollouts", "runtime/changes", "runtime/playtests", "runtime/visual",
         "runtime/promo", "runtime/model_delivery", "runtime/character-checks", "runtime/character-frames")
HEX = re.compile(r"[0-9a-f]{64}")
RUN = re.compile(r"run_[A-Za-z0-9_-]+")
VERSION = re.compile(r"ver_[0-9a-f]{12}")
CANVAS_FILES = {"canvas-generations": re.compile(r"gen_[A-Za-z0-9_-]{1,48}\.json"),
                "canvas-workflows": re.compile(r"wf_[A-Za-z0-9_-]{1,48}\.json")}
KNOWLEDGE = "project-knowledge.json"
PENDING_PROJECT = "pending-project.json"
STORED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".mp3", ".ogg", ".mp4",
                   ".webm", ".zip", ".gz", ".7z", ".woff", ".woff2"}


def check_path(name):
    if not isinstance(name, str) or len(name) > 2000 or re.search(r'[\\:<>"|?*\x00-\x1f]', name):
        raise ValueError("归档中有无效的文件名")
    parts = name.split("/")
    if any(part in {"", ".", ".."} or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
           for part in parts):
        raise ValueError("归档中有无效的文件路径")
    return parts


def portable(name):
    parts = check_path(name)
    if name in DOCUMENTS or name == KNOWLEDGE:
        return True
    if parts[0] in CANVAS_FILES:
        return len(parts) == 2 and CANVAS_FILES[parts[0]].fullmatch(parts[1])
    if parts[0] == "knowledge-versions":
        return len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}\.txt", parts[1])
    if parts[0] == "game" and len(parts) > 1:
        return not any(part.lower() in {".git", ".svn", ".hg"} for part in parts[1:])
    if parts[:2] == ["history", "objects"]:
        return len(parts) == 3 and HEX.fullmatch(parts[2])
    if parts[:2] == ["history", "versions"]:
        return len(parts) == 3 and parts[2].endswith(".json") and VERSION.fullmatch(parts[2][:-5])
    if parts[0] == "runs":
        return len(parts) == 2 and re.fullmatch(r"run_[A-Za-z0-9_-]+\.(?:json|events\.jsonl)", parts[1])
    return any(name.startswith(tree + "/") for tree in TREES if tree not in {"history/objects", "history/versions", "runs"})


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def inventory(store, pid):
    root = filesystem_path(store.project_dir(pid))
    game = filesystem_path(store.published_game_dir(pid))
    files = {}

    def add(path, name):
        if not portable(name) or linked(path):
            return
        info = path.stat()
        if stat.S_ISREG(info.st_mode):
            files[name] = (path, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if len(files) > MAX_FILES:
                raise ValueError("归档文件数超过限制")

    def fail(error):
        raise error

    for name in DOCUMENTS:
        path = root / name
        if path.is_file() and not linked(path.parent):
            add(path, name)
    for tree in TREES:
        top = root / tree
        if linked(top) or linked(top.parent) or not top.is_dir():
            continue
        for folder, dirs, names in os.walk(top, onerror=fail):
            base = Path(folder)
            dirs[:] = [d for d in dirs if not linked(base / d)]
            for filename in names:
                path = base / filename
                if filename != ".lock" and not filename.endswith(".tmp"):
                    add(path, path.relative_to(root).as_posix())
    for relative in store.list_game_files(pid):
        add(game / relative, "game/" + relative)
    return files


def copy_bytes(source, target, size):
    digest = hashlib.sha256()
    remaining = size
    while chunk := source.read(min(CHUNK, remaining + 1)):
        remaining -= len(chunk)
        if remaining < 0:
            raise ValueError("归档文件大小发生变化")
        digest.update(chunk)
        target.write(chunk)
    if remaining:
        raise ValueError("归档文件缺少数据")
    return digest.hexdigest()


def frozen_index(run):
    context = run.get("context", {})
    for scope in (context, *context.get("task_rules", {}).values()):
        yield from (item for item in scope.get("knowledge_index", []) if "content" not in item)


def completed_canvas_record(folder, record):
    if record["status"] != "completed":
        return None
    if folder == "canvas-workflows":
        # The scheduler's executable snapshot is unnecessary for a completed workflow.
        return {**CanvasWorkflows.public(record), "created_ns": record["created_ns"], "retry_ids": []}
    return {k: v for k, v in record.items() if k != "provider_records"} | {"resumable": False}


def pack_files(archive, services, pid, files, knowledge):
    entries = {}
    root = services.storage.project_dir(pid)

    def put(name, data):
        archive.writestr(name, data)
        entries[name] = hashlib.sha256(data).hexdigest()

    def document(name, value):
        put(name, json.dumps(value, ensure_ascii=False).encode())

    for name, (source, _, size, *_) in files.items():
        folder = name.partition("/")[0]
        if name == "project.json":
            project = json.loads(source.read_bytes())
            project.pop("directory", None)
            project["workspace_path"] = None
            document(name, project)
        elif folder in CANVAS_FILES:
            record = completed_canvas_record(folder, json.loads(source.read_bytes()))
            if record is not None:
                document(name, record)
        else:
            if folder == "runs" and name.endswith(".json"):
                for item in frozen_index(json.loads(source.read_bytes())):
                    blob = f"knowledge-versions/{item['content_hash']}.txt"
                    if blob not in entries:
                        put(blob, services.library.frozen_content(item, project_dir=root).encode())
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_STORED if source.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            with source.open("rb") as reader, archive.open(entry, "w", force_zip64=True) as writer:
                entries[name] = copy_bytes(reader, writer, size)
    if knowledge:
        document(KNOWLEDGE, knowledge)
    if len(entries) > MAX_FILES or sum(entry.file_size for entry in archive.infolist()) > MAX_CONTENT:
        raise ValueError("项目归档文件数或大小超过限制")
    manifest = json.dumps(dict(format="ruojing-project", version=2, project_id=pid, files=entries), ensure_ascii=False).encode()
    if len(manifest) > MAX_MANIFEST or len({s.casefold() for s in entries}) != len(entries):
        raise ValueError("项目清单过大或包含跨平台重名文件")
    archive.writestr(MANIFEST, manifest)


def write_archive(services, pid, output):
    store = services.storage
    root = store.project_dir(pid)
    lease = RunLease(root / "runtime" / "project")
    try:
        def ensure_idle():
            if store.has_active_runs(pid) or (root / "history" / "restore.json").exists():
                raise FileConflictError("请先结束项目中的制作任务或版本恢复，再导出归档")

        with store._lock:
            ensure_idle()
        files = inventory(store, pid)
        if sum(row[2] for row in files.values()) > MAX_CONTENT:
            raise ValueError("项目归档解压后最多为 2 GiB")
        knowledge = services.library.project_knowledge(pid)
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            pack_files(archive, services, pid, files, knowledge)
        if files != inventory(store, pid) or knowledge != services.library.project_knowledge(pid):
            raise FileConflictError("导出期间项目文件或知识发生变化，请保存后重试")
        with store._lock:
            ensure_idle()
        if output.stat().st_size > MAX_ZIP:
            raise ValueError("压缩后的创作归档最多为 1 GiB")
    finally:
        lease.close()


@router.get("/{pid}/transfer")
def export_project(pid: str, request: Request):
    storage(request, pid)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
        path = Path(temp.name)
    try:
        write_archive(request.app.state.services, pid, path)
        return FileResponse(path, media_type="application/zip", filename=f"{pid}-creator.zip",
                            background=BackgroundTask(path.unlink, missing_ok=True))
    except BaseException as error:
        path.unlink(missing_ok=True)
        if isinstance(error, (OSError, RecoveryRequired, ValueError)):
            raise HTTPException(409, str(error)) from error
        raise


def restore_assets(stage, pid, files):
    path = stage / "assets.json"
    assets = json.loads(path.read_bytes()) if path.is_file() else []
    by_id = {}
    copied = {}
    for asset in assets:
        name, identity = asset["path"], asset["id"]
        if name not in files or identity in by_id:
            raise ValueError("资产库引用的文件无效或缺失")
        if name.startswith("game/"):
            # Older Cores registered editable game files. Keep old URLs and approval references
            # usable while giving the asset library its own immutable copy.
            folder = {"image": "images", "model": "models", "video": "videos"}.get(asset["kind"], "files")
            target = f"assets/{folder}/{files[name]}{Path(name).suffix.lower()}"
            if (stage / target).exists():
                if files.get(target, copied.get(target)) != files[name]:
                    raise ValueError("旧版素材与归档内的文件冲突")
            else:
                (stage / target).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(stage / name, stage / target)
            copied[target] = files[name]
            asset.update(path=target, url=f"/files/{pid}/{target}")
        elif not name.startswith("assets/"):
            raise ValueError("资产库引用的文件无效或缺失")
        by_id[identity] = asset
    if copied:
        _write_json(path, assets)
    return by_id


def check_canvas_history(stage, assets):
    jobs = {}
    for path in (stage / "canvas-generations").glob("*.json"):
        job = json.loads(path.read_bytes())
        if (job["id"] != path.stem or job["status"] != "completed" or job["type"] not in GENERATION_TYPES
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", job["node_id"])
                or not isinstance(job["created_at"], str) or type(job.get("created_ns", 0)) is not int
                or not isinstance(job["text"], str) or not isinstance(job["assets"], list)):
            raise ValueError("归档中的画布生成记录无效")
        if job.get("input"):
            inputs = GenerationInput.model_validate(job["input"])
            if inputs.type != job["type"] or any(aid not in assets for aid in inputs.images):
                raise ValueError("生成记录的输入引用无效")
        job["assets"] = [assets[item["id"]] for item in job["assets"]]
        if job["type"] != "text" and not job["assets"]:
            raise ValueError("画布媒体记录缺少生成的素材")
        jobs[job["id"]] = (job["node_id"], job["type"], job.get("workflow_id"))
        _write_json(path, completed_canvas_record("canvas-generations", job))
    for path in (stage / "canvas-workflows").glob("*.json"):
        workflow = json.loads(path.read_bytes())
        if (workflow["id"] != path.stem or workflow["status"] != "completed" or not workflow["nodes"]
                or not isinstance(workflow["created_at"], str) or type(workflow["created_ns"]) is not int):
            raise ValueError("归档中的画布工作流无效")
        for step in workflow["nodes"]:
            if (step["status"] != "completed"
                    or jobs.get(step["job_id"]) != (step["node_id"], step["type"], workflow["id"])):
                raise ValueError("画布工作流缺少已完成的生成记录")
        _write_json(path, completed_canvas_record("canvas-workflows", workflow))


def check_saved_work(stage, manifest, services):
    pid, files = manifest["project_id"], manifest["files"]
    project = json.loads((stage / "project.json").read_bytes())
    if (project["id"] != pid or project["engine"] not in services.engines
            or project["dimension"] not in services.engines[project["engine"]].dimensions
            or any(not isinstance(project.get(k), str) for k in ("name", "created_at", "updated_at"))
            or not project["name"].strip()):
        raise ValueError("归档中的项目资料无效")
    game = stage / "game"
    game.mkdir(exist_ok=True)
    project.pop("directory", None)
    project["workspace_path"] = None
    preview = services.engines[project["engine"]].preview_path(game)
    project["preview_url"] = f"/play/{pid}/{preview}" if preview else None
    _write_json(stage / "project.json", project)
    frozen = set()
    for path in (stage / "runs").glob("run_*.json"):
        run = json.loads(path.read_bytes())
        if run["id"] != path.stem or run["project_id"] != pid or run["status"] not in TERMINAL:
            raise ValueError("归档中包含未结束或归属不符的任务")
        # Validate the fields the cross-project run index will consume before exposing this project.
        summary(run)
        search_fields(run, active_corrections(run))
        if manifest["version"] >= 2:
            for item in frozen_index(run):
                digest = item["content_hash"]
                name = f"knowledge-versions/{digest}.txt"
                if not HEX.fullmatch(digest) or files.get(name) != digest:
                    raise ValueError("任务历史缺少冻结的知识正文")
                frozen.add(name)
    if frozen != {name for name in files if name.startswith("knowledge-versions/")}:
        raise ValueError("归档包含未引用的知识正文")
    for path in (stage / "history/versions").glob("*.json"):
        version = json.loads(path.read_bytes())
        if (version["id"] != path.stem or version["project_id"] != pid
                or manifest_revision(version["files"]) != version["revision"]):
            raise ValueError("源码版本清单损坏")
        for relative, entry in version["files"].items():
            if not portable("game/" + relative) or files.get("history/objects/" + entry["hash"]) != entry["hash"]:
                raise ValueError("源码版本缺少有效的快照文件")
    check_canvas_history(stage, restore_assets(stage, pid, files))
    return project


def publish_import(directory, library, merged):
    if merged is not None:
        library._commit(merged)
    (directory / PENDING_PROJECT).rename(directory / "project.json")
    try:
        (directory / KNOWLEDGE).unlink()
    except OSError:
        logging.getLogger(__name__).warning("Could not remove committed knowledge receipt in %s", directory)


def recover_project_imports(services):
    """Resume an interrupted library merge while the project is still invisible to readers."""
    library = services.library
    with library._lock:
        for pending in services.storage.root.glob(f"prj_*/{PENDING_PROJECT}"):
            directory = pending.parent
            try:
                documents = json.loads((directory / KNOWLEDGE).read_bytes())
                publish_import(directory, library, library.merged_project_knowledge(directory.name, documents))
                services.storage.run_index.ready = False
            except (OSError, ValueError, KeyError, TypeError) as error:
                logging.getLogger(__name__).error("Could not recover project import %s: %s", directory.name, error)


def restore_archive(source, services):
    store = services.storage
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        if (len(infos) > MAX_FILES + 1 or sum(info.file_size for info in infos) > MAX_CONTENT + MAX_MANIFEST
                or len({info.filename.casefold() for info in infos}) != len(infos)):
            raise ValueError("归档超过限制或含有重名文件")
        info = archive.getinfo(MANIFEST)
        if info.file_size > MAX_MANIFEST:
            raise ValueError("归档清单过大")
        manifest = json.loads(archive.read(info))
        if (manifest["format"] != "ruojing-project" or type(manifest["version"]) is not int or manifest["version"] not in (1, 2)
                or not re.fullmatch(r"prj_[A-Za-z0-9_]{1,80}", manifest["project_id"])):
            raise ValueError("不支持的若境创作归档版本")
        files = manifest["files"]
        if not isinstance(files, dict) or "project.json" not in files or set(files) | {MANIFEST} != set(archive.namelist()) or MANIFEST in files:
            raise ValueError("归档文件与清单不一致")
        destination = filesystem_path(store.project_dir(manifest["project_id"]))
        with tempfile.TemporaryDirectory(prefix=".creator-import-", dir=filesystem_path(store.root)) as temporary:
            # Use a child so the temporary context still owns its root after the atomic rename.
            stage = Path(temporary) / "project"
            stage.mkdir()
            for name, digest in files.items():
                entry = archive.getinfo(name)
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (not portable(name) or not HEX.fullmatch(digest) or mode not in {0, stat.S_IFREG}
                        or entry.is_dir() or entry.flag_bits & 1):
                    raise ValueError("归档包含不支持的文件")
                target = stage.joinpath(*name.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as reader, target.open("xb") as writer:
                    if copy_bytes(reader, writer, entry.file_size) != digest:
                        raise ValueError("归档文件校验失败")
            project = check_saved_work(stage, manifest, services)
            library = services.library
            knowledge = json.loads((stage / KNOWLEDGE).read_bytes()) if KNOWLEDGE in files else []
            with store._lock, library._lock:
                if destination.exists() or linked(destination):
                    raise FileConflictError("本机已有同编号项目，无法覆盖恢复")
                merged = library.merged_project_knowledge(project["id"], knowledge)
                if KNOWLEDGE in files:
                    (stage / "project.json").rename(stage / PENDING_PROJECT)
                stage.rename(destination)
                previous = library._data
                try:
                    if KNOWLEDGE in files:
                        publish_import(destination, library, merged)
                except BaseException:
                    if library._data is not previous:
                        library._commit(previous)
                    destination.rename(stage)
                    raise
                store.run_index.ready = False
                return store._project_location(project)


@router.post("/transfer", status_code=201)
async def import_project(request: Request):
    with tempfile.TemporaryFile() as incoming:
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_ZIP:
                raise HTTPException(413, "创作归档最多为 1 GiB")
            await run_in_threadpool(incoming.write, chunk)
        try:
            return await run_in_threadpool(restore_archive, incoming, request.app.state.services)
        except FileConflictError as error:
            raise HTTPException(409, str(error)) from error
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, OverflowError,
                RuntimeError, EOFError, OSError) as error:
            raise HTTPException(422, "创作归档无效或无法恢复，请检查文件和可用磁盘空间") from error
