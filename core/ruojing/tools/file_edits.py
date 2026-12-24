"""Apply revision-checked writes, edits and multi-file patches."""
import difflib
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import TEXT_SUFFIXES, FileConflictError, content_revision, safe_join
from .syntax import syntax_hint
from .common import _file_versions


class WriteFileArgs(BaseModel):
    path: str = Field(description="相对游戏工程根目录的路径")
    content: str = Field(description="完整文件内容")


def _split_bom(raw: str) -> tuple[str, str]:
    return ("\ufeff", raw[1:]) if raw.startswith("\ufeff") else ("", raw)


# \u4ee5\u4e0b _dominant_ending\u3001_align_lines\u3001_with_region_endings \u79fb\u690d\u81ea opencode
# packages/core/src/tool/plugin/edit.ts \u7684 lineEnding / alignLines / withRegionEndings
# \uff08Copyright (c) 2025 opencode\uff0cMIT \u8bb8\u53ef\uff0c\u8bb8\u53ef\u6587\u672c\u89c1\u6839\u76ee\u5f55 NOTICE\uff09\u3002
def _dominant_ending(text: str, fallback: str = "\n") -> str:
    crlf_count = text.count("\r\n")
    lf_count = text.count("\n") - crlf_count
    if crlf_count == lf_count:
        return fallback
    return "\r\n" if crlf_count > lf_count else "\n"


def _align_lines(before: list[str], after: list[str]) -> list[int | None]:
    """通过 LCS 对齐替换前后的行，使未改动的上下文行原样保留其 CRLF/LF 行尾。"""
    m, n = len(before), len(after)
    width = n + 1
    table = [0] * ((m + 1) * width)
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            if before[i] == after[j]:
                table[i * width + j] = table[(i + 1) * width + j + 1] + 1
            else:
                a = table[(i + 1) * width + j]
                b = table[i * width + j + 1]
                table[i * width + j] = a if a >= b else b
    result: list[int | None] = [None] * n
    gap_before: list[int] = []
    gap_after: list[int] = []

    def flush():
        for k, j_idx in enumerate(gap_after):
            if k < len(gap_before):
                result[j_idx] = gap_before[k]
        gap_before.clear()
        gap_after.clear()

    i = j = 0
    while i < m and j < n:
        if before[i] == after[j]:
            flush()
            result[j] = i
            i += 1
            j += 1
        elif table[(i + 1) * width + j] >= table[i * width + j + 1]:
            gap_before.append(i)
            i += 1
        else:
            gap_after.append(j)
            j += 1
    while i < m:
        gap_before.append(i)
        i += 1
    while j < n:
        gap_after.append(j)
        j += 1
    flush()
    return result


def _with_region_endings(region: str, replacement_lf: str, fallback: str) -> str:
    before = re.split(r"\r?\n", region)
    endings = re.findall(r"\r?\n", region)
    after = replacement_lf.split("\n")
    norm = lambda s: s.translate(_PUNCTUATION).rstrip()
    aligned = _align_lines([norm(x) for x in before], [norm(x) for x in after])
    parts = []
    for idx, line in enumerate(after):
        if idx == len(after) - 1:
            parts.append(line)
        else:
            src_idx = aligned[idx]
            ending = endings[src_idx] if src_idx is not None and src_idx < len(endings) else fallback
            parts.append(line + ending)
    return "".join(parts)


@registry.register("write_file", "创建或覆盖工程中的文本文件（写入完整内容）；覆盖已有文件前须先 read_file，版本冲突时重新读取并合并。", WriteFileArgs)
async def write_file(ctx: ToolContext, args: WriteFileArgs):
    from ..runtime.request_guards import is_write_elision_placeholder
    if is_write_elision_placeholder(args.content):
        raise ToolFailure(
            "拒绝写入：content 为运行时折叠占位符，而非真实文件内容。请先 read_file 核对后再写入完整内容。",
            error_code="PLACEHOLDER_CONTENT",
        )
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    path = storage.write_game_file(ctx.project_id, args.path, args.content, expected_revision=versions.get(key))
    raw_bytes = args.content.encode("utf-8")
    versions[key] = content_revision(raw_bytes)
    ctx.services.refresh_preview(ctx.project_id)
    ctx.emit("file.changed", {"path": args.path, "size": len(args.content)})
    diag = await syntax_hint(ctx.services, args.path, raw_bytes)
    return ToolOutput(f"已写入 {args.path}（{len(args.content)} 字符）{diag}", [path.name])


