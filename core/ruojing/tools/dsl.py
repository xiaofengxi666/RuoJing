"""DSL 工程工具：dsl_check 跑编译诊断（比 engine_validate 更贴近编译器），
dsl_outline 只返回结构大纲——修诊断时先看结构再读具体片段，不用每次读全文。"""
import json
import re

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..engines.base import BuildResult, format_diagnostic
from ..engines.dsl import DslEngine
from .. import dsl_properties
from ..storage import FileConflictError, content_revision


class DslCheckArgs(BaseModel):
    pass


class DslExplainArgs(BaseModel):
    code: str = Field(pattern=r"^RJD[0-9]{4}$", description="需要解释的 RJD 诊断编码")


def _engine(ctx: ToolContext) -> DslEngine:
    if ctx.project["engine"] != "dsl":
        raise ToolFailure("此工具仅用于 DSL 工程")
    return ctx.services.engine_for(ctx.project)


def dsl_tool_result(result: BuildResult, revision: str | None = None) -> ToolOutput:
    codes = {level: sorted({diag["code"] for diag in result.diagnostics if diag.get("severity") == level
                            and re.fullmatch(r"RJD[0-9]{4}", diag.get("code", ""))}) for level in ("error", "warning")}
    if result.ok:
        outcome = "ok"
        next_step = {"check": "处理适用的警告后运行 engine_validate。", "validate": "运行 engine_run 验证实际启动。",
                     "run": "用 play_game 验证实际玩法。", "export": "查看产物和 details.verification 确认验证范围。"}[result.action]
    elif result.error_code in {"NOT_CONFIGURED", "DSL_COMPILER_MISSING", "DSL_COMPILER_UNAVAILABLE", "BROWSER_MISSING"}:
        outcome, next_step = "environment-error", "按摘要配置缺失的工具，确认可用后重试，无需改源码。"
    elif "RJD4002" in codes["error"]:
        outcome, next_step = "output-conflict", "保留手改文件；恢复原生成物或使用 rjc build --out 导出到新目录。不要删除清单。"
    elif result.error_code == "UNSUPPORTED_OPERATION":
        outcome, next_step = "refused", "选择当前支持的目标或操作。"
    elif (codes["error"] and not {"RJD0001", "RJD1501"}.intersection(codes["error"])) or result.error_code == "DSL_SOURCE_MISSING":
        outcome, next_step = "source-error", "按诊断修正工程源码或依赖，再运行 dsl_check。"
    else:
        outcome, next_step = "engine-error", "检查编译器或引擎的错误详情；保留复现工程，不要修改生成物。"
    receipt = dict(outcome=outcome, next=next_step, error_codes=codes["error"], warning_codes=codes["warning"])
    payload = dict(ok=result.ok, action=result.action, error_code=result.error_code, summary=result.log,
                   diagnostics=result.diagnostics[:40], diagnostic_count=len(result.diagnostics))
    if revision is not None:
        if result.ok:
            payload.update(result.public())
        payload.update(revision=revision, summary=result.for_model(), details=result.details)
    text = json.dumps({**receipt, **payload}, ensure_ascii=False)
    if not result.ok:
        raise ToolFailure(text, error_code=result.error_code or "ENGINE_ACTION_FAILED", artifacts=result.artifacts,
                          usage=result.usage, receipt=receipt)
    return ToolOutput(text, result.artifacts, result.usage, receipt=receipt)


@registry.register("dsl_explain", "按 RJD 编码查询诊断成因、修复方法和允许的严重级别，不读取或编译工程。",
                   DslExplainArgs, timeout=30, parallel_safe=True)
async def dsl_explain(ctx: ToolContext, args: DslExplainArgs):
    engine = _engine(ctx)
    cmd = engine.compiler_cmd()
    if cmd is None:
        raise ToolFailure("未找到 Node 或 DSL 编译器", error_code="DSL_COMPILER_MISSING")
    from ..engines.base import run_process
    code, log = await run_process([*cmd, "explain", args.code],
                                  cwd=ctx.services.storage.game_dir(ctx.project_id), timeout=20)
    try:
        result = json.loads(log)
    except json.JSONDecodeError:
        raise ToolFailure("rjc 诊断解释返回无效数据", error_code="DSL_CHECK_FAILED")
    if not isinstance(result, dict):
        raise ToolFailure("rjc 诊断解释返回无效数据", error_code="DSL_CHECK_FAILED")
    if code != 0 or not result.get("ok") or not isinstance(result.get("diagnostic"), dict):
        raise ToolFailure(f"无法查询 {args.code}：{result.get('error', '未知诊断编码')}", error_code="DSL_CHECK_FAILED")
    diagnostic = result["diagnostic"]
    if (diagnostic.get("code") != args.code
            or not all(isinstance(diagnostic.get(key), str) and diagnostic[key] for key in ("title", "cause", "fix"))
            or not isinstance(diagnostic.get("severities"), list) or not diagnostic["severities"]
            or any(value not in ("error", "warning") for value in diagnostic["severities"])):
        raise ToolFailure("rjc 诊断解释与请求不匹配或字段不完整", error_code="DSL_CHECK_FAILED")
    return diagnostic


