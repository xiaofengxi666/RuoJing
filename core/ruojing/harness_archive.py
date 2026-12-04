"""Project-local snapshots and immutable evaluation history."""
import json
import re

from .harness_patch import SHA256
from .runtime.harness import HarnessSnapshot, digest, load_harness
from .runtime.rollout import RunLease
from .storage import _write_json, new_id, safe_join


class HarnessArchive:
    def __init__(self, storage, pid):
        storage.get_project(pid)
        self.root = safe_join(storage.project_dir(pid), "harness-archive")

    def lock(self):
        return RunLease(self.root)

    def variant_directory(self, sha):
        if not re.fullmatch(SHA256, sha):
            raise ValueError("Harness SHA 须为 64 位小写十六进制")
        return safe_join(self.root, f"variants/{sha}")

    def remember(self, snapshot):
        directory = self.variant_directory(snapshot.sha256)
        path = directory / "snapshot.json"
        if path.exists():
            stored = load_harness(directory=directory)
            if stored.sha256 != snapshot.sha256:
                raise ValueError("Harness 档案的内容 SHA 不匹配")
            return stored
        _write_json(path, snapshot.to_dict())
        return snapshot

    def baseline(self, sha="default"):
        if sha == "default":
            return load_harness()
        snapshot = load_harness(directory=self.variant_directory(sha))
        if snapshot.sha256 != sha:
            raise ValueError("Harness 档案的内容 SHA 不匹配")
        return snapshot

    def evaluation(self, eid):
        if not re.fullmatch(r"hev_[0-9a-f]{12}", eid):
            raise ValueError("评测编号无效")
        return safe_join(self.root, f"evaluations/{eid}")

    def start_evaluation(self):
        eid = new_id("hev")
        directory = self.evaluation(eid)
        directory.mkdir(parents=True, exist_ok=False)
        return eid, directory

    def save_report(self, report):
        directory = self.evaluation(report["id"])
        if (directory / "receipt.json").exists():
            raise ValueError("已归档的评测不可覆盖")
        _write_json(directory / "report.json", report)
        if report["status"] != "running":
            _write_json(directory / "receipt.json", {"sha256": digest(report)})

    def report(self, eid, *, finalized=False):
        directory = self.evaluation(eid)
        report = json.loads((directory / "report.json").read_text("utf-8"))
        receipt = directory / "receipt.json"
        if receipt.exists():
            if json.loads(receipt.read_text("utf-8")).get("sha256") != digest(report):
                raise ValueError("Harness 评测报告的校验和不匹配")
        elif finalized:
            raise ValueError("Harness 评测尚无完成凭据")
        if report.get("id") != eid:
            raise ValueError("Harness 评测编号与报告不匹配")
        return report

    def variants(self):
        hashes = {directory.name for directory in (self.root / "variants").glob("*")
                  if re.fullmatch(SHA256, directory.name) and (directory / "snapshot.json").is_file()}
        return ["default", *sorted(hashes)]

    def history(self):
        ids = sorted(directory.name for directory in (self.root / "evaluations").glob("*")
                     if re.fullmatch(r"hev_[0-9a-f]{12}", directory.name) and (directory / "report.json").is_file())
        reports = [self.report(eid) for eid in ids]
        return sorted(({field: report.get(field) for field in ("id", "status", "base_sha", "candidate_sha",
                                                              "created_at", "finished_at")}
                       for report in reports), key=lambda item: item["created_at"], reverse=True)


def install_harness(settings, snapshot):
    directory = safe_join(settings.path.parent, f"harnesses/{snapshot.id}")
    lease = RunLease(directory)
    try:
        path = directory / "snapshot.json"
        if (directory / "harness.json").exists():
            raise ValueError("发布目录已被另一个 Harness 占用")
        if path.is_file():
            installed = load_harness(snapshot.id, directory=directory)
            if installed.sha256 != snapshot.sha256:
                raise ValueError("该 Harness ID 已存在且内容不同")
        else:
            _write_json(path, snapshot.to_dict())
        return path
    finally:
        lease.close()
