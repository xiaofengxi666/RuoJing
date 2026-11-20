"""Build capabilities shared by the compiler, HTTP API, agent tools and web UI."""
import json
from pathlib import Path
from typing import Literal

BUILD_CAPABILITIES = json.loads(Path(__file__).with_name("build-capabilities.json").read_text("utf-8"))
DSL_TARGETS = tuple(target["id"] for target in BUILD_CAPABILITIES["exports"]["dsl"])
EXPORT_TARGETS = tuple(dict.fromkeys(target["id"] for targets in BUILD_CAPABILITIES["exports"].values() for target in targets))
ExportTarget = Literal[EXPORT_TARGETS]


def export_targets(engine: str) -> list[dict]:
    return [dict(target) for target in BUILD_CAPABILITIES["exports"].get(engine, [])]


def verification_label(value: str) -> str:
    return BUILD_CAPABILITIES["verification"].get(value, value)
