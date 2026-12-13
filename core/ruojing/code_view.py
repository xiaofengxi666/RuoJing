"""Mechanical code map and objective static facts for iterative game development.

Design references (concepts only, clean-room implementation):
- RSIGame project_map: re-scan symbol line numbers every round, bind optional
  one-line annotations by `path::symbol` rather than drifting line numbers, and
  record only locations/roles (never conclusions about whether code works).
- RSIGame static_view: count unreferenced disk assets and primitive vs. authored
  drawing calls mechanically with zero LLM calls to anchor visual reviews.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .paths import filesystem_path
from .storage import IGNORED_DIRS, _atomic_write, safe_join

SKIP_DIRS = IGNORED_DIRS | {"dist", "export", "vendor", "runtime", "_repair_evidence", "demo_outputs"}
CODE_SUFFIXES = (".js", ".mjs", ".ts", ".tsx", ".gd", ".cs", ".rj")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif")
AUDIO_SUFFIXES = (".mp3", ".wav", ".ogg", ".m4a")
MODEL_SUFFIXES = (".glb", ".gltf", ".obj")
WEB_REF_SUFFIXES = (".js", ".mjs", ".ts", ".tsx", ".html", ".css", ".rj", ".json")
GODOT_REF_SUFFIXES = (".gd", ".tscn", ".tres", ".godot", ".cfg", ".json")
MANIFEST_FILES = frozenset({"game-assets.json", "game-design.json", "tuning.json", "ruojing-playtest.json"})
BYPRODUCT_NAMES = frozenset({"preview.png", "style_anchor.png"})
BYPRODUCT_SUFFIXES = ("_contact_sheet.png",)

MAX_SCAN_BYTES = 256_000
MAX_SCAN_FILES = 120
MAX_NOTE_LEN = 160

_JS_KEYWORDS = frozenset({
    "if", "else", "for", "while", "do", "switch", "catch", "finally", "with",
    "return", "throw", "try", "new", "delete", "typeof", "void", "await",
})
_GD_FUNC = re.compile(r"^[ \t]*(?:static[ \t]+)?(?:func|class)[ \t]+([A-Za-z_]\w*)\b", re.M)
_JS_FUNC = re.compile(
    r"^[ \t]*(?:export[ \t]+(?:default[ \t]+)?)?(?:async[ \t]+)?(?:function|class)[ \t]+([A-Za-z_$][\w$]*)\b",
    re.M,
)
_JS_ARROW = re.compile(
    r"^[ \t]*(?:export[ \t]+)?(?:const|let|var)[ \t]+([A-Za-z_$][\w$]*)[ \t]*=[ \t]*(?:async[ \t]*)?"
    r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)[ \t]*=>",
    re.M,
)
_JS_METHOD = re.compile(
    r"^[ \t]{2,}(?:static[ \t]+)?(?:async[ \t]+)?([A-Za-z_$][\w$]*)[ \t]*\([^)]*\)[ \t]*\{",
    re.M,
)
_RJ_DECL = re.compile(r"^[ \t]*(?:fn|func|function|rule|scene|entity)[ \t]+([A-Za-z_]\w*)\b", re.M)
_CS_TYPE = re.compile(
    r"^[ \t]*(?:(?:public|private|protected|internal|static|abstract|sealed|partial|readonly)[ \t]+)*"
    r"(?:class|struct|interface|enum|record)[ \t]+([A-Za-z_]\w*)\b",
    re.M,
)
_CS_METHOD = re.compile(
    r"^[ \t]*(?:(?:public|private|protected|internal|static|virtual|override|abstract|async|sealed|new|extern)[ \t]+)+"
    r"(?:[A-Za-z_][\w\<\>\[\],?\. ]*[ \t]+)([A-Za-z_]\w*)[ \t]*\([^;{}]*\)[ \t]*(?:where\b[^{]*)?(?:\{|=>)",
    re.M,
)
_CS_KEYWORDS = frozenset({"if", "else", "for", "foreach", "while", "switch", "catch", "using", "lock", "return", "new"})
_ENUM = re.compile(r"^[ \t]*(?:export[ \t]+)?(?:const[ \t]+)?enum[ \t]+([A-Za-z_]\w*)[ \t]*\{([^}]*)\}", re.M)

_WEB_PRIMITIVE = re.compile(
    r"\b(?:fillRect|strokeRect|roundRect|ellipse|clearRect)\s*\("
    r"|\bctx\.arc\s*\("
    r"|\.add\.(?:rectangle|circle|ellipse|triangle|polygon|star|arc|line|grid)\s*\("
    r"|\.(?:fill|stroke)(?:Rect|RoundedRect|Circle|Ellipse|Triangle|Points|Path)\s*\("
    r"|\b(?:BoxGeometry|SphereGeometry|CylinderGeometry|ConeGeometry|PlaneGeometry)\s*\("
)
_WEB_AUTHORED = re.compile(
    r"\bdrawImage\s*\(|\bTextureLoader\b|\bGLTFLoader\b|\bnew\s+Image\s*\("
    r"|<img\b|\.load\.(?:image|spritesheet|atlas|svg)\s*\(|\btrackMeshAsset\s*\("
)
_GODOT_PRIMITIVE = re.compile(
    r"\bdraw_(?:rect|circle|line|polygon|colored_polygon|arc|multiline)\s*\("
    r"|\b(?:ColorRect|StyleBoxFlat|PlaceholderTexture2D)\b"
)
_GODOT_AUTHORED = re.compile(
    r"\b(?:Sprite2D|TextureRect|AnimatedSprite2D|Texture2D|MeshInstance3D)\b"
    r"|(?:pre)?load\s*\(\s*[\"']res://"
)
_PROJECT_MAP_BLOCK = re.compile(r"project_map\s*:\s*(\{[\s\S]{2,4000}?\})")
_EMOJI_ART = re.compile(r"[\U0001F300-\U0001FAFF]|[\u2600-\u27BF]\uFE0F")


def _is_linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _walk_files(root: Path, suffixes: tuple[str, ...], *, skip_dirs=SKIP_DIRS, limit: int = MAX_SCAN_FILES) -> list[Path]:
    base = filesystem_path(root)
    if not base.is_dir() or _is_linked(base):
        return []
    found: list[Path] = []
    stack = [base]
    while stack and len(found) < limit:
        folder = stack.pop()
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        subdirs = []
        for entry in entries:
            if _is_linked(entry):
                continue
            if entry.is_dir():
                if entry.name not in skip_dirs:
                    subdirs.append(entry)
            elif entry.is_file() and entry.suffix.lower() in suffixes:
                found.append(entry)
                if len(found) >= limit:
                    break
        stack.extend(reversed(subdirs))
    return found


def _read_bounded_text(path: Path) -> str:
    try:
        with filesystem_path(path).open("rb") as handle:
            data = handle.read(MAX_SCAN_BYTES + 1)
        if not data or len(data) > MAX_SCAN_BYTES or b"\0" in data:
            return ""
        return data.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _leading_comment(lines: list[str], line_no: int) -> str:
    """Extract a short factual comment immediately above a symbol, if present."""
    index = line_no - 2
    if index < 0 or index >= len(lines):
        return ""
    raw = lines[index].strip()
    for prefix in ("##", "#", "//", "*"):
        if raw.startswith(prefix):
            text = raw.lstrip("#/* ").rstrip("*/ ").strip()
            if 2 <= len(text) <= MAX_NOTE_LEN:
                return text
    return ""


def source_declarations(path: Path):
    text = _read_bounded_text(path)
    suffix = path.suffix.lower()
    if suffix == ".gd":
        patterns = (_GD_FUNC,)
    elif suffix == ".rj":
        patterns = (_RJ_DECL,)
    elif suffix == ".cs":
        patterns = (_CS_TYPE, _CS_METHOD)
    elif suffix in CODE_SUFFIXES:
        patterns = (_JS_FUNC, _JS_ARROW, _JS_METHOD)
    else:
        patterns = ()
    hits = sorted(
        (match.start(), match[1])
        for pattern in patterns
        for match in pattern.finditer(text)
        if not (
            (pattern is _JS_METHOD and match[1] in _JS_KEYWORDS)
            or (pattern is _CS_METHOD and match[1] in _CS_KEYWORDS)
        )
    )
    return text, hits


def scan_project_map(root: Path) -> dict:
    """Scan game source files for symbol names and fresh 1-based line ranges."""
    base = filesystem_path(root)
    files: dict[str, dict] = {}
    for path in _walk_files(base, CODE_SUFFIXES):
        text, hits = source_declarations(path)
        if not hits:
            continue
        # Deduplicate hits on the same line, preserving source order.
        lines = text.splitlines()
        total_lines = max(1, len(lines))
        seen_lines: set[int] = set()
        ordered: list[tuple[int, str]] = []
        for pos, name in hits:
            line_no = text.count("\n", 0, pos) + 1
            if line_no not in seen_lines:
                seen_lines.add(line_no)
                ordered.append((line_no, name))
        symbols = []
        for idx, (start_line, name) in enumerate(ordered):
            end_line = ordered[idx + 1][0] - 1 if idx + 1 < len(ordered) else total_lines
            entry = {"name": name, "line": start_line, "end": max(start_line, end_line)}
            if comment := _leading_comment(lines, start_line):
                entry["doc"] = comment
            symbols.append(entry)
        rel = path.relative_to(base).as_posix()
        files[rel] = {"lines": total_lines, "symbols": symbols}
    return {
        "files": files,
        "symbol_count": sum(len(info["symbols"]) for info in files.values()),
    }


def merge_project_map(skeleton: dict, notes: dict[str, str] | None = None) -> dict:
    """Attach saved `path::symbol` annotations to freshly scanned line numbers."""
    live = {f"{rel}::{sym['name']}" for rel, info in skeleton.get("files", {}).items() for sym in info.get("symbols", [])}
    saved = notes or {}
    kept = {key: value for key, value in saved.items() if key in live and isinstance(value, str) and value.strip()}
    lost = sorted(set(saved) - live)
    return {**skeleton, "notes": kept, "lost_notes": lost, "note_count": len(kept)}


def extract_notes_from_text(text: str) -> dict[str, str]:
    """Parse an optional `project_map: {...}` JSON object from an agent summary."""
    if not text or "project_map" not in text:
        return {}
    notes: dict[str, str] = {}
    for match in _PROJECT_MAP_BLOCK.finditer(text):
        try:
            payload = json.loads(match.group(1))
        except (ValueError, TypeError):
            continue
        if isinstance(payload, dict):
            for key, value in payload.items():
                if isinstance(key, str) and isinstance(value, str) and "::" in key and value.strip():
                    notes[key.strip()] = value.strip()[:MAX_NOTE_LEN]
    return notes


def take_project_map_notes(merged: dict, additions: dict[str, str] | None) -> tuple[dict, int]:
    """Fold only valid live `path::symbol` annotations into the map."""
    if not additions:
        return merged, 0
    live = {f"{rel}::{sym['name']}" for rel, info in merged.get("files", {}).items() for sym in info.get("symbols", [])}
    notes = dict(merged.get("notes") or {})
    added = 0
    for key, value in additions.items():
        clean_key = str(key).strip()
        if clean_key in live and isinstance(value, str) and value.strip():
            clean_val = " ".join(value.split())[:MAX_NOTE_LEN]
            if notes.get(clean_key) != clean_val:
                added += 1
            notes[clean_key] = clean_val
    return {**merged, "notes": notes, "note_count": len(notes)}, added


def render_project_map(merged: dict, *, cap_per_file: int = 36, max_chars: int = 3200) -> str:
    """Format the live code map for prompt injection. Returns '' when empty."""
    files = merged.get("files") or {}
    if not files:
        return ""
    notes = merged.get("notes") or {}
    lines = [
        "# 工程代码地图（机械实时扫描）",
        "行号在任务开始前实时读取，仅表示符号位置与职责，不代表代码是否正确或已修复。",
    ]
    for rel, info in files.items():
        symbols = info.get("symbols") or []
        lines.append(f"\n- {rel}（{info['lines']} 行，{len(symbols)} 个符号）")
        annotated = []
        plain = []
        for sym in symbols:
            key = f"{rel}::{sym['name']}"
            desc = notes.get(key) or sym.get("doc") or ""
            if desc:
                annotated.append((sym, desc))
            else:
                plain.append(sym)
        for sym, desc in annotated[:cap_per_file]:
            lines.append(f"  {sym['line']}-{sym['end']} {sym['name']}：{desc}")
        room = max(0, cap_per_file - len(annotated))
        if plain and room > 0:
            compact = [f"{sym['name']}:{sym['line']}" for sym in plain[:room]]
            for start in range(0, len(compact), 5):
                lines.append("  " + "  ".join(compact[start:start + 5]))
            if len(plain) > room:
                lines.append(f"  …另有 {len(plain) - room} 个符号")
    if lost := merged.get("lost_notes"):
        names = ", ".join(item.split("::", 1)[-1] for item in lost[:8])
        lines.append(f"\n上轮后已删除或改名的符号：{names}")
    lines.append("\n如需向后续轮次传递关键函数职责，可在交付总结附一行 `project_map: {\"路径::符号\": \"一句话职责\"}`。")
    text = "\n".join(lines)
    if len(text) <= max_chars:
        return text
    suffix = "\n…代码地图已截断；其余文件请按需读取。"
    return text[:max(0, max_chars - len(suffix))] + suffix


def project_map_path(storage, pid: str, run_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
        raise ValueError("运行标识无效")
    return filesystem_path(safe_join(storage.project_dir(pid), f"runtime/rollouts/{run_id}/project_map.json"))


def load_project_map_notes(storage, pid: str, run_id: str) -> dict[str, str]:
    try:
        path = project_map_path(storage, pid, run_id)
        if not path.is_file():
            return {}
        data = json.loads(path.read_text("utf-8"))
        notes = data.get("notes")
        return {k: v for k, v in notes.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(notes, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_project_map_notes(storage, pid: str, run_id: str, merged: dict) -> Path:
    path = project_map_path(storage, pid, run_id)
    payload = {
        "notes": merged.get("notes") or {},
        "lost_notes": merged.get("lost_notes") or [],
        "symbol_count": merged.get("symbol_count", 0),
    }
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
    return path


def _is_byproduct(path: Path) -> bool:
    low = path.name.lower()
    return low in BYPRODUCT_NAMES or any(low.endswith(sfx) for sfx in BYPRODUCT_SUFFIXES)


def scan_static_view(root: Path, engine: str = "web") -> dict:
    """Collect objective, zero-LLM static facts: disk assets vs code refs and draw calls."""
    base = filesystem_path(root)
    is_godot = engine == "godot" or (base / "project.godot").is_file()
    ref_suffixes = GODOT_REF_SUFFIXES if is_godot else WEB_REF_SUFFIXES
    src_texts: list[str] = []
    source_files = 0
    total_lines = 0
    primitive_draws = 0
    authored_draws = 0
    enums: dict[str, int] = {}
    emoji_count = 0
    emoji_locations: list[str] = []

    prim_re = _GODOT_PRIMITIVE if is_godot else _WEB_PRIMITIVE
    auth_re = _GODOT_AUTHORED if is_godot else _WEB_AUTHORED

    for path in _walk_files(base, ref_suffixes):
        if path.name in MANIFEST_FILES:
            continue
        text = _read_bounded_text(path)
        if not text:
            continue
        src_texts.append(text)
        suffix = path.suffix.lower()
        if suffix in CODE_SUFFIXES or (is_godot and suffix == ".tscn") or (not is_godot and suffix in (".html", ".htm")):
            rel = path.relative_to(base).as_posix()
            for line_no, line in enumerate(text.splitlines(), 1):
                stripped = line.lstrip()
                if stripped.startswith(("//", "#", "/*", "*", "<!--")):
                    continue
                if _EMOJI_ART.search(line):
                    emoji_count += 1
                    if len(emoji_locations) < 12:
                        emoji_locations.append(f"{rel}:{line_no}")
        if suffix in CODE_SUFFIXES or (is_godot and suffix == ".tscn"):
            source_files += 1
            total_lines += text.count("\n") + 1
            primitive_draws += len(prim_re.findall(text))
            authored_draws += len(auth_re.findall(text))
            for name, body in _ENUM.findall(text):
                members = [m.strip() for m in body.split(",") if m.strip()]
                if members:
                    enums[name] = len(members)

    corpus = "\n".join(src_texts)

    def _audit(suffixes: tuple[str, ...]) -> tuple[int, list[str]]:
        files = [p for p in _walk_files(base, suffixes) if not _is_byproduct(p)]
        unreferenced: list[str] = []
        for p in files:
            rel = p.relative_to(base).as_posix()
            tokens = [rel, p.name]
            if len(p.stem) >= 3:
                tokens.append(p.stem)
            if not any(tok in corpus for tok in tokens):
                unreferenced.append(rel)
        return len(files), unreferenced

    img_total, img_unused = _audit(IMAGE_SUFFIXES)
    aud_total, aud_unused = _audit(AUDIO_SUFFIXES)
    mod_total, mod_unused = _audit(MODEL_SUFFIXES)
    draw_total = primitive_draws + authored_draws
    authored_ratio = round(authored_draws / draw_total, 3) if draw_total > 0 else None

    return {
        "engine": "godot" if is_godot else engine,
        "source_files": source_files,
        "total_lines": total_lines,
        "images": {"total": img_total, "referenced": img_total - len(img_unused), "unreferenced": img_unused[:12],
                   "unreferenced_count": len(img_unused)},
        "audio": {"total": aud_total, "referenced": aud_total - len(aud_unused), "unreferenced": aud_unused[:12],
                  "unreferenced_count": len(aud_unused)},
        "models": {"total": mod_total, "referenced": mod_total - len(mod_unused), "unreferenced": mod_unused[:12],
                   "unreferenced_count": len(mod_unused)},
        "drawing": {"primitive_calls": primitive_draws, "authored_calls": authored_draws,
                    "authored_ratio": authored_ratio},
        "enums": enums,
        "emoji": {"count": emoji_count, "locations": emoji_locations},
    }


def render_static_view(facts: dict) -> str:
    """Render objective static counts without evaluative verdicts."""
    if not facts:
        return ""
    parts = [f"源码 {facts.get('source_files', 0)} 个文件 / {facts.get('total_lines', 0)} 行"]
    for label, key in (("图片资产", "images"), ("音频资产", "audio"), ("3D 模型", "models")):
        bucket = facts.get(key) or {}
        if bucket.get("total", 0) > 0:
            line = f"{label} {bucket['referenced']}/{bucket['total']} 已在源码引用"
            if bucket.get("unreferenced_count", 0) > 0:
                names = ", ".join(bucket["unreferenced"][:6])
                more = f" 等 {bucket['unreferenced_count']} 项" if bucket["unreferenced_count"] > 6 else ""
                line += f"（未引用：{names}{more}）"
            parts.append(line)
    drawing = facts.get("drawing") or {}
    prim, auth = drawing.get("primitive_calls", 0), drawing.get("authored_calls", 0)
    if prim + auth > 0:
        ratio = int(round((drawing.get("authored_ratio") or 0) * 100))
        parts.append(f"绘制调用：贴图/外部资产 {auth} 处，基础几何图元 {prim} 处（资产绘制占比 {ratio}%）")
    enums = facts.get("enums") or {}
    if enums:
        summary = ", ".join(f"{name}({count})" for name, count in list(enums.items())[:6])
        parts.append(f"显式枚举：{summary}")
    emoji = facts.get("emoji") or {}
    if emoji.get("count", 0) > 0:
        locs = ", ".join((emoji.get("locations") or [])[:6])
        more = f" 等 {emoji['count']} 处" if emoji["count"] > 6 else ""
        parts.append(f"源码表情符号：{emoji['count']} 处（{locs}{more}，请结合画面核对是否充当美术占位）")
    return "；".join(parts)


_IDENT_RE = re.compile(r"^[A-Za-z_$][\w$]*$")
_TOKEN_RE = re.compile(r"[A-Za-z_$][\w$]*")
_INDEX_CACHE: dict[str, "SymbolGraphIndex"] = {}
_MAX_CACHED_INDEXES = 16


def _parse_file_symbols(path: Path) -> tuple[str, dict | None]:
    text, hits = source_declarations(path)
    if not hits:
        return text, None
    lines = text.splitlines()
    total_lines = max(1, len(lines))
    seen_lines: set[int] = set()
    ordered: list[tuple[int, str]] = []
    for pos, name in hits:
        line_no = text.count("\n", 0, pos) + 1
        if line_no not in seen_lines:
            seen_lines.add(line_no)
            ordered.append((line_no, name))
    symbols = []
    for idx, (start_line, name) in enumerate(ordered):
        end_line = ordered[idx + 1][0] - 1 if idx + 1 < len(ordered) else total_lines
        entry = {"name": name, "line": start_line, "end": max(start_line, end_line)}
        if comment := _leading_comment(lines, start_line):
            entry["doc"] = comment
        symbols.append(entry)
    return text, {"lines": total_lines, "symbols": symbols}


class SymbolGraphIndex:
    """Incremental per-project symbol definition and reference index.

    Tracks (mtime_ns, size) per source file and supports explicit FileEvent
    invalidation/update so repeated goto_definition / goto_references queries
    only re-parse modified files.
    """

    def __init__(self, root: Path):
        self.root = filesystem_path(root)
        self._stamps: dict[str, tuple[int, int]] = {}
        self._files: dict[str, dict] = {}
        self._lines: dict[str, list[str]] = {}
        self._tokens: dict[str, dict[str, list[int]]] = {}
        self.parse_count: int = 0

    def _stat_key(self, path: Path) -> tuple[int, int] | None:
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _index_file(self, rel: str, path: Path, stamp: tuple[int, int]) -> None:
        text, info = _parse_file_symbols(path)
        self.parse_count += 1
        self._stamps[rel] = stamp
        if info is not None:
            self._files[rel] = info
        else:
            self._files.pop(rel, None)
        if not text:
            self._lines.pop(rel, None)
            self._tokens.pop(rel, None)
            return
        raw_lines = text.splitlines()
        self._lines[rel] = [line.strip()[:MAX_NOTE_LEN] for line in raw_lines]
        token_map: dict[str, list[int]] = {}
        for line_no, line in enumerate(raw_lines, 1):
            seen_in_line: set[str] = set()
            for match in _TOKEN_RE.finditer(line):
                tok = match.group(0)
                if tok not in seen_in_line:
                    seen_in_line.add(tok)
                    token_map.setdefault(tok, []).append(line_no)
        self._tokens[rel] = token_map

    def _drop_file(self, rel: str) -> None:
        self._stamps.pop(rel, None)
        self._files.pop(rel, None)
        self._lines.pop(rel, None)
        self._tokens.pop(rel, None)

    def apply_file_event(self, rel_path: str, kind: str = "modified") -> None:
        rel = rel_path.replace("\\", "/").lstrip("./")
        if kind == "deleted":
            self._drop_file(rel)
            return
        candidate = self.root / rel
        if candidate.suffix.lower() not in CODE_SUFFIXES or not candidate.is_file() or _is_linked(candidate):
            self._drop_file(rel)
            return
        stamp = self._stat_key(candidate)
        if stamp is None:
            self._drop_file(rel)
            return
        self._index_file(rel, candidate, stamp)

    def refresh(self) -> None:
        live: set[str] = set()
        for path in _walk_files(self.root, CODE_SUFFIXES):
            rel = path.relative_to(self.root).as_posix()
            live.add(rel)
            stamp = self._stat_key(path)
            if stamp is None:
                self._drop_file(rel)
                continue
            if self._stamps.get(rel) != stamp:
                self._index_file(rel, path, stamp)
        for stale in list(self._stamps):
            if stale not in live:
                self._drop_file(stale)

    def project_map(self) -> dict:
        self.refresh()
        files = {rel: self._files[rel] for rel in sorted(self._files)}
        return {
            "files": files,
            "symbol_count": sum(len(info["symbols"]) for info in files.values()),
        }

    def goto_definition(self, symbol: str, *, limit: int = 20) -> list[dict]:
        return find_symbol_definitions(self.root, symbol, project_map=self.project_map(), limit=limit)

    def goto_references(self, symbol: str, *, include_definitions: bool = False, limit: int = 50) -> list[dict]:
        target = (symbol or "").strip()
        if not target or not _IDENT_RE.match(target):
            return []
        self.refresh()
        def_lines = {
            (rel, sym["line"])
            for rel, info in self._files.items()
            for sym in info.get("symbols") or ()
            if sym.get("name") == target
        }
        refs: list[dict] = []
        cap = max(1, limit)
        for rel in sorted(self._tokens):
            hit_lines = self._tokens[rel].get(target)
            if not hit_lines:
                continue
            lines = self._lines.get(rel) or ()
            for line_no in hit_lines:
                is_def = (rel, line_no) in def_lines
                if is_def and not include_definitions:
                    continue
                text = lines[line_no - 1] if 1 <= line_no <= len(lines) else ""
                refs.append({
                    "path": rel,
                    "line": line_no,
                    "is_definition": is_def,
                    "text": text,
                })
                if len(refs) >= cap:
                    return refs
        return refs


def get_symbol_index(root: Path) -> SymbolGraphIndex:
    key = str(filesystem_path(root))
    index = _INDEX_CACHE.get(key)
    if index is None:
        if len(_INDEX_CACHE) >= _MAX_CACHED_INDEXES:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        index = SymbolGraphIndex(root)
        _INDEX_CACHE[key] = index
    return index


def notify_file_event(root: Path, rel_path: str, kind: str = "modified") -> None:
    key = str(filesystem_path(root))
    index = _INDEX_CACHE.get(key)
    if index is not None:
        index.apply_file_event(rel_path, kind=kind)


def find_symbol_definitions(
    root: Path,
    symbol: str,
    *,
    project_map: dict | None = None,
    limit: int = 20,
) -> list[dict]:
    """Locate definitions of `symbol` across scanned project source files."""
    target = (symbol or "").strip()
    if not target:
        return []
    scanned = project_map if project_map is not None else scan_project_map(root)
    exact: list[dict] = []
    folded: list[dict] = []
    target_low = target.casefold()
    for rel, info in (scanned.get("files") or {}).items():
        for sym in info.get("symbols") or ():
            name = sym.get("name") or ""
            entry = {
                "path": rel,
                "name": name,
                "line": sym["line"],
                "end": sym["end"],
            }
            if sym.get("doc"):
                entry["doc"] = sym["doc"]
            if name == target:
                exact.append(entry)
            elif name.casefold() == target_low:
                folded.append(entry)
    hits = exact or folded
    return hits[: max(1, limit)]


def find_symbol_references(
    root: Path,
    symbol: str,
    *,
    include_definitions: bool = False,
    project_map: dict | None = None,
    limit: int = 50,
) -> list[dict]:
    """Find bounded cross-file references to `symbol` across project source files."""
    target = (symbol or "").strip()
    if not target or not _IDENT_RE.match(target):
        return []
    base = filesystem_path(root)
    scanned = project_map if project_map is not None else scan_project_map(root)
    def_lines = {
        (rel, sym["line"])
        for rel, info in (scanned.get("files") or {}).items()
        for sym in info.get("symbols") or ()
        if sym.get("name") == target
    }
    pattern = re.compile(rf"(?<![\w$]){re.escape(target)}(?![\w$])")
    refs: list[dict] = []
    cap = max(1, limit)
    for path in _walk_files(base, CODE_SUFFIXES):
        text = _read_bounded_text(path)
        if not text or target not in text:
            continue
        rel = path.relative_to(base).as_posix()
        for line_no, line in enumerate(text.splitlines(), 1):
            if not pattern.search(line):
                continue
            is_def = (rel, line_no) in def_lines
            if is_def and not include_definitions:
                continue
            refs.append({
                "path": rel,
                "line": line_no,
                "is_definition": is_def,
                "text": line.strip()[:MAX_NOTE_LEN],
            })
            if len(refs) >= cap:
                return refs
    return refs


def navigate_symbol(
    root: Path,
    symbol: str,
    *,
    project_map: dict | None = None,
    def_limit: int = 20,
    ref_limit: int = 50,
) -> dict:
    """Return both definitions and cross-file references for `symbol`."""
    scanned = project_map if project_map is not None else scan_project_map(root)
    defs = find_symbol_definitions(root, symbol, project_map=scanned, limit=def_limit)
    refs = find_symbol_references(root, symbol, include_definitions=False, project_map=scanned, limit=ref_limit)
    return {
        "symbol": (symbol or "").strip(),
        "definitions": defs,
        "references": refs,
        "definition_count": len(defs),
        "reference_count": len(refs),
    }


def render_symbol_navigation(
    root: Path,
    query_text: str,
    *,
    project_map: dict | None = None,
    max_symbols: int = 5,
    ref_limit: int = 6,
) -> str:
    """Render compact definition & cross-file reference hints for symbols mentioned in `query_text`."""
    if not query_text:
        return ""
    scanned = project_map if project_map is not None else scan_project_map(root)
    known_symbols = []
    seen: set[str] = set()
    for info in (scanned.get("files") or {}).values():
        for sym in info.get("symbols") or ():
            name = sym.get("name") or ""
            if len(name) >= 3 and name not in seen and _IDENT_RE.match(name):
                seen.add(name)
                known_symbols.append(name)
    matched: list[str] = []
    for name in known_symbols:
        if re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", query_text):
            matched.append(name)
            if len(matched) >= max_symbols:
                break
    if not matched:
        return ""
    lines = ["# 关键符号引用导航（自动扫描）"]
    for name in matched:
        nav = navigate_symbol(root, name, project_map=scanned, def_limit=3, ref_limit=ref_limit)
        defs_txt = ", ".join(f"{d['path']}:{d['line']}" for d in nav["definitions"])
        refs_txt = ", ".join(f"{r['path']}:{r['line']}" for r in nav["references"])
        entry = f"- `{name}` 定义：{defs_txt or '未找到'}"
        if refs_txt:
            entry += f"；引用：{refs_txt}"
        lines.append(entry)
    return "\n".join(lines)

