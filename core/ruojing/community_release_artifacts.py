"""Create immutable, read-only snapshots for community releases."""
import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import HTTPException

from .iteration import ensure_idle
from .library import LibraryConflict
from .paths import filesystem_path
from .publishing_api import (
    landing_page,
    publication_source,
    public_cover,
    write_site,
)
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError


def _extract_site(archive_path: Path, staging: Path, files: list[dict]) -> None:
    expected = {"site/" + item["path"] for item in files}
    extracted = set()
    with zipfile.ZipFile(archive_path) as archive:
        for item in archive.infolist():
            name = item.filename
            member = PurePosixPath(name)
            if (item.is_dir() or name != member.as_posix() or not name.startswith("site/play/")
                    or member.is_absolute() or any(part in {"", ".", ".."} for part in member.parts)):
                raise ValueError("发布产物包含无效资源路径")
            if name not in expected or name in extracted:
                raise ValueError("发布产物清单与资源不一致")
            relative = PurePosixPath(*member.parts[1:])
            destination = filesystem_path(staging.joinpath(*relative.parts))
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, destination.open("xb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
            extracted.add(name)
    if extracted != expected:
        raise ValueError("发布产物清单不完整")


def create_release_snapshot(store, pid: str, expected_revision: str, scope: str,
                            destination: Path, cover=None, *, title: str | None = None,
                            description: str | None = None) -> dict:
    """Freeze a checked Web publication into an immutable directory.

    The destination is a fresh release directory. Its parent should be the caller's
    community release store, and its final contents are index.html plus play/.
    """
    if scope not in {"trial", "full"}:
        raise HTTPException(422, "公开范围无效")

    destination = Path(destination)
    destination_io = filesystem_path(destination)
    parent = destination_io.parent
    lease = None
    staging = None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        with store._lock:
            ensure_idle(store, pid)
            project = store.get_project(pid)
            root, allowed, issues, trial = publication_source(store, project, expected_revision)
            if issues:
                raise HTTPException(400, "；".join(issues))
            if scope == "trial" and not trial:
                raise HTTPException(400, "尚无独立试玩目录，请先制作试玩版")
            if store.game_revision(pid) != expected_revision:
                raise HTTPException(409, "工程版本已改变，请重新检查后发布")

            source_revision = store.source_revision(pid)
            cover_data = public_cover(store, pid, expected_revision, cover)
            parent.mkdir(parents=True, exist_ok=True)
            if destination_io.exists() or destination_io.is_symlink():
                raise HTTPException(409, "该作品版本目录已存在，请重新发布")
            staging = Path(tempfile.mkdtemp(prefix=".community-release-", dir=parent))
            staging_io = filesystem_path(staging)
            archive_path = filesystem_path(staging / "site-content.zip")
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
                files = write_site(archive, root, scope, allowed=allowed)

            _extract_site(archive_path, staging_io, files)
            archive_path.unlink()
            if cover_data:
                cover_path = filesystem_path(staging_io / "cover.jpg")
                cover_path.write_bytes(cover_data)
                files.append(dict(path="cover.jpg", size=len(cover_data),
                                  sha256=hashlib.sha256(cover_data).hexdigest()))
            public_project = {
                **project,
                "name": title if title is not None else project["name"],
                "description": description if description is not None else project.get("description", ""),
            }
            landing = landing_page(public_project, expected_revision, scope, cover=bool(cover_data))
            filesystem_path(staging_io / "index.html").write_text(landing, encoding="utf-8")

            if store.game_revision(pid) != expected_revision:
                raise HTTPException(409, "发布期间工程发生变化，请重新检查后发布")
            if destination_io.exists() or destination_io.is_symlink():
                raise HTTPException(409, "该作品版本目录已存在，请重新发布")
            os.rename(staging_io, destination_io)
            staging = None
            return dict(revision=expected_revision, source_revision=source_revision,
                        scope=scope, files=files, **({"cover": "cover.jpg"} if cover_data else {}))
    except (LibraryConflict, RecoveryRequired, FileConflictError, OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from error
    finally:
        if staging is not None:
            shutil.rmtree(filesystem_path(staging), ignore_errors=True)
        if lease:
            lease.close()
