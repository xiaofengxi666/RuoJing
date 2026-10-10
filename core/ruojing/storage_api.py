"""Local disk accounting and cleanup of the application's dedicated cache only."""
import asyncio
import json
import os
import shutil
import stat
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/storage")


def is_link(info: os.stat_result) -> bool:
    # Windows junctions are reparse points, but are not necessarily symlinks.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


class LocalScan:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.skipped_entries = 0

    def regular_files(self, directory: Path):
        """Never traverse a symlink/junction, even when it points back inside root."""
        try:
            info = directory.lstat()
            if is_link(info) or not stat.S_ISDIR(info.st_mode) or not directory.resolve().is_relative_to(self.root):
                self.skipped_entries += 1
                return
            with os.scandir(directory) as entries:
                entries = list(entries)
        except FileNotFoundError:
            return  # A cache directory need not exist, and files can disappear during a scan.
        except OSError:
            self.skipped_entries += 1
            return
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
                if is_link(info):
                    self.skipped_entries += 1
                elif stat.S_ISDIR(info.st_mode):
                    yield from self.regular_files(Path(entry.path))
                elif stat.S_ISREG(info.st_mode):
                    yield Path(entry.path), info
            except FileNotFoundError:
                continue
            except OSError:
                self.skipped_entries += 1


def storage_info(root: Path) -> dict:
    root = root.resolve()
    disk = shutil.disk_usage(root)
    scan = LocalScan(root)
    project_bytes = asset_bytes = cache_bytes = other_bytes = 0
    projects: dict[str, dict] = {}
    for path, info in scan.regular_files(root):
        parts = path.relative_to(root).parts
        size = info.st_size
        if len(parts) >= 3 and parts[0] == "projects":
            pid = parts[1]
            item = projects.setdefault(pid, {"project_id": pid, "name": pid, "bytes": 0})
            item["bytes"] += size
            if parts[2] == "assets":
                asset_bytes += size
            else:
                project_bytes += size
            if parts[2:] == ("project.json",):
                try:
                    if path.resolve().is_relative_to(root) and not is_link(path.lstat()):
                        metadata = json.loads(path.read_text("utf-8"))
                        if isinstance(metadata, dict) and isinstance(metadata.get("name"), str):
                            item["name"] = metadata["name"]
                except (OSError, ValueError):
                    pass  # Metadata errors should not hide the bytes an orphan folder occupies.
        elif len(parts) > 1 and parts[0] == "cache":
            cache_bytes += size
        else:
            other_bytes += size
    return dict(total_bytes=disk.total, available_bytes=disk.free,
                used_bytes=project_bytes + asset_bytes + cache_bytes + other_bytes,
                project_bytes=project_bytes, asset_bytes=asset_bytes, cache_bytes=cache_bytes,
                other_bytes=other_bytes, data_path=str(root), skipped_entries=scan.skipped_entries,
                usage_by_project=sorted(projects.values(), key=lambda item: (-item["bytes"], item["project_id"])))


def clean_cache(root: Path) -> dict:
    root = root.resolve()
    cache = root / "cache"
    scan = LocalScan(root)
    cleaned_bytes = failed_entries = 0
    for path, _ in scan.regular_files(cache):
        try:
            # Recheck every parent immediately before deleting. A replaced cache directory
            # must never redirect cleanup into a project or an external directory.
            current = path
            while current != root:
                if is_link(current.lstat()) or not current.resolve().is_relative_to(root):
                    break
                current = current.parent
            if current != root or not path.resolve().is_relative_to(cache):
                scan.skipped_entries += 1
                continue
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                scan.skipped_entries += 1
                continue
            path.unlink()
            cleaned_bytes += info.st_size
        except FileNotFoundError:
            continue
        except OSError:
            failed_entries += 1
    return dict(cleaned_bytes=cleaned_bytes, skipped_entries=scan.skipped_entries, failed_entries=failed_entries)


@router.get("")
async def get_storage(request: Request):
    root = request.app.state.services.storage.root.parent
    try:
        return await asyncio.to_thread(storage_info, root)
    except OSError:
        raise HTTPException(503, "暂时无法读取存储目录或磁盘信息，请检查目录访问权限后重试") from None


@router.post("/clean")
async def clean_storage(request: Request):
    if any(not task.done() for task in request.app.state.team.active.values()):
        raise HTTPException(409, "专家正在制作项目，请等待任务结束后再清理缓存")
    root = request.app.state.services.storage.root.parent
    return await asyncio.to_thread(clean_cache, root)
