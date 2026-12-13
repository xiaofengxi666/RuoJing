"""Targeted, independently attributed source reviews within the task graph."""
import fnmatch
import hashlib
import json
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..capabilities import ENGINE_IDS, ROLE_IDS
from ..storage import TEXT_SUFFIXES

REVIEW_TOOLS = ["read_project", "list_files", "read_file", "search_files", "goto_definition", "goto_references", "report_peer_review"]


class ReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    author_roles: list[str] = Field(min_length=1)
    reviewer_role: str
    engines: list[str] = Field(default_factory=list)
    focus: str = Field(min_length=10, max_length=2000)
    paths: list[str] = Field(default_factory=list, max_length=20)
    max_steps: int = Field(8, strict=True, ge=2, le=20)

    @model_validator(mode="after")
    def supported(self):
        if not set(self.author_roles) <= ROLE_IDS or self.reviewer_role not in ROLE_IDS:
            raise ValueError("互评角色无效")
        if self.reviewer_role in self.author_roles or self.reviewer_role in {"producer", "qa", "playtester"}:
            raise ValueError("交叉评审须选择不同的制作专家，最终 QA/试玩保持独立")
        if not set(self.engines) <= ENGINE_IDS:
            raise ValueError("互评引擎无效")
        if any(not path or path.startswith(("/", "\\")) or ".." in path.split("/") for path in self.paths):
            raise ValueError("互评路径须为工程内的相对路径模式")
        return self


class PeerReviewConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    max_reviews_per_round: int = Field(3, strict=True, ge=1, le=12)
    policies: list[ReviewPolicy] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def unique(self):
        if len({rule.id for rule in self.policies}) != len(self.policies):
            raise ValueError("互评策略 id 重复")
        if self.enabled and not self.policies:
            raise ValueError("启用互评须提供至少一项策略")
        return self


def schedule_reviews(team, run):
    snapshot = team._harness(run)
    config = PeerReviewConfig.model_validate(snapshot.content.get("peer_review", {}) if snapshot else {})
    if not config.enabled:
        return False
    project = team.services.storage.get_project(run["project_id"])
    tasks = run["tasks"]
    existing = {(task["peer_review"]["author_task_id"], task["peer_review"]["policy"]["id"])
                for task in tasks if task.get("peer_review")}
    counts = {}
    for task in tasks:
        if task.get("peer_review"):
            round_id = task.get("recovery_round", "initial")
            counts[round_id] = counts.get(round_id, 0) + 1
    additions = []
    for author in list(tasks):
        if author["status"] != "pending" or author.get("peer_review"):
            continue
        for policy in config.policies:
            if run.get("expert_roles") is not None and policy.reviewer_role not in run["expert_roles"]:
                continue
            if (author["role"] not in policy.author_roles or policy.engines and project["engine"] not in policy.engines
                    or (author["id"], policy.id) in existing):
                continue
            reviewer = snapshot.roles[policy.reviewer_role]
            if reviewer.engines and project["engine"] not in reviewer.engines:
                continue
            round_id = author.get("recovery_round", "initial")
            if counts.get(round_id, 0) >= config.max_reviews_per_round:
                omitted = dict(author_task_id=author["id"], policy_id=policy.id, reason="round_review_limit")
                if omitted not in run.setdefault("peer_review_omitted", []):
                    run["peer_review_omitted"].append(omitted)
                continue
            identity = "peer_" + hashlib.sha256(json.dumps([author["id"], policy.id]).encode()).hexdigest()[:16]
            review = team._task(identity, policy.reviewer_role, "交叉复核：" + author["title"][:50],
                "独立复核上游产出并提交 report_peer_review。只读取当前源码与证据，不修改工程，不代替最终 QA 或试玩。\n关注点：" + policy.focus,
                [author["id"]])
            review["peer_review"] = dict(author_task_id=author["id"], author_role=author["role"], policy=policy.model_dump())
            review["recovery_round"] = round_id
            if author.get("max_stage_tokens"):
                review["peer_review_budget_stage"] = author["id"]
            # A downstream consumer sees review findings before using the handoff.
            for dependent in tasks:
                if not dependent.get("peer_review") and author["id"] in dependent["depends_on"]:
                    dependent["depends_on"].append(identity)
            additions.append(review)
            counts[round_id] = counts.get(round_id, 0) + 1
            existing.add((author["id"], policy.id))
    tasks.extend(additions)
    return bool(additions)


def open_findings(run, storage):
    """Only current, newer reviews of the same scope can supersede earlier evidence."""
    covered, issues = set(), []
    for task in reversed(run.get("tasks", [])):
        target, report = task.get("peer_review"), task.get("peer_review_report")
        if not target or not report or report.get("not_applicable"):
            continue
        policy_id = target["policy"]["id"]
        uncovered = {path: revision for path, revision in report.get("files", {}).items()
                     if (policy_id, path) not in covered}
        if not uncovered:
            continue
        stale = []
        for path, revision in uncovered.items():
            try:
                if storage.read_game_bytes_snapshot(run["project_id"], path)[1] != revision:
                    stale.append(path)
            except (ValueError, OSError):
                stale.append(path)
        if stale:
            issues.append(dict(severity="major", owner=target["author_role"], path=stale[0],
                detail="交叉复核证据已过期，需对修改后的文件重新复核：" + ", ".join(stale), review_task_id=task["id"], policy_id=policy_id))
            continue
        issues.extend({**issue, "review_task_id": task["id"], "policy_id": policy_id}
                      for issue in report.get("issues", []) if issue["path"] in uncovered and issue["severity"] in {"major", "blocker"})
        covered.update((policy_id, path) for path in uncovered)
    return issues


def review_scope(run, task, storage):
    target = task["peer_review"]
    author = next(item for item in run["tasks"] if item["id"] == target["author_task_id"])
    paths = {item["path"] for item in author.get("changes", []) if not item.get("deleted")}
    paths.update(author.get("required_artifacts", []))
    patterns = target["policy"]["paths"]
    paths = {path for path in paths if not patterns or any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)}
    findings = [issue for issue in open_findings(run, storage) if issue["policy_id"] == target["policy"]["id"]]
    paths.update(issue["path"] for issue in findings)
    available = set(storage.list_game_files(run["project_id"]))
    paths &= available
    paths = {path for path in paths if PurePosixPath(path).suffix.lower() in TEXT_SUFFIXES}
    return dict(required_paths=sorted(paths), prior_findings=findings,
                author_task_id=author["id"], author_role=author["role"], focus=target["policy"]["focus"])