EDIT_LIMIT = 10_000_000


class EditOp(BaseModel):
    old: str = Field(min_length=1, description="要替换的原文（应与文件内容一致）")
    new: str = Field(description="替换后的内容")
    replace_all: bool = False


class EditFileArgs(BaseModel):
    path: str
    edits: list[EditOp] = Field(min_length=1, max_length=30,
                               description="同一文件的局部修改，按顺序应用；每项必须同时提供 old 和 new")

    @model_validator(mode="before")
    @classmethod
    def _legacy_form(cls, value):
        # Advertise one unambiguous schema to the model. Previously saved calls
        # and API clients may still use the original top-level old/new form.
        if not isinstance(value, dict):
            return value
        if value.get("edits"):
            if value.get("old") or "new" in value or value.get("replace_all"):
                raise ValueError("使用 edits 时不要再填写 old/new/replace_all")
            return value
        if not value.get("old") or "new" not in value:
            raise ValueError("请提供 old 与 new，或提供 edits 列表")
        return {"path": value.get("path"), "edits": [
            {"old": value["old"], "new": value["new"], "replace_all": value.get("replace_all", False)}]}

    def operations(self) -> list[EditOp]:
        return self.edits


# 参考 Codex codex-rs/apply-patch/src/seek_sequence.rs 的逐级放宽匹配（未复制代码）：
# 精确匹配失败时，依次忽略行尾空白、首尾空白、常见 Unicode 标点差异，按整行定位。
_PUNCTUATION = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
                              **dict.fromkeys("\u2018\u2019\u201a\u201b", "'"),
                              **dict.fromkeys("\u201c\u201d\u201e\u201f", '"'),
                              **dict.fromkeys("\u00a0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009"
                                              "\u200a\u202f\u205f\u3000", " ")})
_LENIENCY = (("忽略行尾空白", str.rstrip), ("忽略缩进与行尾空白", str.strip),
             ("忽略空白与标点差异", lambda line: line.translate(_PUNCTUATION).strip()))


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


def _translate_indent(new: str, old: str, source: str) -> str:
    """把模型相对参照 old 行写的缩进换算到源码。old 到 new 没变时沿用源码缩进；有意加深或减少的部分，
    在三者各只用一种字符且宽度成整数比时按源码与 old 的比例换算（如 4 个空格对 1 个制表符），否则照搬。"""
    if new == old:
        return source
    deeper = new.startswith(old)
    if not deeper and not old.startswith(new):
        return new  # 空格与制表符互换等无法判断的写法，保留模型原样
    extra = new[len(old):] if deeper else old[len(new):]
    if len(set(old)) == len(set(source)) == 1 and set(extra) == set(old):
        scaled, rest = divmod(len(extra) * len(source), len(old))
        if not rest:
            extra = source[0] * scaled
    if deeper:
        return source + extra
    return source[:-len(extra)] if source.endswith(extra) else new


def _reindent_fuzzy_lines(old: list[str], new: list[str], source: list[str]) -> list[str]:
    nonblank = [index for index, line in enumerate(old) if line.strip()]

    def inserted_indent(prefix: str, boundary: int) -> str:
        pivot = _count_before(nonblank, boundary)
        candidates = []
        for index in nonblank[max(0, pivot - 1):pivot + 1]:
            model = _indent(old[index])
            if prefix.startswith(model) or model.startswith(prefix):
                distance = abs(len(prefix) - len(model))
                candidates.append((distance, _translate_indent(prefix, model, _indent(source[index]))))
        if not candidates:
            return prefix
        nearest = min(distance for distance, _ in candidates)
        choices = {indent for distance, indent in candidates if distance == nearest}
        if len(choices) > 1:
            raise ToolFailure("新增行的缩进在上下文中有歧义，请用 read_file 中的原文精确替换")
        return choices.pop()

    norm = lambda line: line.translate(_PUNCTUATION).rstrip()
    matcher = difflib.SequenceMatcher(None, [norm(line) for line in old], [norm(line) for line in new], autojunk=False)
    shifted = []
    for _, start, stop, new_start, new_stop in matcher.get_opcodes():
        for index, line in enumerate(new[new_start:new_stop], start):
            if not line.strip():
                shifted.append(source[index] if index < stop and line == old[index] else line)
                continue
            prefix = _indent(line)
            if index < stop and old[index].strip():
                indent = _translate_indent(prefix, _indent(old[index]), _indent(source[index]))
            else:
                indent = inserted_indent(prefix, min(index, stop))
            shifted.append(indent + line[len(prefix):])
    return shifted


