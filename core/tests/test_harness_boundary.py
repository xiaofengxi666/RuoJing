import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1] / "ruojing"


def imports(source, package):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield f"{module}.{alias.name}"


def forbidden(name, layer):
    root, *tail = name.split(".")
    if layer == "harness":
        return root not in sys.stdlib_module_names and not name.startswith("ruojing.harness.")
    return root in {"fastapi", "starlette"} or (root == "ruojing" and bool(tail)
            and (tail[0] in {"app", "sdk"} or tail[0].endswith("_api")))


@pytest.mark.parametrize("layer", ["harness", "runtime"])
def test_import_boundaries(layer):
    violations = []
    for path in (ROOT / layer).rglob("*.py"):
        package = ".".join(("ruojing", *path.parent.relative_to(ROOT).parts))
        for name in imports(path.read_text("utf-8"), package):
            if forbidden(name, layer):
                violations.append((path.relative_to(ROOT), name))
    assert not violations


@pytest.mark.parametrize("statement, layer, blocked", [
    ("from . import metrics", "harness", False), ("from collections import Counter", "harness", False),
    ("from .. import services", "harness", True), ("import ruojing.engines", "harness", True),
    ("from ..sdk import RuoJingClient", "runtime", True), ("from .. import history_api", "runtime", True),
    ("from fastapi import Request", "runtime", True), ("from ..harness import memory", "runtime", False),
])
def test_boundary_recognizes_absolute_and_relative_imports(statement, layer, blocked):
    name, = imports(statement, f"ruojing.{layer}")
    assert forbidden(name, layer) is blocked