@registry.register("dsl_check", "编译诊断：解析 + 类型检查 + IR，输出 RJD 诊断（含行列与修复提示）；不生成产物。",
                   DslCheckArgs, timeout=120, parallel_safe=True)
async def dsl_check(ctx: ToolContext, _: DslCheckArgs):
    engine = _engine(ctx)
    storage = ctx.services.storage
    pid = ctx.project_id
    revision = storage.game_revision(pid)
    checks = ctx.state.setdefault("engine_checks", {})
    checks.pop("check", None)
    result = await engine.check(storage.game_dir(pid))
    if result.ok and result.action == "check" and storage.game_revision(pid) == revision:
        checks["check"] = {**result.public(), "revision": revision}
    return dsl_tool_result(result)


@registry.register("dsl_outline", "DSL 结构大纲：声明、处理器，以及 .rj 数值属性和状态初值的当前值（如 prop speed = 6、state lives: int = 3）；"
                   "标 [文本编辑] 的不是数值字面量。首行 source_revision 是源码版本。",
                   DslCheckArgs, timeout=60, parallel_safe=True)
async def dsl_outline(ctx: ToolContext, _: DslCheckArgs):
    engine = _engine(ctx)
    storage = ctx.services.storage
    game_dir = storage.game_dir(ctx.project_id)
    revision = storage.source_revision(ctx.project_id)
    cmd = engine.compiler_cmd()
    if cmd is None:
        raise ToolFailure("未找到 Node 或 DSL 编译器", error_code="DSL_COMPILER_MISSING")
    from ..engines.base import run_process
    code, log = await run_process([*cmd, "outline", str(game_dir)], cwd=game_dir, timeout=30)
    try:
        result = json.loads(log)
    except json.JSONDecodeError:
        raise ToolFailure(f"rjc outline 失败（退出码 {code}）：\n{log[-1500:]}", error_code="DSL_CHECK_FAILED")
    if result.get("error"):
        raise ToolFailure(f"rjc outline 失败：{result['error']}", error_code="DSL_CHECK_FAILED")
    if code != 0 or not result.get("ok"):
        raise ToolFailure("编译诊断：\n" + "\n".join(format_diagnostic(d) for d in result.get("diagnostics", [])[:60]),
                          error_code="DSL_CHECK_FAILED")
    text = result.get("text", "")
    if storage.source_revision(ctx.project_id) != revision:
        raise FileConflictError("读取结构期间源码已改变，请重新 dsl_outline")
    return f"source_revision: {revision}\n" + (text or "（空工程：还没有声明）")


class DslPropertyEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    target: str = Field(pattern=dsl_properties.TARGET, max_length=200,
                        description="实体名.属性名（如 Player.speed），或全局状态名（如 lives）；不要填文件名、prop 或 state")
    expected: float = Field(description="当前值（dsl_outline 里 = 后的数）")
    value: float = Field(description="新值")


class DslEditPropertyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    edits: list[DslPropertyEdit] = Field(min_length=1, max_length=20, description="要改的数值，可一次多项（属性和状态可混合）；任一项不成立则全部不写")
    source_revision: str | None = Field(None, pattern=r"^[a-f0-9]{64}$",
                                        description="可选：dsl_outline 首行的 64 位摘要，填了就要求整份源码与当时一致；不填只核对各项旧值")
    apply: bool = Field(False, description="true 直接写入；默认只返回差异")


@registry.register("dsl_edit_property", "按 实体.属性 或状态名修改 .rj 里的数值字面量，一次调用可改多项：核对旧值与唯一性并编译整个候选工程，"
                   "全部通过才写入（apply=true），否则一项都不写。表达式和 .rj.ts 请用文本编辑。",
                   DslEditPropertyArgs, timeout=120)
async def dsl_edit_property(ctx: ToolContext, args: DslEditPropertyArgs):
    storage, pid = ctx.services.storage, ctx.project_id
    try:
        plan = await dsl_properties.plan_edits(_engine(ctx), storage, pid, [edit.model_dump() for edit in args.edits],
                                               args.source_revision)
        revision = plan.commit(storage, pid, apply=args.apply)
    except dsl_properties.PropertyError as error:
        raise ToolFailure(str(error), error_code=error.code) from error
    if args.apply:
        ctx.services.refresh_preview(pid)
        for name, _, after in plan.files:
            ctx.state.setdefault("file_revisions", {})[storage.game_file_key(pid, name)] = content_revision(after)
            ctx.emit("file.changed", {"path": name, "size": len(after)})
    return dict(targets=[edit.target for edit in args.edits], paths=[name for name, _, _ in plan.files],
                applied=args.apply, source_revision=revision, diff=plan.diff())