def _fuzzy_replace(raw: str, old: str, new: str, default_ending: str = "\n") -> tuple[str, str] | None:
    """按整行宽松匹配 old；唯一匹配时替换并保留文件逐行 CRLF/LF 行尾，返回 (新文本, 说明)，否则返回 None。"""
    trailing = old.endswith("\n")
    pattern = (old[:-1] if trailing else old).split("\n")
    if not any(line.strip() for line in pattern):
        return None  # 只有空白行时宽松匹配没有意义
    body = new[:-1] if trailing and new.endswith("\n") else new
    replacement = body.split("\n") if body else []
    line_matches = [m for m in re.finditer(r"[^\n]*(?:\n|$)", raw) if m.group(0) != ""]
    lines = [m.group(0).rstrip("\r\n") for m in line_matches]
    size = len(pattern)
    for label, normalize in _LENIENCY:
        wanted = [normalize(line) for line in pattern]
        hits = [i for i in range(len(lines) - size + 1)
                if [normalize(line) for line in lines[i:i + size]] == wanted]
        if not hits:
            continue
        if len(hits) > 1:
            raise ToolFailure(f"old 文本在{label}后匹配到 {len(hits)} 处，请提供更多上下文使其唯一")
        start = hits[0]
        last_match = line_matches[start + size - 1]
        has_newline = last_match.group(0).endswith("\n")
        if trailing and not has_newline:
            continue
        # 模型写的缩进可能与源码不同，且每行错得不一样：逐行参照对应的 old 行换算到源码缩进。
        shifted = _reindent_fuzzy_lines(pattern, replacement, lines[start:start + size])
        region_start = line_matches[start].start()
        region_end = last_match.end() if trailing else (last_match.start() + len(lines[start + size - 1]))
        region = raw[region_start:region_end]
        replacement_lf = "\n".join(shifted) + ("\n" if trailing and shifted else "")
        replaced = _with_region_endings(region, replacement_lf, _dominant_ending(region, default_ending))
        return raw[:region_start] + replaced + raw[region_end:], f"按{label}匹配到第 {start + 1}–{start + size} 行"
    return None


def _count_before(positions: list[int], offset: int) -> int:
    low, high = 0, len(positions)
    while low < high:
        mid = (low + high) // 2
        if positions[mid] < offset:
            low = mid + 1
        else:
            high = mid
    return low


def _apply_edit(raw: str, op: EditOp, default_ending: str | None = None) -> tuple[str, int, str]:
    file_ending = default_ending or _dominant_ending(raw, "\n")
    view = raw.replace("\r\n", "\n")
    removed = [m.start() - idx for idx, m in enumerate(re.finditer(r"\r\n", raw))]
    old, new = op.old.replace("\r\n", "\n"), op.new.replace("\r\n", "\n")
    matches: list[tuple[int, int]] = []
    pos = 0
    while (found := view.find(old, pos)) != -1:
        matches.append((found, found + len(old)))
        pos = found + len(old)
    if len(matches) > 1 and not op.replace_all:
        raise ToolFailure(f"old 文本出现了 {len(matches)} 次，请提供更多上下文使其唯一，或设置 replace_all")
    if matches:
        selected = matches if op.replace_all else matches[:1]
        parts = []
        cursor = 0
        for v_start, v_end in selected:
            s_start = v_start + _count_before(removed, v_start)
            s_end = v_end + _count_before(removed, v_end)
            parts.append(raw[cursor:s_start])
            region = raw[s_start:s_end]
            parts.append(_with_region_endings(region, new, _dominant_ending(region, file_ending)))
            cursor = s_end
        parts.append(raw[cursor:])
        return "".join(parts), len(selected), ""
    fuzzy = None if op.replace_all else _fuzzy_replace(raw, old, new, file_ending)
    if fuzzy is None:
        raise ToolFailure("没有找到 old 文本，请先 read_file 或 search_files 确认原文（注意缩进与空白）")
    return fuzzy[0], 1, fuzzy[1]


