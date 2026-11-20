"""DSL 工程工具：dsl_check 跑编译诊断（比 engine_validate 更贴近编译器），
dsl_outline 只返回结构大纲——修诊断时先看结构再读具体片段，不用每次读全文。"""
import difflib
import json
import re
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import MAX_OUTPUT, ToolContext, ToolFailure, ToolOutput, registry
from ..engines.base import BuildResult, format_diagnostic
from ..engines.dsl import DslEngine
from ..preview import ordinary_file
from ..runtime.permissions import evaluate
from ..runtime.source_context import source_span
from ..storage import FileConflictError, PathError, content_revision


class DslCheckArgs(BaseModel):
    pass


# 出错位置附带源码（agent.dsl_check_source_context，默认关闭）：每处错误上下各带几行；
# 总量受字符上限和工具输出剩余空间约束，放不下完整片段时整段不附带。
SOURCE_CONTEXT_LINES = 3
SOURCE_CONTEXT_CHARS = 3000
SOURCE_CONTEXT_MIN_CHARS = 400


def source_context_enabled(ctx: ToolContext) -> bool:
    settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
    return settings.get("dsl_check_source_context") is True or settings.get("dsl_check_full_source") is True


def headless_bots_enabled(ctx: ToolContext) -> bool:
    """普通 DSL 工程的 engine_run / play_game 可选无头试玩。"""
    settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
    return settings.get("dsl_headless_bots") is True


async def with_headless_bots(ctx: ToolContext, result: BuildResult) -> BuildResult:
    """把无头试玩并入 engine_run 的结果：RJD5xxx 错误使本次运行失败，警告只附带；
    试玩工具自身出故障（超时、输出无效）只记一笔，不拦住运行——它是额外检查，不是运行的前提。"""
    bots = await _engine(ctx).bots(ctx.services.storage.game_dir(ctx.project_id))
    found = [d for d in bots.diagnostics if d.get("code", "").startswith("RJD5")]
    if "processes" in bots.usage:
        result.usage["processes"] = result.usage.get("processes", 0) + bots.usage["processes"]
    if not bots.ok and not any(d["severity"] == "error" for d in found):
        result.log += f"\n\n无头试玩未完成，未作判断：{bots.log[-600:]}"
        return result
    from ..engines.base import merge_diagnostics
    result.log += "\n\n" + bots.log
    result.diagnostics = merge_diagnostics(result.diagnostics, found)
    result.details = {**result.details, **bots.details}
    if any(d["severity"] == "error" for d in found):
        result.ok, result.error_code = False, "DSL_BOTS_FAILED"
    return result


async def playtest_bots_check(ctx: ToolContext, revision: str) -> dict:
    """复用本任务同版本的检查；直接调用 play_game 时也在打开浏览器前跑一次。"""
    check = ctx.state.get("engine_checks", {}).get("run", {})
    if check.get("revision") != revision or "bots" not in check.get("details", {}):
        check = ctx.state.get("playtest_bots", {})
    if check.get("revision") != revision:
        ctx.progress("正在无头试玩")
        checked = await with_headless_bots(ctx, BuildResult(True, "play_game"))
        check = {**checked.public(), "revision": revision}
    if ctx.services.storage.game_revision(ctx.project_id) != revision:
        raise ToolFailure("无头试玩期间工程已改变，请基于当前版本重新试玩。", error_code="FILE_CONFLICT")
    if "bots" in check.get("details", {}) and not check["details"]["bots"].get("truncated"):
        ctx.state["playtest_bots"] = check
    diags = [d for d in check["diagnostics"] if d["code"].startswith("RJD5")]
    if any(d["severity"] == "error" for d in diags):
        raise ToolFailure("\n".join(format_diagnostic(d) for d in diags), error_code="DSL_BOTS_FAILED")
    return {**check.get("details", {}).get("bots", {"reason": check["log"].strip()}), "diagnostics": diags}


def _error_lines(diagnostics: list[dict]) -> dict[str, list[int]]:
    """按诊断出现顺序收集 .rj / .rj.ts 源文件里的错误行号；生成物与无位置的诊断不附带源码。"""
    lines: dict[str, list[int]] = {}
    for diag in diagnostics:
        path, line = diag.get("file"), diag.get("line")
        if (diag.get("severity") != "error" or not isinstance(path, str) or type(line) is not int or line < 1
                or not path.endswith((".rj", ".rj.ts"))):
            continue
        parts = PurePosixPath(path.replace("\\", "/")).parts
        if not parts or parts[0].lower() == "export":
            continue
        lines.setdefault(path, []).append(line)
    return lines


