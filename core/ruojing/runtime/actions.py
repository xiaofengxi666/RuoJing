"""Creation action contracts, independent of tools, model providers and UI code."""
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field


CAPABILITIES = frozenset({"blender.model", "blender.live", "engine.validate", "engine.run", "engine.export"})
PRECONDITIONS = frozenset({"input.asset.exists", "project.imports.current", "passed_implies_project.imports.current",
                           "project.delivery.current", "passed_implies_project.delivery.current"})


class AssetResult(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    asset_id: str = Field(min_length=1)


class ImportResult(AssetResult):
    path: str
    source_sha256: str


class EngineResult(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    ok: bool
    action: str
    revision: str


class PlayResult(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    id: str
    ok: bool
    revision: str


@dataclass(frozen=True)
class ActionSpec:
    name: str
    capability: str | None = None
    requires: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    invalidates: tuple[str, ...] = ()
    result: type[BaseModel] | None = None

    def __post_init__(self):
        if self.capability is not None and self.capability not in CAPABILITIES:
            raise ValueError(f"未实现的动作能力：{self.capability}")
        if unknown := set(self.requires) - PRECONDITIONS:
            raise ValueError(f"未实现的动作前置条件：{sorted(unknown)}")

    def public(self) -> dict:
        return dict(name=self.name, capability=self.capability, requires=list(self.requires),
                    provides=list(self.provides), invalidates=list(self.invalidates),
                    returns=self.result.model_json_schema() if self.result else None)


# Effects describe their scope; they do not manufacture successful evidence.
# Existing version-bound checks remain the source of truth for validation/QA.
BUILD_MODEL = ActionSpec("build_parametric_model", "blender.model", provides=("result.asset.exported",), result=AssetResult)
EXPORT_MODEL = ActionSpec("blender_rt_export", "blender.live", provides=("result.asset.exported",), result=AssetResult)
IMPORT_ASSET = ActionSpec("import_asset", requires=("input.asset.exists",),
                         provides=("result.asset.imported",), invalidates=("project.evidence",), result=ImportResult)
VALIDATE = ActionSpec("engine_validate", "engine.validate", requires=("project.imports.current",),
                      provides=("project.validated",), result=EngineResult)
RUN = ActionSpec("engine_run", "engine.run", requires=("project.imports.current",),
                 provides=("project.smoke_tested",), result=EngineResult)
CHECK_MODELS = ActionSpec("check_model_delivery", provides=("project.model_measurements",))
EXPORT_GAME = ActionSpec("engine_export", "engine.export", requires=("project.imports.current", "project.delivery.current"),
                         provides=("project.exported",), result=EngineResult)
REPORT_QA = ActionSpec("report_qa", requires=("passed_implies_project.imports.current", "passed_implies_project.delivery.current"))
PLAY_GAME = ActionSpec("play_game", requires=("project.imports.current",),
                      provides=("project.playtest_recorded",), result=PlayResult)
REPORT_EXPERIENCE = ActionSpec("report_experience", requires=("passed_implies_project.imports.current", "passed_implies_project.delivery.current"))
BLENDER_START = ActionSpec("blender_rt_start", "blender.live")
BLENDER_OBSERVE = ActionSpec("blender_rt_see", "blender.live", provides=("source.observed",))
BLENDER_EDIT = ActionSpec("blender_rt_do", "blender.live", invalidates=("source.exports", "project.evidence"))
BLENDER_PLAN = ActionSpec("blender_rt_plan", "blender.live", invalidates=("source.exports_unless_catalog",))


def capability_status(ctx, spec: ActionSpec) -> dict:
    """Local admission facts only: never probe a service or start a process."""
    from ..engines.base import Engine

    capability = spec.capability
    if capability is None:
        return dict(available=True, reason="", error_code=None)
    if capability == "blender.model":
        available = bool(ctx.services.blender.executable())
        reason, code = "未找到 Blender，请配置本机 Blender 路径。", "NOT_CONFIGURED"
    elif capability == "blender.live":
        available = bool(ctx.services.library.blender_rt()["enabled"])
        reason, code = "Blender 实时通道未在扩展中启用。", "NOT_CONFIGURED"
    else:
        engine = ctx.services.engine_for(ctx.project)
        operation = capability.removeprefix("engine.")
        # Web runtime lives in Services; other adapters own their implementation.
        available = ((operation == "run" and engine.id == "web") or
                     getattr(type(engine), operation) is not getattr(Engine, operation))
        public = engine.public()
        available = public.get("operations", {}).get(operation, available)
        reason, code = f"{engine.name} 尚未实现 {operation} 操作。", "UNSUPPORTED_OPERATION"
        # WeChat source checks and existing game reviews work without the DevTools CLI.
        if available and engine.id != "wechat" and not public.get("targets") and not public["available"]:
            available, reason, code = False, public.get("detail", "引擎尚未配置"), "NOT_CONFIGURED"
        if available and engine.id == "web" and operation == "run" and not engine.browser():
            available, reason, code = False, "未找到 Edge/Chrome，请配置浏览器路径。", "NOT_CONFIGURED"
    return dict(available=bool(available), reason="" if available else reason, error_code=None if available else code)


async def refresh_preconditions(ctx, spec: ActionSpec, arguments: dict) -> None:
    depends_on_imports = ("project.imports.current" in spec.requires or
                         ("passed_implies_project.imports.current" in spec.requires and arguments.get("passed")))
    if "input.asset.exists" in spec.requires:
        asset = ctx.services.storage.get_asset(ctx.project_id, arguments["asset_id"])
        if origin := asset.get("meta", {}).get("creation_source"):
            await ctx.services.scene_observer.refresh_bindings(ctx.project_id, [origin])
    if depends_on_imports:
        await ctx.services.scene_observer.refresh_imports(ctx.project_id)


def check_preconditions(ctx, spec: ActionSpec, arguments: dict) -> None:
    from ..asset_lineage import require_current_imports
    from ..operations import OperationError

    for condition in spec.requires:
        if condition == "input.asset.exists":
            asset = ctx.services.storage.get_asset(ctx.project_id, arguments["asset_id"])
            if not ctx.services.storage.asset_path(ctx.project_id, asset).is_file():
                raise OperationError("源资产文件不存在，请重新制作或选择已有资产。", error_code="ARTIFACT_MISSING")
        elif condition == "project.imports.current" or (
                condition == "passed_implies_project.imports.current" and arguments.get("passed")):
            require_current_imports(ctx.services.storage, ctx.project_id)
        elif condition == "project.delivery.current" or (
                condition == "passed_implies_project.delivery.current" and arguments.get("passed")):
            from ..asset_delivery import require_passed
            require_passed(ctx.services.storage, ctx.project_id)