@registry.register("edit_file", "对已登记当前版本的原文做查找替换。缺少原文或当前版本时先 read_file。"
                   "old 必须唯一（除非 replace_all），空白或标点有出入时按整行唯一匹配。"
                   "同一文件多处修改用 edits 一次提交（按顺序应用，任一处失败则整个文件不改）。版本冲突须重新读取并合并。",
                   EditFileArgs)
async def edit_file(ctx: ToolContext, args: EditFileArgs):
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    expected = versions.get(key)
    if expected is None:
        raise ToolFailure(f"修改 {args.path} 前必须先 read_file 读取当前版本")
    if safe_join(storage.game_dir(ctx.project_id), args.path).suffix.lower() not in TEXT_SUFFIXES:
        raise ToolFailure(f"不是文本文件：{args.path}")
    data, revision = storage.read_game_bytes_snapshot(ctx.project_id, args.path)
    if revision != expected:
        raise FileConflictError(f"文件版本冲突：{args.path} 在上次读取后已改变。请重新 read_file 并合并最新内容后重试。")
    if len(data) > EDIT_LIMIT:
        raise ToolFailure(f"{args.path} 超过 {EDIT_LIMIT // 1_000_000} MB，不能用 edit_file 修改")
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ToolFailure(f"{args.path} 不是 UTF-8 编码，edit_file 无法在不损坏原有字符的前提下修改；"
                          "请向用户说明，或在确认内容后用 write_file 以 UTF-8 整体重写") from None
    # 剥离并原样保留 UTF-8 BOM，逐区域通过 LCS 保留 CRLF/LF 行尾。
    bom, updated = _split_bom(raw)
    file_ending = _dominant_ending(updated, "\n")
    operations = args.operations()
    total, notes = 0, []
    for index, op in enumerate(operations, 1):
        try:
            updated, count, note = _apply_edit(updated, op, file_ending)
        except ToolFailure as error:
            if len(operations) == 1:
                raise
            raise ToolFailure(f"第 {index} 处修改失败，文件未改动：{error}") from None
        total += count
        if note:
            notes.append(f"第 {index} 处{note}" if len(operations) > 1 else note)
    content = (bom + updated).encode("utf-8")
    storage.write_game_bytes(ctx.project_id, args.path, content, expected_revision=expected)
    versions[key] = content_revision(content)
    ctx.services.refresh_preview(ctx.project_id)
    ctx.emit("file.changed", {"path": args.path})
    hint = f"；{'；'.join(notes)}，必要时 read_file 核对缩进" if notes else ""
    diag = await syntax_hint(ctx.services, args.path, content)
    return f"已修改 {args.path}（替换 {total} 处{hint}）{diag}"


class PathArgs(BaseModel):
    path: str


@registry.register("delete_file", "删除工程中的文件；须先 read_file，版本改变时拒绝删除。", PathArgs)
async def delete_file(ctx: ToolContext, args: PathArgs):
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    storage.delete_game_file(ctx.project_id, args.path, expected_revision=versions.get(key))
    versions.pop(key, None)
    ctx.emit("file.changed", {"path": args.path, "deleted": True})
    return f"已删除 {args.path}"


class PatchFileOp(BaseModel):
    action: Literal["add", "update", "delete"] = Field(description="操作类型：add 新建文件、update 修改已有文件、delete 删除已有文件")
    path: str = Field(description="相对游戏工程根目录的路径")
    content: str = Field("", description="action=add 时必填的完整文件内容")
    edits: list[EditOp] = Field(default_factory=list, max_length=30, description="action=update 时按顺序应用的查找替换列表")

    @model_validator(mode="after")
    def _check_fields(self):
        if self.action == "add":
            if self.edits:
                raise ValueError("action=add 时不要填写 edits")
        elif self.action == "update":
            if not self.edits:
                raise ValueError("action=update 时必须提供 edits 列表")
            if self.content:
                raise ValueError("action=update 时不要填写 content")
        elif self.action == "delete":
            if self.content or self.edits:
                raise ValueError("action=delete 时不要填写 content 或 edits")
        return self