def error_source_context(ctx: ToolContext, diagnostics: list[dict], source_revision: str, room: int,
                         *, source_spans=None, text_offset=0) -> str:
    """检查失败时附上出错行附近的源码，并把这些文件登记为已读取，模型可直接 edit_file。

    借鉴 codegraph explore「一次调用带回所需源码」的设计（只参考设计，未复制代码）：
    只在整份源码仍是本次检查的那一版时附带并登记，否则诊断行号可能对不上；
    片段放不下就整段不给，不给半截。"""
    storage, pid = ctx.services.storage, ctx.project_id
    wanted = _error_lines(diagnostics)
    settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
    prefer_full = settings.get("dsl_check_full_source") is True
    budget = min(SOURCE_CONTEXT_CHARS, room)
    header = ("\n\n出错位置附近的源码（与本次检查是同一版本，以下文件已登记为已读取）。"
              "片段足以确定修复时，直接调用 edit_file，old 使用去掉展示行号的原文。需要片段以外的代码时再用 read_file。")
    if (not wanted or budget <= len(header) or (not prefer_full and budget < SOURCE_CONTEXT_MIN_CHARS)
            or storage.source_revision(pid) != source_revision):
        return ""
    blocks, versions, sources, omitted, used = [], {}, [], 0, len(header)
    full_files = {}
    for path, numbers in wanted.items():
        if evaluate(ctx, "read_file", {"path": path}).action != "allow":
            continue
        try:
            data, revision = storage.read_game_bytes_snapshot(pid, path)
            lines = data.decode("utf-8").splitlines()
        except (OSError, PathError, UnicodeDecodeError):
            omitted += 1
            continue
        windows = []
        for number in sorted(set(numbers)):
            if number > len(lines):
                continue
            start, end = max(1, number - SOURCE_CONTEXT_LINES), min(len(lines), number + SOURCE_CONTEXT_LINES)
            if windows and start <= windows[-1][1] + 1:
                windows[-1][1] = max(windows[-1][1], end)
            else:
                windows.append([start, end])
        if not windows:
            omitted += 1
            continue
        body = "\n     ⋮\n".join("\n".join(f"{n:>5}| {lines[n - 1]}" for n in range(start, end + 1)) for start, end in windows)
        block = f"\n--- {path}（第 {'、'.join(f'{a}–{b}' for a, b in windows)} 行）\n{body}"
        # 先给每个文件的错误行留空间，再用余量把能完整容纳的文件展开。
        # UTF-8 每字符最多四字节。过大的文件不用再格式化一份全文。
        full_block = None
        if prefer_full and len(data) <= 4 * budget:
            full_text = "\n".join(f"{n:>5}| {line}" for n, line in enumerate(lines, 1))
            full_block = f"\n--- {path}（完整源码，共 {len(lines)} 行）\n{full_text}"
            if len(full_block) <= len(block):  # 多个不相邻的窗口，其范围标签有时比全文更长。
                block = full_block
        if used + len(block) > budget:
            omitted += 1
            continue
        if full_block is not None and full_block != block and used + len(full_block) <= budget:
            full_files[len(blocks)] = full_block
        blocks.append(block)
        file_key = storage.game_file_key(pid, path)
        sources.append((file_key, revision))
        versions[file_key] = revision
        used += len(block)
    if not blocks or storage.source_revision(pid) != source_revision:
        return ""  # 读取片段期间源码被改：片段与诊断不再对应，不附带也不登记
    for index, full_block in full_files.items():
        extra = len(full_block) - len(blocks[index])
        if used + extra <= budget:
            blocks[index] = full_block
            used += extra
    ctx.writable_state().setdefault("file_revisions", {}).update(versions)
    if source_spans is not None:
        offset = text_offset + len(header)
        for block, (file_key, revision) in zip(blocks, sources):
            # The first line is empty, the second is the generated file heading.
            body_start = block.index("\n", 1) + 1
            source_spans.append(source_span(storage.game_dir(pid), file_key, revision, offset + body_start, offset + len(block)))
            offset += len(block)
    note = f"\n另有 {omitted} 个文件的出错位置未附带源码，需要时 read_file。" if omitted else ""
    return header + "".join(blocks) + (note if used + len(note) <= budget else "")


class DslExplainArgs(BaseModel):
    code: str = Field(pattern=r"^RJD[0-9]{4}$", description="需要解释的 RJD 诊断编码")


def _engine(ctx: ToolContext) -> DslEngine:
    if ctx.project["engine"] != "dsl":
        raise ToolFailure("此工具仅用于 DSL 工程")
    return ctx.services.engine_for(ctx.project)


