"""Freeze directory instructions for the paths in each task, sharing the run's knowledge budgets."""
import os
import re
from pathlib import PurePosixPath

from .library import MAX_CATALOG_KNOWLEDGE, PINNED_KNOWLEDGE_BUDGET, digest


def _rule_paths(task):
    files = [*task.get("owned_files", []), *task.get("required_artifacts", [])]
    brief = task.get("title", "") + "\n" + task.get("instructions", "")
    quoted = r'''(?P<quote>["'`])(?P<path>[^"'`\r\n]+)(?P=quote)'''
    bare = r"(?<![A-Za-z0-9_./:\\-])(?:res://|\./)?[\w.-]+(?:[/\\][\w.-]*)+"
    mentioned = [match["path"] or match[0] for match in re.finditer(f"{quoted}|{bare}", brief)]
    directories = {}
    for path, is_file in [*((path, True) for path in files), *((path, False) for path in mentioned)]:
        path = path.strip().replace("\\", "/").removeprefix("res://")
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts or ":" in path or "\x00" in path:
            continue
        # A path mentioned in the brief can itself be a directory, even with a dotted name.
        directories_to_check = relative.parents if is_file else (relative, *relative.parents)
        for directory in directories_to_check:
            if directory.parts:
                name = (directory / "AGENTS.md").as_posix()
                directories.setdefault(os.path.normcase(name), name)
    return sorted(directories.values(), key=lambda name: (name.count("/"), name))


def freeze_task_rules(services, run, tasks):
    context = run.get("context", {})
    scopes = context.get("task_rules")
    # A missing field identifies old runs. Their saved knowledge is already complete.
    if scopes is None or not context.get("knowledge_enabled"):
        return
    for task in tasks:
        if task["id"] in scopes:
            continue
        pinned = sum(len(item["content"]) for item in context.get("knowledge", [])
                     if not item.get("roles") or task["role"] in item["roles"])
        shelf_count = sum(1 for item in context.get("knowledge_catalog", [])
                          if not item.get("roles") or task["role"] in item["roles"])
        scope = {"knowledge": [], "knowledge_catalog": [], "knowledge_index": []}
        for name in _rule_paths(task):
            item = services.storage.project_instructions(run["project_id"], name)
            if not item:
                continue
            if pinned + len(item["content"]) <= PINNED_KNOWLEDGE_BUDGET:
                scope["knowledge"].append(item)
                pinned += len(item["content"])
            elif shelf_count < MAX_CATALOG_KNOWLEDGE:
                scope["knowledge_catalog"].append(dict(item, digest=digest(item["content"])))
                shelf_count += 1
            else:
                scope["knowledge_index"].append(services.library.freeze_knowledge(item))
        scopes[task["id"]] = scope


def task_context(run, task_id):
    context = run.get("context", {})
    scope = context.get("task_rules", {}).get(task_id)
    if not scope:
        return context
    return {**context, **{key: [*context.get(key, []), *items] for key, items in scope.items()}}
