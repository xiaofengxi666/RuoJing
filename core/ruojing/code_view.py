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
CODE_SUFFIXES = (".js", ".mjs", ".ts", ".tsx", ".gd", ".rj")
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


def scan_project_map(root: Path) -> dict:
    """Scan game source files for symbol names and fresh 1-based line ranges."""
    base = filesystem_path(root)
    files: dict[str, dict] = {}
    for path in _walk_files(base, CODE_SUFFIXES):
        text = _read_bounded_text(path)
        if not text:
            continue
        suffix = path.suffix.lower()
        hits: list[tuple[int, str]] = []
        if suffix == ".gd":
            hits = [(m.start(), m.group(1)) for m in _GD_FUNC.finditer(text)]
        elif suffix == ".rj":
            hits = [(m.start(), m.group(1)) for m in _RJ_DECL.finditer(text)]
        else:
            hits = [(m.start(), m.group(1)) for m in _JS_FUNC.finditer(text)]
            hits += [(m.start(), m.group(1)) for m in _JS_ARROW.finditer(text)]
            hits += [(m.start(), m.group(1)) for m in _JS_METHOD.finditer(text) if m.group(1) not in _JS_KEYWORDS]
        if not hits:
            continue
        # Deduplicate hits on the same line, preserving source order.
        hits.sort(key=lambda item: item[0])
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

    prim_re = _GODOT_PRIMITIVE if is_godot else _WEB_PRIMITIVE
    auth_re = _GODOT_AUTHORED if is_godot else _WEB_AUTHORED

    for path in _walk_files(base, ref_suffixes):
        if path.name in MANIFEST_FILES:
            continue
        text = _read_bounded_text(path)
        if not text:
            continue
        src_texts.append(text)
        if path.suffix.lower() in CODE_SUFFIXES or (is_godot and path.suffix.lower() == ".tscn"):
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
    return "；".join(parts)
