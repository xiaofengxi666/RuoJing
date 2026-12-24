"""Compare complete DSL authoring snapshots and apply a selected overlay by revision."""
import asyncio
import hashlib
import shutil
import stat
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated

from pydantic import Field, TypeAdapter, ValidationError, field_validator

from . import canvas_experience
from .canvas_experience import ExperienceGoal, ExperienceModel, ExperienceSample, Revision
from .history import manifest_revision
from .paths import filesystem_path, portable_path_parts
from .runtime.rollout import RunLease
from .storage import FileConflictError, IGNORED_DIRS, PathError, _write_json, content_revision, new_id, safe_join

_FILENAME = "canvas-variants.json"
_RESERVED = {name.casefold() for name in IGNORED_DIRS} | {"runtime", "export"}
VariantId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")]
FileName = Annotated[str, Field(min_length=1, max_length=2000)]
FileText = Annotated[str, Field(max_length=100_000)]
EndingCounts = dict[Annotated[str, Field(min_length=1)], Annotated[int, Field(gt=0)]]
_ENDINGS = TypeAdapter(EndingCounts)


def _portable_files(files):
    normalized, spellings = {}, {}
    for name, content in files.items():
        path = name.replace("\\", "/")
        parts = portable_path_parts(path, context="变体中有")
        if any(part.casefold() in _RESERVED for part in parts):
            raise PathError(f"变体不能修改保留路径 {path}")
        if path in normalized:
            raise PathError(f"变体中有重复文件路径 {path}")
        for length in range(1, len(parts) + 1):
            prefix = "/".join(parts[:length])
            if spellings.setdefault(prefix.casefold(), prefix) != prefix:
                raise PathError(f"变体文件路径存在大小写冲突 {path}")
        normalized[path] = content
    if any(parent.as_posix() in normalized for path in normalized for parent in PurePosixPath(path).parents):
        raise PathError("变体中有同一路径被同时用作文件和目录")
    return normalized


class VariantSpec(ExperienceModel):
    id: VariantId
    label: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=400)
    files: dict[FileName, FileText] = Field(min_length=1, max_length=6)

    @field_validator("files")
    @classmethod
    def portable_files(cls, value):
        return _portable_files(value)


class VariantCompareIn(ExperienceModel):
    expected_source_revision: Revision
    goal: ExperienceGoal
    variants: list[VariantSpec] = Field(min_length=1, max_length=3)

    @field_validator("variants")
    @classmethod
    def unique_ids(cls, variants):
        if len({spec.id for spec in variants}) != len(variants):
            raise ValueError("变体 ID 必须唯一")
        return variants


class VariantResult(VariantSpec):
    sample: ExperienceSample
    endings: EndingCounts | None
    changed_files: list[str]
    candidate_revision: Revision
    distance_delta: float | None


class VariantComparisonReport(ExperienceModel):
    id: str
    source_revision: Revision
    goal: ExperienceGoal
    baseline: ExperienceSample
    baseline_endings: EndingCounts | None
    variants: list[VariantResult]
    recommended_variant_id: VariantId | None


class VariantState(ExperienceModel):
    source_revision: Revision
    report: VariantComparisonReport | None


class VariantApplyIn(ExperienceModel):
    expected_source_revision: Revision


class VariantApplyResult(ExperienceModel):
    applied_files: list[str]
    previous_revision: Revision
    new_revision: Revision


@dataclass
class _StagedVariant:
    spec: VariantSpec
    root: Path
    changed_files: list[str]
    candidate_revision: str


def _require_dsl(storage, pid):
    if storage.get_project(pid)["engine"] != "dsl":
        raise ValueError("玩法变体对比和采纳仅适用于 DSL 工程")


def _require_revision(storage, pid, expected):
    if storage.source_revision(pid) != expected:
        raise FileConflictError("工程源码已改变，请基于当前版本重新对比变体")


