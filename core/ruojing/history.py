"""Immutable project source snapshots, bounded diffs and recoverable restores."""
import difflib
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath

from .events import now
from .storage import FileConflictError, PathError, _atomic_write, _write_json, content_revision, new_id, safe_join


class HistoryError(ValueError):
    pass


def manifest_revision(files):
    digest = hashlib.sha256()
    for name, entry in sorted(files.items()):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(bytes.fromhex(entry["hash"]))
    return digest.hexdigest()


class ProjectHistory:
    def __init__(self, storage):
        self.storage = storage

    def root(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "history")

    def get(self, pid, identity):
        if not re.fullmatch(r"ver_[a-f0-9]{12}", identity):
            raise KeyError(identity)
        path = safe_join(self.root(pid), f"versions/{identity}.json")
        if not path.is_file():
            raise KeyError(identity)
        data = json.loads(path.read_text("utf-8"))
        if data.get("id") != identity or data.get("project_id") != pid:
            raise HistoryError("版本记录所属工程不符")
        for name, entry in data["files"].items():
            parts = PurePosixPath(name).parts
            if not parts or any(p in {".", ".."} or ":" in p for p in parts) or "\\" in name or name.startswith("/"):
                raise HistoryError("版本记录包含非法路径")
            if not re.fullmatch(r"[a-f0-9]{64}", entry["hash"]):
                raise HistoryError("版本文件校验值无效")
        if manifest_revision(data["files"]) != data["revision"]:
            raise HistoryError("版本记录校验失败")
        return data

    @staticmethod
    def public(version):
        return {k: v for k, v in version.items() if k not in {"files", "evidence"}}

    def list(self, pid):
        versions = [self.public(self.get(pid, path.stem)) for path in (self.root(pid) / "versions").glob("ver_*.json")]
        return sorted(versions, key=lambda v: (v["created_at"], v["id"]), reverse=True)

    def capture(self, pid, *, kind, label, run=None, parent_id=None, identity=None, restored_from=None):
        with self.storage._lock:
            root = self.root(pid)
            identity = identity or new_id("ver")
            if not re.fullmatch(r"ver_[a-f0-9]{12}", identity):
                raise HistoryError("版本标识无效")
            if (root / "versions" / f"{identity}.json").is_file():
                return self.get(pid, identity)
            files = {}
            for name in self.storage.list_game_files(pid):
                data, digest = self.storage.read_game_bytes_snapshot(pid, name)
                blob = safe_join(root, f"objects/{digest}")
                if not blob.exists():
                    _atomic_write(blob, data)
                elif content_revision(blob.read_bytes()) != digest:
                    raise HistoryError("已有快照文件损坏，不能保存新版本")
                files[name] = {"hash": digest, "size": len(data)}
            revision = manifest_revision(files)
            if revision != self.storage.game_revision(pid):
                raise FileConflictError("快照期间工程发生变化，请停止外部编辑后重试")
            if parent_id is None:
                previous = self.list(pid)
                parent_id = previous[0]["id"] if previous else None
            evidence = self._evidence(run, revision) if run else {"accepted": False, "tasks": []}
            version = dict(id=identity, project_id=pid, created_at=now(), kind=kind, label=label[:200],
                           run_id=run["id"] if run else None, run_status=run.get("status") if run else None,
                           parent_id=parent_id, revision=revision, files=files, file_count=len(files),
                           size=sum(f["size"] for f in files.values()), accepted=evidence["accepted"],
                           evidence=evidence, restored_from=restored_from)
            _write_json(root / "versions" / f"{identity}.json", version)
            return version

    def _evidence(self, run, revision):
        tasks = [t for t in run.get("tasks", []) if not t.get("superseded")]
        qa = next((t.get("qa") for t in tasks if t["id"] == run.get("final_qa_id")), None)
        experience = next((t.get("experience") for t in tasks if t["id"] == run.get("final_playtest_id")), None)
        accepted = run.get("status") == "completed" and bool(qa and qa.get("passed"))
        accepted = accepted and all(qa.get("checks", {}).get(action, {}).get("ok") and
                                   qa["checks"][action].get("revision") == revision for action in ("validate", "run"))
        if self.storage.get_project(run["project_id"])["engine"] == "web":
            accepted = accepted and bool(experience and experience.get("passed") and experience.get("revision") == revision)
        return json.loads(json.dumps(dict(accepted=bool(accepted), summary=run.get("summary", ""), error=run.get("error", ""),
            tasks=[{k: t[k] for k in ("id", "title", "role", "qa", "experience", "playtests", "engine_checks") if k in t}
                   for t in tasks if t.get("qa") or t.get("experience") or t.get("playtests")]), ensure_ascii=False))

    def blob(self, pid, entry):
        data = safe_join(self.root(pid), "objects/" + entry["hash"]).read_bytes()
        if content_revision(data) != entry["hash"] or len(data) != entry["size"]:
            raise HistoryError("快照文件损坏，已停止恢复")
        return data

    def diff(self, pid, identity):
        current = self.get(pid, identity)
        parent = self.get(pid, current["parent_id"]) if current["parent_id"] else {"files": {}}
        changes = []
        budget = 160_000
        for name in sorted(current["files"].keys() | parent["files"].keys()):
            old, new = parent["files"].get(name), current["files"].get(name)
            if old == new:
                continue
            change = dict(path=name, status="added" if old is None else "deleted" if new is None else "modified",
                          before_size=old["size"] if old else 0, after_size=new["size"] if new else 0,
                          diff="", binary=False, truncated=False)
            if max(change["before_size"], change["after_size"]) > 200_000 or budget <= 0:
                change["truncated"] = True
            else:
                try:
                    before = self.blob(pid, old).decode("utf-8") if old else ""
                    after = self.blob(pid, new).decode("utf-8") if new else ""
                    if "\0" in before or "\0" in after:
                        raise UnicodeError()
                    lines = difflib.unified_diff(before.splitlines(), after.splitlines(), fromfile="before/" + name,
                                                tofile="after/" + name, lineterm="")
                    limit = min(budget, 24_000)
                    chunks, size = [], 0
                    for line in lines:
                        chunks.append(line[:limit - size])
                        size += len(line) + 1
                        if size >= limit:
                            change["truncated"] = True
                            break
                    change["diff"] = "\n".join(chunks)
                    budget -= len(change["diff"])
                except UnicodeError:
                    change["binary"] = True
            changes.append(change)
        return {**self.public(current), "changes": changes, "evidence": current["evidence"]}

    def recover_restore(self, pid):
        """Finish or undo a directory swap interrupted by a process exit, before any game access."""
        with self.storage._lock:
            root = self.root(pid)
            marker = root / "restore.json"
            if not marker.exists():
                return
            state = json.loads(marker.read_text("utf-8"))
            stage = safe_join(root, state["stage"])
            backup = safe_join(root, state["backup"])
            game = self.storage.project_dir(pid) / "game"
            # All mutable paths must stay in this project's history directory.
            if stage.parent != root or backup.parent != root or not stage.name.startswith("stage-") or not backup.name.startswith("backup-"):
                raise HistoryError("恢复事务路径无效")
            if not game.exists():
                if backup.exists():
                    os.replace(backup, game)
                else:
                    raise HistoryError("恢复事务缺少原工程，请保留历史记录并检查磁盘")
            elif backup.exists() and not stage.exists():
                # The replacement became visible. Ensure its audit entry survives a crash.
                self.capture(pid, kind="restore", label="恢复：" + state["label"], parent_id=state["before_id"],
                             identity=state["after_id"], restored_from=state["target_id"])
            for path in (stage, backup):
                if path.exists():
                    shutil.rmtree(path)
            marker.unlink()

    def restore(self, pid, identity, expected_revision):
        with self.storage._lock:
            # External workspaces require their own transaction semantics.
            if self.storage.get_project(pid).get("workspace_path"):
                raise HistoryError("外部工程可查看快照与差异，暂不支持原地恢复；恢复仅适用于应用管理的工程目录")
            self.recover_restore(pid)
            target = self.get(pid, identity)
            if self.storage.game_revision(pid) != expected_revision:
                raise FileConflictError("工程已发生变化，请刷新版本历史后再恢复")
            root = self.root(pid)
            game = self.storage.project_dir(pid) / "game"
            if game.is_symlink() or getattr(game, "is_junction", lambda: False)():
                raise PathError("链接工程目录不支持恢复")
            for directory, dirs, files in os.walk(game, followlinks=False):
                if {".git", ".hg", ".svn"}.intersection([*dirs, *files]):
                    raise HistoryError("工程内含版本库数据，请通过原版本控制工具恢复，已停止覆盖")
                dirs[:] = [name for name in dirs if not (Path(directory) / name).is_symlink()
                           and not getattr(Path(directory) / name, "is_junction", lambda: False)()]
            stage = Path(tempfile.mkdtemp(prefix="stage-", dir=root))
            backup = root / ("backup-" + new_id("swap"))
            marker = root / "restore.json"
            try:
                for name, entry in target["files"].items():
                    path = safe_join(stage, name)
                    _atomic_write(path, self.blob(pid, entry))
                before = self.capture(pid, kind="before_restore", label="恢复前自动备份")
                state = dict(stage=stage.name, backup=backup.name, target_id=identity, label=target["label"],
                             before_id=before["id"], after_id=new_id("ver"))
                _write_json(marker, state)
                os.replace(game, backup)
                try:
                    os.replace(stage, game)
                except BaseException:
                    os.replace(backup, game)
                    raise
                self.recover_restore(pid)
                return {"version": self.public(self.get(pid, state["after_id"])), "backup_id": before["id"]}
            finally:
                if not marker.exists() and stage.exists():
                    shutil.rmtree(stage)
