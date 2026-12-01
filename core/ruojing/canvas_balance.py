"""Persist the latest headless balance measurement alongside the canvas."""
import asyncio
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .dsl_properties import read_sources
from .runtime.rollout import RunLease
from .storage import FileConflictError, _write_json


class BalanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seeds: int = Field(default=6, ge=1, le=20)


class StrategyCounts(BaseModel):
    runs: int = Field(ge=0)
    win: int = Field(ge=0)
    lose: int = Field(ge=0)
    unfinished: int = Field(ge=0)
    crashed: int = Field(ge=0)


class ObservedRange(BaseModel):
    min: float
    max: float


class BalanceFinding(BaseModel):
    code: str
    severity: Literal["error", "warning"]
    message: str
    file: str | None = None
    line: int | None = None


class CanvasBalanceReport(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    source_revision: str
    seeds: int
    strategies: dict[str, StrategyCounts]
    ranges: dict[str, ObservedRange]
    settled_seconds: list[float]
    diagnostics: list[BalanceFinding]
    truncated: bool
    stale: bool = False


def latest(storage, pid):
    with storage._lock:
        path = storage.project_dir(pid) / "canvas-balance.json"
        if not path.is_file():
            return None
        report = CanvasBalanceReport.model_validate_json(path.read_bytes())
        report.stale = report.source_revision != storage.source_revision(pid)
        return report


def _snapshot(storage, pid, destination):
    with storage._lock:
        revision = storage.source_revision(pid)
        sources = read_sources(storage, pid)
    for name, data in sources.items():
        (destination / name).write_bytes(data)
    return revision


def _save(storage, pid, report):
    with storage._lock:
        if report.source_revision != storage.source_revision(pid):
            raise FileConflictError("试玩期间源码已改变，请使用新版本重新试玩")
        _write_json(storage.project_dir(pid) / "canvas-balance.json", report.model_dump())


async def measure(storage, engine, pid, seeds):
    with closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-balance")):
        with tempfile.TemporaryDirectory(prefix="rj-balance-") as folder:
            snapshot = Path(folder)
            revision = await asyncio.to_thread(_snapshot, storage, pid, snapshot)
            result = await engine.bots(snapshot, seeds=seeds)
        data = result.details.get("balance")
        if data is None:
            # Includes compiler failures and explicit skips such as native externs.
            raise ValueError(result.log)
        try:
            report = CanvasBalanceReport(
                source_revision=revision, seeds=seeds, strategies=data["strategies"],
                ranges={**data["states"], **data["entityProperties"]}, settled_seconds=data["settledSeconds"],
                diagnostics=result.diagnostics, truncated=data["truncated"],
            )
        except (KeyError, TypeError, ValidationError) as error:
            raise ValueError("编译器缺少有效的平衡性统计，请检查 DSL 编译器版本") from error
        await asyncio.to_thread(_save, storage, pid, report)
        return report