def _saved(storage, pid):
    path = filesystem_path(storage.project_dir(pid) / _FILENAME)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    return VariantComparisonReport.model_validate_json(data)


def latest(storage, pid) -> VariantState:
    _require_dsl(storage, pid)
    with storage._lock:
        return VariantState(source_revision=storage.source_revision(pid), report=_saved(storage, pid))


def _ordinary_target(root, name):
    path = root
    parts = PurePosixPath(name).parts
    for index, part in enumerate(parts):
        path /= part
        try:
            metadata = filesystem_path(path).lstat()
        except FileNotFoundError:
            break
        is_junction = (hasattr(metadata, "st_reparse_tag")
                       and metadata.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT)
        if stat.S_ISLNK(metadata.st_mode) or is_junction:
            raise PathError(f"变体路径不能包含符号链接或目录联接 {name}")
        ordinary = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
        if not ordinary(metadata.st_mode):
            raise PathError(f"变体路径不是普通文件位置 {name}")
    return safe_join(root, name)


def _project_files(root, files):
    canonical = {}
    for name, content in files.items():
        exact = _ordinary_target(root, name).relative_to(root).as_posix()
        if exact in canonical:
            raise PathError(f"变体有多条路径指向同一文件 {exact}")
        canonical[exact] = content
    return _portable_files(canonical)


def _snapshot(storage, pid, body, baseline):
    with storage._lock:
        _require_revision(storage, pid, body.expected_source_revision)
        live = storage.game_dir(pid).resolve()
        specs = [spec.model_copy(update={"files": _project_files(live, spec.files)}) for spec in body.variants]
        names = storage.revision_files(pid, authoring_only=True)
    # Check the copied bytes against the requested revision without holding the project store lock during asset copies.
    manifest = {}
    baseline.mkdir()
    try:
        for name in names:
            source = filesystem_path(_ordinary_target(live, name))
            target = filesystem_path(safe_join(baseline, name))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            with target.open("rb") as stream:
                manifest[name] = {"hash": hashlib.file_digest(stream, "sha256").hexdigest()}
    except (FileNotFoundError, PathError) as error:
        raise FileConflictError("创建隔离副本期间工程文件已改变，请重新对比变体") from error
    if manifest_revision(manifest) != body.expected_source_revision:
        raise FileConflictError("隔离副本与预期源码版本不同，请重新对比变体")
    return manifest, specs


def _stage_variant(baseline, manifest, spec, root):
    shutil.copytree(filesystem_path(baseline), filesystem_path(root), copy_function=shutil.copyfile)
    overlay = {}
    for name, text in spec.files.items():
        data = text.encode("utf-8")
        path = filesystem_path(safe_join(root, name))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        overlay[name] = {"hash": content_revision(data)}
    changed = sorted(name for name, entry in overlay.items() if manifest.get(name) != entry)
    return _StagedVariant(spec, root, changed, manifest_revision(manifest | overlay))


async def _measure(engine, root, goal):
    sample, result = await canvas_experience.sample_with_result(engine, root, goal, goal.first_seed)
    if sample.distance is None:
        return sample, None
    try:
        endings = _ENDINGS.validate_python(result.details["balance"]["endings"], strict=True)
        settled = sum(episode.outcome != "unfinished" for episode in sample.episodes)
        wins = sum(episode.outcome == "win" for episode in sample.episodes)
        if sum(endings.values()) == settled and endings.get("win", 0) == wins:
            return sample, endings
    except (KeyError, TypeError, ValidationError):
        pass
    return sample.model_copy(update={"status": "unverified", "distance": None,
                                     "detail": "无头试玩缺少与逐局事件一致的终局统计，请检查 DSL 编译器版本"}), None


async def _measure_batch(engine, roots, goal):
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(_measure(engine, root, goal)) for root in roots]
    return [task.result() for task in tasks]


