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
from .paths import filesystem_path
from .storage import FileConflictError, PathError, _atomic_write, _write_json, content_revision, new_id, safe_join


class HistoryError(ValueError):
    pass


def manifest_revision(files):
    digest = hashlib.sha256()
    for name, entry in sorted(files.items()):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(bytes.fromhex(entry["hash"]))
    return digest.hexdigest()


def evidence_revision(version):
    """Legacy snapshots predate provenance-aware evidence and retain their file identity."""
    return version.get("evidence_revision", version["revision"])


class ProjectHistory:
    def __init__(self, storage):
        self.storage = storage

    def root(self, pid):
        self.storage.get_project(pid)
        return filesystem_path(safe_join(self.storage.project_dir(pid), "history"))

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
        if "evidence_revision" in data and (not isinstance(data["evidence_revision"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", data["evidence_revision"])):
            raise HistoryError("版本验收校验值无效")
        return data

    @staticmethod
    def public(version):
        return {k: v for k, v in version.items() if k not in {"files", "evidence"}}

    def list(self, pid):
        versions = [self.public(self.get(pid, path.stem)) for path in (self.root(pid) / "versions").glob("ver_*.json")]
        return sorted(versions, key=lambda v: (v["created_at"], v["id"]), reverse=True)

    def lineage(self, pid):
        """当前工程内容继承自哪些版本：返回 (最新版本, 继承链, 全部版本)。

        恢复记录的内容等于目标版本，因此沿 restored_from 回溯；其余版本沿 parent_id。
        被恢复撤回的版本（含恢复前备份）不在链上；再恢复回去时又重新回到链上。
        """
        versions = {v["id"]: v for v in self.list(pid)}
        if not versions:
            return None, set(), set()
        parents = {v["parent_id"] for v in versions.values()}
        # Audit descendants outrank their ancestors even at the same millisecond
        # or after a clock rollback. Time only breaks ties between legacy branches.
        leaves = [v for v in versions.values() if v["id"] not in parents]
        head = max(leaves or list(versions.values()), key=lambda v: (v["created_at"], v["id"]))["id"]
        chain, cursor = set(), head
        while cursor in versions and cursor not in chain:
            chain.add(cursor)
            version = versions[cursor]
            cursor = version["restored_from"] if version["kind"] == "restore" and version.get("restored_from") else version["parent_id"]
        return head, chain, set(versions)

    def capture(self, pid, *, kind, label, run=None, parent_id=None, identity=None, restored_from=None):
        with self.storage._lock:
            root = self.root(pid)
            identity = identity or new_id("ver")
            if not re.fullmatch(r"ver_[a-f0-9]{12}", identity):
                raise HistoryError("版本标识无效")
            if (root / "versions" / f"{identity}.json").is_file():
                return self.get(pid, identity)
            checked_revision = self.storage.game_revision(pid)
            files = {}
            for name in self.storage.revision_files(pid, authoring_only=True):
                digest, size = self.storage.game_file_digest(pid, name)
                blob = safe_join(root, f"objects/{digest}")
                if not blob.exists():
                    data, digest = self.storage.read_game_bytes_snapshot(pid, name)
                    size = len(data)
                    blob = safe_join(root, f"objects/{digest}")
                    _atomic_write(blob, data)
                elif content_revision(blob.read_bytes()) != digest:
                    raise HistoryError("已有快照文件损坏，不能保存新版本")
                files[name] = {"hash": digest, "size": size}
            revision = manifest_revision(files)
            if revision != self.storage.source_revision(pid) or checked_revision != self.storage.game_revision(pid):
                raise FileConflictError("快照期间工程发生变化，请停止外部编辑后重试")
            if parent_id is None:
                parent_id = self.lineage(pid)[0]
            evidence = self._evidence(run, checked_revision) if run else {"accepted": False, "tasks": []}
            if checked_revision != self.storage.game_revision(pid):
                raise FileConflictError("快照期间工程或模型来源发生变化，请停止外部编辑后重试")
            version = dict(id=identity, project_id=pid, created_at=now(), kind=kind, label=label[:200],
                           run_id=run["id"] if run else None, run_status=run.get("status") if run else None,
                           parent_id=parent_id, revision=revision, evidence_revision=checked_revision,
                           files=files, file_count=len(files),
                           size=sum(f["size"] for f in files.values()), accepted=evidence["accepted"],
                           evidence=evidence, restored_from=restored_from)
            _write_json(root / "versions" / f"{identity}.json", version)
            return version

    def _evidence(self, run, revision):
        from .acceptance import acceptance_error, contract_hash, missing_engine_checks
        from .project_baselines import baseline_problems
        tasks = [t for t in run.get("tasks", []) if not t.get("superseded")]
        qa = next((t.get("qa") for t in tasks if t["id"] == run.get("final_qa_id")), None)
        experience = next((t.get("experience") for t in tasks if t["id"] == run.get("final_playtest_id")), None)
        accepted = run.get("status") == "completed" and bool(qa and qa.get("passed"))
        accepted = accepted and not missing_engine_checks(self.storage, run["project_id"], run.get("acceptance"),
                                                          qa.get("checks", {}), revision)
        accepted = accepted and not acceptance_error(run.get("acceptance"), qa, revision)
        accepted = accepted and not baseline_problems(run, revision)
        if run.get("tuning_review"):
            receipt = run.get("tuning_publication") or {}
            accepted = (accepted and receipt.get("revision") == revision and receipt.get("run_id") == run["id"]
                        and receipt.get("contract_hash") == (run.get("tuning_contract") or {}).get("digest")
                        and receipt.get("acceptance_hash") == contract_hash(run["acceptance"]))
        if accepted and run.get("maker_plan") and (
                not run.get("agent_game_gate") or (run.get("game_production") or {}).get("autonomous")):
            from .runtime.candidate_review import completed_candidate
            accepted = (tasks[-1]["id"] == run.get("final_qa_id") == run.get("final_playtest_id")
                        and completed_candidate(self.storage, run, tasks[-1], revision, (experience or {}).get("evidence")))
        needs_play = run.get("playtest_version") if run.get("acceptance_version") else self.storage.get_project(run["project_id"])["engine"] == "web"
        if needs_play:
            accepted = accepted and bool(experience and experience.get("passed") and experience.get("revision") == revision)
            if run.get("acceptance"):
                accepted = accepted and bool(experience and experience.get("contract_hash") == contract_hash(run["acceptance"]))
        return json.loads(json.dumps(dict(accepted=bool(accepted), summary=run.get("summary", ""), error=run.get("error", ""),
            acceptance=run.get("acceptance"), acceptance_history=run.get("acceptance_history", []),
            steering=run.get("steering", []),
            project_baselines=run.get("project_baselines", []), baseline_results=run.get("baseline_results", {}),
            **({"tuning_publication": {k: v for k, v in run["tuning_publication"].items() if k != "sync"}}
               if run.get("tuning_publication") else {}),
            creation_stage=run.get("creation_stage"), validation_brief=run.get("validation_brief"),
            feedback_id=run.get("feedback_id"),
            tasks=[{k: t[k] for k in ("id", "title", "role", "qa", "experience", "playtests", "engine_checks", "strategy_comparisons") if k in t}
                   for t in tasks if t.get("qa") or t.get("experience") or t.get("playtests") or t.get("strategy_comparisons")]), ensure_ascii=False))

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
            if state.get("mode") == "checkpoint":
                from .runtime.evolution import recover_checkpoint_restore
                recover_checkpoint_restore(self.storage, pid, state)
                marker.unlink()
                return
            if state.get("mode") == "files":
                self._finish_file_restore(pid, state)
                marker.unlink()
                return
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

    def undo_preview(self, pid):
        with self.storage._lock:
            if (self.root(pid) / "restore.json").exists():
                raise FileConflictError("请先完成上一次版本恢复")
            head = self.lineage(pid)[0]
            if not head:
                return None
            end = self.get(pid, head)
            seen = set()
            while end["kind"] == "before_undo" and end["parent_id"] and end["id"] not in seen:
                seen.add(end["id"])
                end = self.get(pid, end["parent_id"])
            if end["kind"] != "run_end" or not end["run_id"]:
                return None
            base = end
            while base["parent_id"] and base["id"] not in seen:
                seen.add(base["id"])
                base = self.get(pid, base["parent_id"])
                if base["kind"] == "run_start":
                    break
                if base["kind"] in {"restore", "run_end", "before_undo"}:
                    return None
            if base["kind"] != "run_start" or base["run_id"] not in (None, end["run_id"]):
                return None
            files = []
            game = self.storage.game_dir(pid)
            for name in sorted(base["files"].keys() | end["files"].keys()):
                original = base["files"].get(name, {}).get("hash")
                produced = end["files"].get(name, {}).get("hash")
                if original == produced:
                    continue
                path = self._restore_path(game, name)
                current = content_revision(path.read_bytes()) if path.is_file() else None
                if current != original:
                    files.append(dict(path=name, current=current, conflict=current != produced))
            if files:
                return dict(version_id=end["id"], base_id=base["id"], label=end["label"], files=files,
                            revision=content_revision(json.dumps(files, ensure_ascii=False).encode()))

    def undo_run(self, pid, version_id, expected_revision, decisions):
        with self.storage._lock:
            self.recover_restore(pid)
            preview = self.undo_preview(pid)
            if not preview or preview["version_id"] != version_id or preview["revision"] != expected_revision:
                raise FileConflictError("本轮涉及的文件或版本已更新，请重新查看撤销清单")
            conflicts = {row["path"] for row in preview["files"] if row["conflict"]}
            if decisions.keys() != conflicts or any(value not in {"keep", "restore"} for value in decisions.values()):
                raise FileConflictError("请为每个冲突文件选择保留当前内容或恢复运行前内容")
            selected = [row for row in preview["files"] if decisions.get(row["path"]) != "keep"]
            if not selected:
                raise FileConflictError("已选择保留所有文件，没有需要撤销的内容")
            target = self.get(pid, preview["base_id"])
            paths = [row["path"] for row in selected]
            self._check_undo_layout(pid, paths, target["files"])
            for name in paths:
                if name in target["files"]:
                    self.blob(pid, target["files"][name])
            before = self.capture(pid, kind="before_undo", label="撤销前自动备份")
            if any(before["files"].get(row["path"], {}).get("hash") != row["current"] for row in selected):
                raise FileConflictError("备份期间文件已更新，请重新查看撤销清单")
            state = dict(mode="files", workspace=str(self.storage.game_dir(pid)), paths=paths,
                         target_id=target["id"], label=preview["label"], before_id=before["id"], after_id=new_id("ver"))
            _write_json(self.root(pid) / "restore.json", state)
            self.recover_restore(pid)
            return {"version": self.public(self.get(pid, state["after_id"])), "backup_id": before["id"]}

    @staticmethod
    def _restore_path(game, name):
        if {".git", ".hg", ".svn"}.intersection(part.lower() for part in PurePosixPath(name).parts):
            raise HistoryError("旧快照含版本库数据，已停止原地恢复")
        lexical = game / name
        for part in (lexical, *lexical.parents):
            if part == game:
                break
            io_part = filesystem_path(part)
            if io_part.is_symlink() or getattr(io_part, "is_junction", lambda: False)():
                raise PathError("恢复路径含链接，已停止恢复")
        return filesystem_path(safe_join(game, name))

    def _check_undo_layout(self, pid, selected, target):
        game = self.storage.game_dir(pid)
        root = filesystem_path(game)
        deleting = {name for name in selected if name not in target}
        removable_dirs = {parent.as_posix() for name in deleting for parent in PurePosixPath(name).parents}
        for name in selected:
            if name not in target:
                continue
            path = self._restore_path(game, name)
            for parent in path.parents:
                if parent == root:
                    break
                if parent.is_file() and parent.relative_to(root).as_posix() not in deleting:
                    raise FileConflictError(f"请先移开挡住 {name} 的文件，再撤销")
            if path.is_dir():
                if name not in removable_dirs:
                    raise FileConflictError(f"目录 {name} 含有需要保留的内容，请先移开后再撤销")
                # An interrupted undo may already have deleted some known children.
                # Keep every other entry, including empty user-created directories.
                for child in path.rglob("*"):
                    relative = child.relative_to(root).as_posix()
                    allowed = removable_dirs if child.is_dir() else deleting
                    if (child.is_symlink() or getattr(child, "is_junction", lambda: False)()
                            or relative not in allowed):
                        raise FileConflictError(f"目录 {name} 含有需要保留的内容，请先移开后再撤销")

    def restore(self, pid, identity, expected_revision):
        with self.storage._lock:
            self.recover_restore(pid)
            target = self.get(pid, identity)
            if self.storage.game_revision(pid) != expected_revision:
                raise FileConflictError("工程已发生变化，请刷新版本历史后再恢复")
            root = self.root(pid)
            if self.storage.get_project(pid).get("workspace_path"):
                # Keep the registered folder, Git metadata and engine caches in place.
                # Individual atomic writes work even when source and history are on different drives.
                for entry in target["files"].values():
                    self.blob(pid, entry)
                before = self.capture(pid, kind="before_restore", label="恢复前自动备份")
                if evidence_revision(before) != expected_revision:
                    raise FileConflictError("备份期间工程发生变化，请刷新后重试")
                state = dict(mode="files", workspace=str(self.storage.game_dir(pid)), target_id=identity,
                             label=target["label"], before_id=before["id"], after_id=new_id("ver"))
                _write_json(root / "restore.json", state)
                self.recover_restore(pid)
                return {"version": self.public(self.get(pid, state["after_id"])), "backup_id": before["id"]}
            game = self.storage.project_dir(pid) / "game"
            if game.is_symlink() or getattr(game, "is_junction", lambda: False)():
                raise PathError("链接工程目录不支持恢复")
            for directory, dirs, files in os.walk(filesystem_path(game), followlinks=False):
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
                if evidence_revision(before) != expected_revision:
                    raise FileConflictError("备份期间工程发生变化，请刷新后重试")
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

    def _finish_file_restore(self, pid, state):
        """Resume a bounded manifest restore; never overwrite unrelated external edits."""
        game = self.storage.game_dir(pid)
        if str(game) != state["workspace"]:
            raise HistoryError("工程位置与恢复事务不符，已停止恢复")
        before = self.get(pid, state["before_id"])
        target = self.get(pid, state["target_id"])
        names = before["files"].keys() | target["files"].keys()
        scoped = "paths" in state
        if scoped:
            if not set(state["paths"]) <= names:
                raise HistoryError("撤销事务包含快照以外的文件")
            names = set(state["paths"])
            self._check_undo_layout(pid, names, target["files"])
        for name in names:
            path = self._restore_path(game, name)
            actual = content_revision(path.read_bytes()) if path.is_file() else None
            old = before["files"].get(name, {}).get("hash")
            new = target["files"].get(name, {}).get("hash")
            if actual not in (old, new):
                raise FileConflictError(f"恢复期间 {name} 被外部修改，已停止以保留修改")
        # Validate every blob before changing any source file.
        for name in names & target["files"].keys():
            self.blob(pid, target["files"][name])
        restoring = names & target["files"].keys()
        for name in sorted(names - target["files"].keys(), reverse=True):
            path = safe_join(game, name)
            if filesystem_path(path).is_file():
                self.storage.delete_game_file(pid, name, expected_revision=before["files"][name]["hash"])
            if scoped and not any(parent.as_posix() in restoring for parent in PurePosixPath(name).parents):
                continue
            parent = path.parent
            while parent != game:
                try:
                    filesystem_path(parent).rmdir()  # Only empty directories, never caches or Git metadata.
                except FileNotFoundError:
                    pass  # A previous attempt may already have removed this parent.
                except OSError:
                    break
                parent = parent.parent
        for name in sorted(restoring):
            entry = target["files"][name]
            path = filesystem_path(safe_join(game, name))
            if path.is_file() and content_revision(path.read_bytes()) == entry["hash"]:
                continue
            expected = before["files"].get(name, {}).get("hash")
            self.storage.write_game_bytes(pid, name, self.blob(pid, entry), expected_revision=expected)
        exact = self.storage.source_revision(pid) == target["revision"]
        if not scoped and not exact:
            raise FileConflictError("恢复期间有新文件加入工程，已保留文件；请检查后继续恢复")
        self.capture(pid, kind="restore", label=("撤销：" if scoped else "恢复：") + state["label"],
                     parent_id=state["before_id"], identity=state["after_id"],
                     restored_from=state["target_id"] if exact else None)