def dsl_tool_result(result: BuildResult, revision: str | None = None, *, context: ToolContext | None = None,
                    source_revision: str | None = None) -> ToolOutput:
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
        source_spans = []
        if context is not None and source_revision is not None and codes["error"]:
            text += error_source_context(context, result.diagnostics, source_revision, MAX_OUTPUT - len(text),
                                         source_spans=source_spans if context.deduplicate_source else None,
                                         text_offset=len(text))
        raise ToolFailure(text, error_code=result.error_code or "ENGINE_ACTION_FAILED", artifacts=result.artifacts,
                          usage=result.usage, receipt=receipt, source_spans=source_spans)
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
    before = storage.source_revision(ctx.project_id) if source_context_enabled(ctx) else None
    return dsl_tool_result(await engine.check(storage.game_dir(ctx.project_id)), context=ctx, source_revision=before)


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
    target: str = Field(pattern=r"^[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*(\.[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*)?$", max_length=200,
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
    from ..engines.base import run_process
    engine = _engine(ctx)
    storage, pid = ctx.services.storage, ctx.project_id
    root = storage.game_dir(pid)
    cmd = engine.compiler_cmd()
    if not cmd:
        raise ToolFailure("未找到 Node 或 DSL 编译器", error_code="DSL_COMPILER_MISSING")

    # 版本和源码在同一把锁里取：没传 source_revision 时，以工具自己读到的这一版为准，写入前再核对一次。
    with storage._lock:
        snapshot = storage.source_revision(pid)
        if args.source_revision not in (None, snapshot):
            raise FileConflictError("源码版本冲突，请重新 dsl_outline 后再编辑")
        sources = {}
        for path in sorted(root.iterdir()):
            if path.name.endswith((".rj", ".rj.ts")):
                ordinary_file(root, path.name)
                sources[path.name] = storage.read_game_bytes_snapshot(pid, path.name)[0]
        natives = [PurePosixPath(name).stem for name in storage.revision_files(pid, authoring_only=True)
                   if PurePosixPath(name).parent == PurePosixPath("native/web") and name.endswith((".js", ".mjs"))]
    request = dict(inputs=[dict(path=name, source=data.decode("utf-8")) for name, data in sources.items()],
                   natives=natives, edits=[edit.model_dump() for edit in args.edits])
    code, log = await run_process([*cmd, "plan-edit"], cwd=root, timeout=60, input=json.dumps(request).encode())
    try:
        plan = json.loads(log)
        if code or plan.get("ok") is not True:
            raise ToolFailure(str(plan.get("error") or "\n".join(format_diagnostic(diag) for diag in plan.get("diagnostics", [])[:15])
                                  or "候选源码未通过编译"), error_code="DSL_EDIT_REJECTED")
        files = plan["files"]
        names = [item["path"] for item in files]
        if not 1 <= len(files) <= len(args.edits) or len(set(names)) != len(names):
            raise ValueError
        changed, diffs = [], []
        for item in files:
            name, edits = item["path"], item["edits"]
            before = after = sources[name]
            if not name.endswith(".rj") or not 1 <= len(edits) <= 2 * len(args.edits):
                raise ValueError
            limit = len(before)
            for edit in edits:
                start, old, new = edit["offset"], edit["before"].encode("ascii"), edit["after"].encode("ascii")
                end = start + len(old)
                if type(start) is not int or not 0 <= start < end <= limit or before[start:end] != old:
                    raise ValueError
                after = after[:start] + new + after[end:]
                limit = start
            changed.append((name, before, after))
            diffs.extend(difflib.unified_diff(before.decode().splitlines(), after.decode().splitlines(),
                                              fromfile=name, tofile=name, n=1, lineterm=""))
    except (ValueError, TypeError, AttributeError, KeyError) as error:
        raise ToolFailure("编译器未返回有效编辑计划，未写入源码", error_code="DSL_CHECK_FAILED") from error
    with storage._lock:
        if storage.source_revision(pid) != snapshot:
            raise FileConflictError("编辑期间源码已改变，未写入；请重新 dsl_outline 核对当前值后再试")
        if args.apply:
            storage.apply_game_changes(pid, [(name, after, content_revision(before)) for name, before, after in changed], [])
            for name, _, after in changed:
                ctx.state.setdefault("file_revisions", {})[storage.game_file_key(pid, name)] = content_revision(after)
        revision = storage.source_revision(pid)
    if args.apply:
        ctx.services.refresh_preview(pid)
        for name, _, after in changed:
            ctx.emit("file.changed", {"path": name, "size": len(after)})
    return dict(targets=[edit.target for edit in args.edits], paths=[name for name, _, _ in changed], applied=args.apply,
                source_revision=revision, diff="\n".join(diffs))
