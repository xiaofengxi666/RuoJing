"""Always-on 成果汇报：每次常驻运行结束或暂停时，把结果落地为项目内的 Markdown 文件。

汇报只整理运行记录中已有的事实（状态、验收、改动、模型用量），不额外调用模型。
"""
import json
import re
from datetime import datetime

from .events import now
from .history import HistoryError
from .run_status import AWAITING_USER
from .storage import _atomic_write, _write_json, safe_join
from .usage import by_model, cache_rate, network_attempts_text

MAX_REPORTS = 200
NAME = re.compile(r"\d{8}-\d{6}-sched_[a-z0-9]+-\d+(-[a-z_]+)?\.md")
STATUS = {"completed": "已完成", "failed": "失败", "incomplete": "未完成", "cancelled": "已取消",
          "interrupted": "等待恢复", "awaiting_approval": "等待确认计划"}
TASK_STATUS = {**STATUS, "pending": "待执行", "running": "执行中"}
CHANGE = {"added": "新增", "deleted": "删除", "modified": "修改"}


def cell(value, limit=200):
    text = " ".join(str(value or "").split())
    return (text[:limit] + "…" if len(text) > limit else text).replace("|", "\\|") or "—"


class Reports:
    def __init__(self, storage):
        self.storage = storage

    def root(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "reports")

    def list(self, pid):
        path = self.root(pid) / "index.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else []

    def read(self, pid, name):
        entry = next((r for r in self.list(pid) if r["name"] == name), None) if NAME.fullmatch(name) else None
        if entry is None:
            raise KeyError(name)
        return dict(entry, content=safe_join(self.root(pid), name).read_text("utf-8"))

    def write(self, pid, job, run, *, occurrence, stamp=None):
        """调用方持有 storage 锁；返回索引条目。"""
        index = self.list(pid)
        existing = next((entry for entry in index if entry["schedule_id"] == job["id"]
                         and entry["run_id"] == run["id"] and entry["occurrence"] == occurrence
                         and entry["status"] == run["status"]), None)
        if existing and safe_join(self.root(pid), existing["name"]).is_file():
            return existing
        stamp = existing["created_at"] if existing else stamp or now()
        suffix = "" if run["status"] in STATUS and run["status"] not in AWAITING_USER else "-" + run["status"]
        name = f"{datetime.fromisoformat(stamp).strftime('%Y%m%d-%H%M%S')}-{job['id']}-{occurrence}{suffix}.md"
        root = self.root(pid)
        content = self.render(self.storage.get_project(pid), job, run, occurrence, stamp)
        _atomic_write(safe_join(root, name), content.encode("utf-8"))
        entry = dict(name=name, schedule_id=job["id"], schedule_name=job["name"], run_id=run["id"],
                     status=run["status"], occurrence=occurrence, created_at=stamp, size=len(content.encode("utf-8")))
        index = [r for r in index if r["name"] != name] + [entry]
        for old in index[:-MAX_REPORTS]:
            safe_join(root, old["name"]).unlink(missing_ok=True)
        _write_json(root / "index.json", index[-MAX_REPORTS:])
        return entry

    def changes(self, pid, run):
        identity = run.get("version_id")
        if not identity:
            return None, "本轮没有保存工程版本。"
        try:
            current = self.storage.history.get(pid, identity)
            parent = self.storage.history.get(pid, current["parent_id"]) if current.get("parent_id") else {"files": {}}
        except (KeyError, HistoryError, OSError) as error:
            return None, f"无法读取版本 {identity}：{error}"
        rows = []
        for path in sorted(current["files"].keys() | parent["files"].keys()):
            old, new = parent["files"].get(path), current["files"].get(path)
            if old != new:
                rows.append((CHANGE["added" if old is None else "deleted" if new is None else "modified"], path,
                             old["size"] if old else 0, new["size"] if new else 0))
        return rows, identity

    def render(self, project, job, run, occurrence, stamp):
        status = STATUS.get(run["status"], run["status"])
        if job["run_count"] >= job["max_runs"]:
            follow = "已达到执行次数上限，不再派发"
        elif not job["enabled"]:
            follow = "已暂停后续派发" + (f"：{cell(job['last_error'])}" if job["last_error"] else "")
        else:
            follow = "下次执行：" + job["next_run_at"]
        lines = [f"# 常驻任务汇报：{job['name']}", "",
                 f"- 项目：{project['name']}（{project['id']}）",
                 f"- 运行：{run['id']} · 第 {occurrence} / {job['max_runs']} 次 · 结果：**{status}**",
                 f"- 开始：{run.get('created_at') or '—'} · 结束：{run.get('finished_at') or '—'} · 汇报生成：{stamp}",
                 f"- 后续安排：{follow}"]
        routing = run.get("routing") or {}
        if routing.get("strategy"):
            lines.append(f"- 执行路径：{routing['strategy']}{' · 已升级' if routing.get('escalated') else ''} · {routing.get('reason', '')}")
        lines += ["", "## 执行要求", "", *("> " + line for line in run["prompt"].splitlines() or [""]), ""]
        if run.get("error"):
            lines += ["## 需要处理", "", run["error"], ""]
        lines += ["## 交付说明", "", run.get("summary") or "（本轮没有交付说明）", ""]

        tasks = run.get("tasks") or []
        lines += ["## 任务与验收", ""]
        if tasks:
            lines += ["| 任务 | 负责 | 状态 | 验收 |", "| --- | --- | --- | --- |"]
            issues = []
            for task in tasks:
                verdicts = [v for v in (task.get("qa"), task.get("experience")) if v]
                verdict = "；".join(("通过" if v.get("passed") else "未通过") + "：" + cell(v.get("summary"), 80) for v in verdicts)
                lines.append(f"| {cell(task.get('title'), 60)} | {cell(task.get('role'), 20)} | {cell(TASK_STATUS.get(task.get('status'), task.get('status')), 20)} | {verdict or '—'} |")
                issues += [f"- {cell(task.get('title'), 40)}：{cell(i.get('detail'), 300)}" for v in verdicts for i in v.get("issues", [])]
            if issues:
                lines += ["", "### 未解决的验收问题", "", *issues[:20]]
                if len(issues) > 20:
                    lines.append(f"- 另有 {len(issues) - 20} 项，见运行记录")
        else:
            lines.append("本轮没有执行任务。")

        rows, note = self.changes(project["id"], run)
        lines += ["", "## 工程改动", ""]
        if rows is None:
            lines.append(note)
        elif not rows:
            lines.append(f"版本 {note} 与上一版本相比没有文件变化。")
        else:
            lines += [f"版本 {note}，共 {len(rows)} 个文件：", ""]
            lines += [f"- {kind} `{path}`（{before} → {after} 字节）" for kind, path, before, after in rows[:50]]
            if len(rows) > 50:
                lines.append(f"- 另有 {len(rows) - 50} 个文件，可在版本历史查看")

        lines += ["", "## 模型用量", ""]
        models = by_model(call for calls in (run.get("session_model_calls") or {}).values() for call in calls)
        if models:
            lines += ["| 模型 | 模型调用 | 网络尝试 | 失败 | 已报告输入 Token | 缓存命中（明细覆盖的输入） | 已报告输出 Token | 调用耗时 |",
                      "| --- | --- | --- | --- | --- | --- | --- | --- |"]
            for model, b in sorted(models.items()):
                unknown = f"（{b['unknown_calls']} 次未知）" if b["unknown_calls"] else ""
                written = f"（写入 {b['cache_creation_tokens']}）" if b["cache_creation_tokens"] else ""
                coverage = f"（{b['cache_covered_prompt_tokens']}/{b['prompt_tokens']}）" if b["prompt_tokens"] else ""
                lines.append(f"| {cell(model, 60)} | {b['calls']} | {network_attempts_text(b)} | {b['failed']} | {b['prompt_tokens']}{unknown} | "
                             f"{cache_rate(b)}{coverage}{written} | {b['completion_tokens']}{unknown} | {b['elapsed_ms'] / 1000:.1f} 秒 |")
        usage = run.get("usage") or {}
        if models:
            prompt = sum(b["prompt_tokens"] for b in models.values())
            completion = sum(b["completion_tokens"] for b in models.values())
            lines += ["", f"逐次调用已报告输入 {prompt} Token，输出 {completion} Token。", ""]
        else:
            lines += ["", f"运行记录合计输入 {usage.get('prompt_tokens', 0)} Token，输出 {usage.get('completion_tokens', 0)} Token。", ""]
        return "\n".join(lines)