class PatchFilesArgs(BaseModel):
    files: list[PatchFileOp] = Field(min_length=1, max_length=20, description="一次提交的一组跨文件操作；任一文件校验或替换失败时全部文件均不修改")


@registry.register("patch_files", "跨多个文件一次完成新建（add）、查找替换修改（update）或删除（delete）；修改/删除已有文件前必须先 read_file。"
                   "全部校验通过后才写入，任一操作失败则所有文件均不修改；写入中途出错时恢复已改动的文件。",
                   PatchFilesArgs)
async def patch_files(ctx: ToolContext, args: PatchFilesArgs):
    storage = ctx.services.storage
    versions = _file_versions(ctx)
    seen_keys: set[str] = set()
    writes: list[tuple[str, str, bytes, str | None, str]] = []  # (路径, 版本键, 内容, 期望版本, 摘要)
    deletes: list[tuple[str, str, str]] = []
    artifacts: list[str] = []
    for idx, item in enumerate(args.files, 1):
        key = storage.game_file_key(ctx.project_id, item.path)
        if key in seen_keys:
            raise ToolFailure(f"第 {idx} 项（{item.path}）重复出现在同一次 patch_files 中；同一文件的多处修改请合并到该项的 edits 列表。")
        seen_keys.add(key)
        target = storage._writable_game_path(ctx.project_id, item.path)
        if item.action in {"add", "update"} and target.suffix.lower() not in TEXT_SUFFIXES:
            raise ToolFailure(f"不是文本文件：{item.path}")
        if item.action == "add":
            if target.is_file():
                raise FileConflictError(f"文件已存在：{item.path}。修改已有文件请先 read_file 再使用 action='update'。")
            writes.append((item.path, key, item.content.encode("utf-8"), None, f"A {item.path}（{len(item.content)} 字符）"))
            artifacts.append(target.name)
            continue
        expected = versions.get(key)
        if expected is None:
            verb = "修改" if item.action == "update" else "删除"
            raise ToolFailure(f"{verb} {item.path} 前必须先 read_file 读取当前版本")
        data, revision = storage.read_game_bytes_snapshot(ctx.project_id, item.path)
        if revision != expected:
            raise FileConflictError(f"文件版本冲突：{item.path} 在上次读取后已改变。请重新 read_file 并合并最新内容后重试。")
        if item.action == "delete":
            deletes.append((item.path, key, expected))
            continue
        if len(data) > EDIT_LIMIT:
            raise ToolFailure(f"{item.path} 超过 {EDIT_LIMIT // 1_000_000} MB，不能修改")
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ToolFailure(f"{item.path} 不是 UTF-8 编码，无法修改") from None
        bom, updated = _split_bom(raw)
        file_ending = _dominant_ending(updated, "\n")
        total, notes = 0, []
        for op_idx, op in enumerate(item.edits, 1):
            try:
                updated, count, note = _apply_edit(updated, op, file_ending)
            except ToolFailure as error:
                raise ToolFailure(f"{item.path} 第 {op_idx} 处修改失败，全部文件未改动：{error}") from None
            total += count
            if note:
                notes.append(f"第 {op_idx} 处{note}" if len(item.edits) > 1 else note)
        hint = f"；{'；'.join(notes)}" if notes else ""
        writes.append((item.path, key, (bom + updated).encode("utf-8"), expected, f"M {item.path}（替换 {total} 处{hint}）"))
        artifacts.append(target.name)
    # 存储层在锁内重新核对全部版本后再执行；中途出错会恢复已改动的文件后抛出，不留下半套修改。
    storage.apply_game_changes(ctx.project_id, [(rel, content, exp) for rel, _, content, exp, _ in writes],
                               [(rel, exp) for rel, _, exp in deletes])
    summaries = []
    for rel, key, content, _, summary in writes:
        versions[key] = content_revision(content)
        ctx.emit("file.changed", {"path": rel, "size": len(content)})
        summaries.append(summary + await syntax_hint(ctx.services, rel, content))
    for rel, key, _ in deletes:
        versions.pop(key, None)
        ctx.emit("file.changed", {"path": rel, "deleted": True})
        summaries.append(f"D {rel}")
    ctx.services.refresh_preview(ctx.project_id)
    return ToolOutput("已批量应用修改：\n" + "\n".join(summaries), list(dict.fromkeys(artifacts)))
