"""Anonymous event storage and aggregate feedback for a published work."""
import os
import sqlite3
from collections import Counter
from math import floor
from statistics import fmean, quantiles
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 90
DAY_SECONDS = 86400
GRID_SIZE = 64
MIN_SUGGESTION_SAMPLES = 5
MAX_COORDINATE = 2**53 - 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry_events (
    id INTEGER PRIMARY KEY, event_type TEXT NOT NULL, stage TEXT,
    grid_x INTEGER, grid_y INTEGER, duration_seconds REAL, outcome TEXT, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS telemetry_expiration ON telemetry_events(created_at);
"""


class TelemetryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class TelemetryEvent(TelemetryModel):
    consent: Literal[True]
    event_type: Literal["stage_reach", "stage_exit", "death", "session_end"]
    stage: str | None = Field(default=None, min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_\u4e00-\u9fff-]{1,48}$")
    x: float | None = Field(default=None, ge=-MAX_COORDINATE, le=MAX_COORDINATE)
    y: float | None = Field(default=None, ge=-MAX_COORDINATE, le=MAX_COORDINATE)
    duration_seconds: float | None = Field(default=None, ge=0, le=7200)
    outcome: Literal["win", "lose", "quit"] | None = None

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value):
        if value is not True:
            raise ValueError("必须明确同意匿名统计")
        return value

    @model_validator(mode="after")
    def event_fields(self):
        if self.x is not None or self.y is not None:
            if self.event_type != "death" or self.x is None or self.y is None:
                raise ValueError("仅死亡事件支持成对的位置坐标")
        if self.duration_seconds is not None and self.event_type not in {"session_end", "stage_exit"}:
            raise ValueError("仅单局结束或阶段退出事件支持时长")
        return self


class StageFunnelItem(TelemetryModel):
    stage: str
    reached: int
    exited: int
    deaths: int
    exit_rate: float


class HeatmapCell(TelemetryModel):
    grid_x: int
    grid_y: int
    count: int


class DurationStats(TelemetryModel):
    count: int
    avg_seconds: float | None
    p50_seconds: float | None
    p90_seconds: float | None


class TelemetryContractSuggestion(TelemetryModel):
    category: Literal["experience", "tuning"]
    title: str
    summary: str
    suggested_criterion_description: str


class TelemetrySummary(TelemetryModel):
    post_id: str
    retention_days: int
    total_events: int
    funnel: list[StageFunnelItem]
    death_heatmap: list[HeatmapCell]
    session_duration: DurationStats
    contract_suggestions: list[TelemetryContractSuggestion]


def retention_policy_days() -> int:
    try:
        days = int(os.environ.get("RUOJING_TELEMETRY_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS)))
        if 1 <= days <= MAX_RETENTION_DAYS:
            return days
    except ValueError:
        pass
    raise ValueError(f"RUOJING_TELEMETRY_RETENTION_DAYS 必须是 1–{MAX_RETENTION_DAYS} 的整数")


def prune_expired(db: sqlite3.Connection, now: int, retention_days: int) -> None:
    db.execute("PRAGMA secure_delete=ON")
    db.execute("DELETE FROM telemetry_events WHERE created_at < ?", (now - retention_days * DAY_SECONDS,))


def insert_event(db: sqlite3.Connection, event: TelemetryEvent, now: int) -> None:
    db.execute(
        """INSERT INTO telemetry_events(event_type,stage,grid_x,grid_y,duration_seconds,outcome,created_at)
           VALUES(?,?,?,?,?,?,?)""",
        (event.event_type, event.stage, floor(event.x / GRID_SIZE) if event.x is not None else None,
         floor(event.y / GRID_SIZE) if event.y is not None else None, event.duration_seconds, event.outcome, now),
    )


def _duration_stats(db: sqlite3.Connection, since: int) -> DurationStats:
    durations = [row[0] for row in db.execute(
        """SELECT duration_seconds FROM telemetry_events
           WHERE created_at >= ? AND event_type='session_end' AND duration_seconds IS NOT NULL""", (since,),
    )]
    if len(durations) < 2:
        return DurationStats(count=len(durations), avg_seconds=None, p50_seconds=None, p90_seconds=None)
    deciles = quantiles(durations, n=10, method="inclusive")
    return DurationStats(count=len(durations), avg_seconds=fmean(durations), p50_seconds=deciles[4], p90_seconds=deciles[8])


def _heatmap(db: sqlite3.Connection, since: int) -> tuple[list[HeatmapCell], dict[str, HeatmapCell]]:
    cells: Counter[tuple[int, int]] = Counter()
    stage_hotspots: dict[str, HeatmapCell] = {}
    for stage, x, y, count in db.execute(
        """SELECT stage, grid_x, grid_y, count(*) AS deaths FROM telemetry_events
           WHERE created_at >= ? AND event_type='death' AND grid_x IS NOT NULL AND grid_y IS NOT NULL
           GROUP BY stage, grid_x, grid_y ORDER BY deaths DESC, grid_x, grid_y""", (since,),
    ):
        cells[x, y] += count
        if stage is not None and stage not in stage_hotspots:
            stage_hotspots[stage] = HeatmapCell(grid_x=x, grid_y=y, count=count)
    sorted_cells = sorted(cells.items(), key=lambda cell: (-cell[1], cell[0]))
    return [HeatmapCell(grid_x=x, grid_y=y, count=count) for (x, y), count in sorted_cells], stage_hotspots


def _suggestions(funnel: list[StageFunnelItem], hotspots: dict[str, HeatmapCell]) -> list[TelemetryContractSuggestion]:
    suggestions = []
    for item in funnel:
        stage = item.stage
        if item.reached >= MIN_SUGGESTION_SAMPLES and item.exit_rate >= 0.5:
            suggestions.append(TelemetryContractSuggestion(
                category="experience", title=f"{stage} 的阶段退出集中",
                summary=f"记录到 {item.reached} 次到达、{item.exited} 次退出，退出次数为到达次数的 {item.exit_rate:.0%}。",
                suggested_criterion_description=f"补充 {stage} 的难度和引导契约及回归场景，验证提示、目标和完成阶段的路径。",
            ))
        cell = hotspots.get(stage)
        if cell and cell.count >= MIN_SUGGESTION_SAMPLES and cell.count * 2 >= item.deaths:
            position = f"({cell.grid_x}, {cell.grid_y})"
            suggestions.append(TelemetryContractSuggestion(
                category="tuning", title=f"{stage} 的死亡位置集中",
                summary=f"网格 {position} 记录到 {cell.count} 次死亡，占该阶段 {item.deaths} 次死亡的 {cell.count / item.deaths:.0%}。",
                suggested_criterion_description=f"复现 {stage} 网格 {position} 的危险交互，补充危险提示与可避让路径的回归场景。",
            ))
    return suggestions


def summarize(db: sqlite3.Connection, post_id: str, now: int, days: int) -> TelemetrySummary:
    since = now - days * DAY_SECONDS
    stage_counts = db.execute(
        """SELECT stage, sum(event_type='stage_reach'), sum(event_type='stage_exit'), sum(event_type='death')
           FROM telemetry_events WHERE created_at >= ? AND stage IS NOT NULL
             AND event_type IN ('stage_reach', 'stage_exit', 'death') GROUP BY stage ORDER BY stage""", (since,),
    )
    funnel = [
        StageFunnelItem(stage=stage, reached=reached, exited=exited, deaths=deaths,
                        exit_rate=exited / reached if reached else 0.0)
        for stage, reached, exited, deaths in stage_counts
    ]
    heatmap, hotspots = _heatmap(db, since)
    total_events = db.execute("SELECT count(*) FROM telemetry_events WHERE created_at >= ?", (since,)).fetchone()[0]
    return TelemetrySummary(post_id=post_id, retention_days=days, total_events=total_events,
                            funnel=funnel, death_heatmap=heatmap, session_duration=_duration_stats(db, since),
                            contract_suggestions=_suggestions(funnel, hotspots))
