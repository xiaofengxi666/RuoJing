"""Private Godot sources for one run. Thin specialization over run_staging.

Engine caches and existing exports stay at their owner; recorded Godot export presets
publish atomically alongside validated source files.
"""
from pathlib import Path

from . import run_staging
from .engines.godot import PRESETS

NAMESPACE = "godot-staging"
LABEL = "Godot"


def staged_dir(store, pid, rid) -> Path:
    return run_staging.staged_dir(store, pid, rid, namespace=NAMESPACE, label=LABEL)


def clear_candidate(store, pid, rid) -> None:
    """Discard this run's private worktree after its terminal delivery was persisted."""
    run_staging.clear_candidate(store, pid, rid, namespace=NAMESPACE, label=LABEL)


def begin(store, pid, rid) -> Path:
    """Create the initial candidate before the first tool call, or reuse its saved edits."""
    return run_staging.begin(store, pid, rid, namespace=NAMESPACE, export_presets=PRESETS, label=LABEL)


def revision(store, pid, rid) -> str:
    return run_staging.revision(store, pid, rid, namespace=NAMESPACE, label=LABEL)


def changed(store, pid, rid) -> bool:
    return run_staging.changed(store, pid, rid, namespace=NAMESPACE, export_presets=PRESETS, label=LABEL)


def record_export(store, pid, rid, target=None) -> None:
    """After a successful Godot export, bind the entry and its sidecars to the current source."""
    run_staging.record_export(store, pid, rid, target, export_presets=PRESETS, namespace=NAMESPACE, label=LABEL)


def publish(store, pid, rid, *, expected_revision: str) -> list[str]:
    """Install exactly the validated source set. A retry only completes the recorded transaction."""
    return run_staging.publish(
        store, pid, rid, expected_revision=expected_revision,
        namespace=NAMESPACE, export_presets=PRESETS, label=LABEL,
    )
