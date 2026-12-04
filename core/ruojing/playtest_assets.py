"""Portable scenario definitions and fresh, revision-bound standalone replays."""
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .history import manifest_revision
from .playtest_dependencies import DependencyTrace, check_build_receipt
from .playtesting import PlayScenario, ReplayScenario, run_scenario, scenario_key
from .storage import IGNORED_DIRS, VCS_DIRS, _atomic_write
from .web_artifact import DSL_ENTRY


class ScenarioAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    scenario: PlayScenario | ReplayScenario = Field(union_mode="left_to_right")
    source_revision: str = Field("", max_length=128)
    source_evidence_id: str = Field("", max_length=80)

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("只支持整数 schema_version=1")
        return value


def read_json(path: Path, *, limit=2_000_000):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"JSON 文件超过 {limit} 字节限制")
    return json.loads(data.decode("utf-8-sig"))


def load_scenario(path: Path) -> ScenarioAsset:
    data = read_json(path, limit=256_000)
    if isinstance(data, dict) and "schema_version" not in data and "scenario" not in data:
        data = {"scenario": data}  # Existing plain scenario files remain usable.
    return ScenarioAsset.model_validate(data)


def export_scenario(report_path: Path, destination: Path) -> ScenarioAsset:
    report = read_json(report_path)
    if not isinstance(report, dict) or report.get("ok") is not True or not report.get("scenario"):
        raise ValueError("只能从已通过且包含 scenario 的试玩记录导出场景")
    asset = ScenarioAsset(scenario=report["scenario"],
                          source_revision=report.get("revision", ""), source_evidence_id=report.get("id", ""))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(asset.model_dump_json(indent=2) + "\n")
    return asset


def source_manifest(root: Path, *, check_build=False) -> dict:
    files = {}
    def fail(error):
        raise error
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        folder = Path(directory)
        dirs[:] = [name for name in dirs if name not in IGNORED_DIRS and not (folder / name).is_symlink()
                   and not getattr(folder / name, "is_junction", lambda: False)()]
        for name in names:
            path = folder / name
            if name not in VCS_DIRS and path.is_file() and not path.is_symlink():
                with path.open("rb") as stream:
                    files[path.relative_to(root).as_posix()] = {"hash": hashlib.file_digest(stream, "sha256").hexdigest()}
    if check_build:
        check_build_receipt(root, files)
    return files


def source_revision(root: Path) -> str:
    """Use the same path + per-file digest construction as Storage.game_revision."""
    return manifest_revision(source_manifest(root))


async def replay_scenario(browser: str, game: Path, asset_path: Path, output: Path, *,
                          production=False, trace_dependencies=False) -> dict:
    game, output = game.resolve(), output.resolve()
    if not (game / "index.html").is_file() and not (game / DSL_ENTRY).is_file():
        raise ValueError("游戏目录缺少 index.html")
    if output.is_relative_to(game):
        raise ValueError("重放输出目录必须位于游戏源码目录之外，避免修改被测版本")
    asset = load_scenario(asset_path)
    scenario = asset.scenario
    if scenario.entry == "index.html" and not (game / scenario.entry).is_file():
        scenario = scenario.model_copy(update={"entry": DSL_ENTRY})
    files = source_manifest(game, check_build=trace_dependencies)
    revision = manifest_revision(files)
    output.mkdir(parents=True, exist_ok=False)
    trace = DependencyTrace(files) if trace_dependencies else None
    options = {"dependency_trace": trace} if trace is not None else {}
    result = await run_scenario(browser, game, output, scenario, production=production, **options)
    result.update(scenario=scenario.model_dump(), revision=revision, source_revision=asset.source_revision,
                  kind="standalone_playtest", evidence_scope="standalone")
    if trace is not None:
        result["dependencies"] = trace.report(result["entry"])
    if source_revision(game) != revision:
        result["ok"] = False
        result["errors"].append("重放期间源码发生变化，请对最新版本重新运行")
    _atomic_write(output / "report.json", json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
    return result


def compare_performance(before: dict, after: dict) -> dict:
    reasons = []
    for label, report in (("基线", before), ("当前", after)):
        if not isinstance(report, dict):
            raise ValueError(label + "报告必须是 JSON 对象")
        for field in ("scenario", "performance", "capture_environment"):
            if not isinstance(report.get(field), dict):
                raise ValueError(label + "报告缺少对象字段 " + field)
        ReplayScenario.model_validate(report["scenario"])
        for field in ("frames", "metrics", "metric_deltas", "environment"):
            if field in report["performance"] and not isinstance(report["performance"][field], dict):
                raise ValueError(label + "性能字段必须是对象：" + field)
        if report.get("ok") is not True:
            reasons.append(label + "场景未通过")
        if report["performance"].get("available") is not True:
            reasons.append(label + "性能采样不可用")
        count = report["performance"].get("frames", {}).get("sample_count", 0)
        if type(count) is not int or count < 60:
            reasons.append(label + "帧采样不足 60 个间隔")
        if not all(report["performance"].get("environment", {}).get(key) for key in ("browser", "host_id", "rendering")):
            reasons.append(label + "缺少浏览器或主机环境")
        if not all(report["capture_environment"].get(key) for key in ("width", "height", "device_scale_factor")):
            reasons.append(label + "缺少视口条件")
        if report.get("scenario", {}).get("seed") is None:
            reasons.append(label + "未固定随机种子")
    if scenario_key(before.get("scenario")) != scenario_key(after.get("scenario")):
        reasons.append("场景定义不同")
    if before.get("capture_environment") != after.get("capture_environment"):
        reasons.append("截图/视口条件不同")
    if before.get("performance", {}).get("environment") != after.get("performance", {}).get("environment"):
        reasons.append("浏览器或主机环境不同")
    changes = {}
    if not reasons:
        for section in ("frames", "metrics", "metric_deltas"):
            first, second = before["performance"].get(section, {}), after["performance"].get(section, {})
            for key in (first.keys() & second.keys()) - {"sample_count", "long_frame_definition_ms", "sufficient_sample"}:
                if (type(first[key]) in (int, float) and type(second[key]) in (int, float)
                        and math.isfinite(first[key]) and math.isfinite(second[key])):
                    changes[f"{section}.{key}"] = dict(before=first[key], after=second[key], delta=second[key] - first[key])
    return dict(comparable=not reasons, reasons=reasons, changes=changes,
                revisions=[before.get("revision"), after.get("revision")],
                note="诊断差值，不设自动通过阈值；应重复测量确认波动，不代表长期性能。")