def compare_variants(storage, engine, pid, body: VariantCompareIn) -> VariantComparisonReport:
    """Stage source on a request worker and run each isolated game concurrently."""
    _require_dsl(storage, pid)
    if body.goal.strategy not in canvas_experience.DSL_STRATEGIES:
        raise ValueError("DSL 工程的输入策略只能是 idle、random 或 seek")
    project = storage.project_dir(pid)
    with (closing(RunLease(project / "runtime" / "canvas-variants")),
          tempfile.TemporaryDirectory(prefix="rj-variants-") as folder):
        root = Path(folder)
        baseline_root = root / "baseline"
        manifest, specs = _snapshot(storage, pid, body, baseline_root)
        stages = [_stage_variant(baseline_root, manifest, spec, root / f"candidate-{index}")
                  for index, spec in enumerate(specs, 1)]
        _require_revision(storage, pid, body.expected_source_revision)
        roots = [baseline_root, *(stage.root for stage in stages)]
        baseline, *outcomes = asyncio.run(_measure_batch(engine, roots, body.goal))
        base_sample, base_endings = baseline
        results = []
        for stage, (sample, endings) in zip(stages, outcomes, strict=True):
            delta = sample.distance - base_sample.distance if sample.distance is not None and base_sample.distance is not None else None
            results.append(VariantResult(
                **stage.spec.model_dump(), sample=sample, endings=endings, changed_files=stage.changed_files,
                candidate_revision=stage.candidate_revision, distance_delta=delta,
            ))
        best = min((trial for trial in results if trial.distance_delta is not None and trial.distance_delta <= 0),
                   key=lambda trial: trial.distance_delta, default=None)
        with storage._lock:
            _require_revision(storage, pid, body.expected_source_revision)
            report = VariantComparisonReport(
                id=new_id("variants"), source_revision=body.expected_source_revision, goal=body.goal,
                baseline=base_sample, baseline_endings=base_endings, variants=results,
                recommended_variant_id=best.id if best is not None else None,
            )
            _write_json(project / _FILENAME, report.model_dump())
            return report


def apply_variant(storage, pid, report_id, variant_id, expected_source_revision) -> VariantApplyResult:
    _require_dsl(storage, pid)
    project = storage.project_dir(pid)
    with (closing(RunLease(project / "runtime" / "canvas-variants")),
          closing(RunLease(project / "runtime" / "project")), storage._lock):
        report = _saved(storage, pid)
        if report is None or report.id != report_id:
            raise KeyError("找不到该变体对比报告")
        variant = next((spec for spec in report.variants if spec.id == variant_id), None)
        if variant is None:
            raise KeyError("该报告中找不到所选变体")
        if report.source_revision != expected_source_revision:
            raise FileConflictError("采纳请求的源码版本与报告不同，请按当前版本重新对比")
        _require_revision(storage, pid, expected_source_revision)
        files = _project_files(storage.game_dir(pid).resolve(), variant.files)
        try:
            manifest = {name: {"hash": storage.game_file_digest(pid, name)[0]}
                        for name in storage.revision_files(pid, authoring_only=True)}
        except FileNotFoundError as error:
            raise FileConflictError("准备采纳期间工程文件已改变，请重新对比变体") from error
        if manifest_revision(manifest) != expected_source_revision:
            raise FileConflictError("准备采纳期间源码已改变，请重新对比变体")
        writes, overlay = [], {}
        for name, text in sorted(files.items()):
            data = text.encode("utf-8")
            previous = manifest.get(name, {}).get("hash")
            current = content_revision(data)
            overlay[name] = {"hash": current}
            if previous != current:
                writes.append((name, data, previous))
        if manifest_revision(manifest | overlay) != variant.candidate_revision:
            raise FileConflictError("选定变体的文件快照与候选版本不同，请重新对比")
        _require_revision(storage, pid, expected_source_revision)
        storage.apply_game_changes(pid, writes, [])
        return VariantApplyResult(applied_files=[name for name, _, _ in writes], previous_revision=expected_source_revision,
                                  new_revision=storage.source_revision(pid))
