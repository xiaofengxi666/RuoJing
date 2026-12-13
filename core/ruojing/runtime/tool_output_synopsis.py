"""Bounded, deterministic indexes over the tool's visible text, never project files."""
import csv
import io
import json
import re
from itertools import islice


MAX_BYTES = 5_000_000
MAX_SYNOPSIS = 1200
MAX_ITEMS = 16
MARKER = "[结构摘要·"
_NUMBERED = re.compile(r"^ *([0-9]{1,10})\| ", re.M)
_DIAGNOSTIC = re.compile(
    r"(?:^|[\s:\[])(?:(?P<error>(?:script |fatal )?error|fatal|[\w.]+Error|panic)|warn(?:ing)?)"
    r"(?=[:：\]\[]| +[A-Z]+\d+\b)|(?P<cn>错误|警告)[:：]", re.I
)
_DECLARATION = re.compile(
    r"^(?:(?:export|default|declare|async|static|abstract|pub(?:\(crate\))?)\s+)*"
    r"(?:(?:function\s*\*?|class_name|class|interface|type|enum|struct|trait|impl|fn|func|def|signal|rule|scene)\s+"
    r"|(?:const|let|var)\s+(?=[\w$]+\s*(?::[^=]{1,100})?=\s*(?:async\s*)?(?:function\b|\([^)]{0,200}\)\s*=>|\w+\s*=>)))"
    r"([\w$]+)"
)
_NODE = re.compile(r'^\[node name="([^"]+)"')
_HEADING = re.compile(r"^#{1,6}\s+(.+)")
_EXPORT = re.compile(r"^(?:export|pub)\s+(?:const|var|let|static|mod)\s+([\w$]+)")
_XML_TAG = re.compile(r"^<([A-Za-z_][\w.:-]*)(?:\s|/?>)")
_YAML_KEY = re.compile(r"^([\w.-]{1,64}):(?:\s|$)")


def _short(value, limit=90):
    if isinstance(value, (list, dict)):
        return _shape(value)
    text = str(value)
    sample = " ".join(text[:limit].split())
    return sample + "…" if len(text) > limit else sample


def _keys(record):
    keys = ", ".join(_short(key, 32) for key in islice(record, 10))
    return keys + (", …" if len(record) > 10 else "")


def _shape(value):
    if isinstance(value, list):
        fields = f"，首项键：{_keys(value[0])}" if value and isinstance(value[0], dict) else ""
        return f"数组[{len(value)}]{fields}"
    if isinstance(value, dict):
        return f"对象[{len(value)}]：{_keys(value)}"
    if isinstance(value, str):
        return f"字符串[{len(value)}]"
    return "null" if value is None else "布尔" if isinstance(value, bool) else "数值"


def _index(title, items=()):
    return "\n".join([f"{MARKER}{title}]", *islice(items, MAX_ITEMS)])


def _checks(report):
    checks = report.get("checks")
    if not isinstance(checks, list) or not all(isinstance(check, dict) and isinstance(check.get("passed"), bool)
                                              for check in checks):
        return None
    errors = report.get("errors")
    errors = errors if isinstance(errors, list) else []
    failed = []
    count = 0
    for index, check in enumerate(checks):
        if check["passed"]:
            continue
        count += 1
        if len(failed) < MAX_ITEMS:
            detail = " ".join(f"{key}={_short(check[key], 48)}" for key in
                              ("step", "label", "path", "operator", "value", "actual", "criterion_id") if key in check)
            failed.append(f"checks[{index}] 失败 {detail}")
    if not checks and not errors:
        return None
    issues = [f"errors[{index}] {_short(error, 140)}" for index, error in enumerate(errors[:4])]
    if isinstance(report.get("audio_trial"), dict) and report["audio_trial"].get("issue"):
        issues.append("audio_trial.issue: " + _short(report["audio_trial"]["issue"]))
    return _index(f"试玩检查 {len(checks)}，失败 {count}，errors {len(errors)}", [*failed, *issues])


def _diagnostics(records, source):
    errors, warnings = {}, {}
    counts = {"error": 0, "warning": 0}
    for severity, position, message in records:
        counts[severity] += 1
        groups = errors if severity == "error" else warnings
        if message in groups:
            groups[message][1] += 1
        elif len(groups) < MAX_ITEMS:
            groups[message] = [position, 1]
    if errors or warnings:
        return _index(f"{source}：错误 {counts['error']}，警告 {counts['warning']}",
                      (f"{position} ×{count} {message}" for groups in (errors, warnings)
                       for message, (position, count) in groups.items()))
    return None


def _build_diagnostics(entries):
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or entry.get("severity") not in ("error", "warning"):
            continue
        path = ":".join(_short(entry[key], 80) for key in ("file", "line", "col") if key in entry)
        message = " ".join(_short(entry[key]) for key in ("code", "message") if key in entry)
        yield entry["severity"], f"diagnostics[{index}]", f"{path} {entry['severity']} {message}"


def _lines(text):
    offset = 0
    for number, raw in enumerate(io.StringIO(text, newline=""), 1):
        prefix = _NUMBERED.match(raw)
        line = raw[prefix.end():] if prefix else raw
        yield prefix[1] if prefix else number, offset, line[:512].rstrip()
        offset += len(raw)


def _log_entries(text, *, embedded=False):
    pending = None
    for number, offset, line in _lines(text):
        line = line.lstrip()
        if pending:
            severity, position, message = pending
            if line.startswith(("at: ", "at res://", "--> ")):
                message += " " + _short(line, 100)
            yield severity, position, message
            pending = None
        if not offset and not embedded:
            line = line.removeprefix("错误：")
        match = _DIAGNOSTIC.search(line)
        if match:
            severity = "error" if match["error"] or match["cn"] == "错误" else "warning"
            position = f"log L{number}" if embedded else f"offset={offset} L{number}"
            pending = severity, position, _short(line, 160)
    if pending:
        yield pending


def _within_json_budget(text):
    containers = text.count("[") + text.count("{")
    if containers + text.count(",") > 200_000:
        return False
    if containers <= 96:
        return True
    depth = 0
    quoted = False
    for match in re.finditer(r'\\.|["{}\[\]]', text):
        token = match[0]
        if token == '"':
            quoted = not quoted
        elif not quoted:
            depth += 1 if token in ("[", "{") else -1
            if depth > 96:
                return False
    return True


def _json_index(data):
    if isinstance(data, list):
        return _index("JSON " + _shape(data))
    if not isinstance(data, dict):
        return None
    if preview := _checks(data):
        return preview
    if isinstance(data.get("diagnostics"), list):
        if preview := _diagnostics(_build_diagnostics(data["diagnostics"]), "构建诊断"):
            return preview
    if isinstance(data.get("log"), str):
        if preview := _diagnostics(_log_entries(data["log"], embedded=True), "JSON 日志"):
            return preview
    return _index(f"JSON 对象，{len(data)} 个键", [f"键：{_keys(data)}", *(
        f"{_short(key, 40)}: {_shape(value)}" for key, value in islice(data.items(), MAX_ITEMS)
        if isinstance(value, (list, dict)))])


def _table(text, *, continuation):
    first = text[:2048].partition("\n")[0]
    delimiter = "\t" if "\t" in first else ","
    if delimiter not in first or first.count(delimiter) > 128 or text.count(delimiter) > 200_000:
        return None
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = next(rows)
    if len(header) < 2 or not all(name.strip() for name in header):
        return None
    if not continuation and not any(char.isalpha() for char in header[0]):
        return None
    count = 0
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            return None
        count += 1
    if count:
        kind = "TSV" if delimiter == "\t" else "CSV"
        if continuation:
            return _index(f"{kind} 片段，{len(header)} 列，{count + 1} 条记录（不推断表头）")
        return _index(f"{kind}，{len(header)} 列，表头后 {count} 条记录", ["首行：" + _keys(header)])
    return None


def _outline(text, body):
    samples, counts = {}, {}
    xml = body.startswith("<") and "<!" not in body
    yaml = body.startswith("---") or _YAML_KEY.match(body)
    for number, offset, raw in _lines(text):
        line = raw.lstrip()
        if match := _NODE.match(line):
            parent = re.search(r' parent="([^"]+)"', line)
            name = f"{parent[1]}/{match[1]}" if parent else match[1]
            if node_type := re.search(r' type="([^"]+)"', line):
                name += f" ({node_type[1]})"
            kind = "Godot 节点"
        elif match := _DECLARATION.match(line) or _EXPORT.match(line):
            kind, name = "代码符号", match[1]
        elif xml and (match := _XML_TAG.match(line)):
            kind, name = "XML 行首标签", match[1]
        elif yaml and (match := _YAML_KEY.match(raw)):
            kind, name = "YAML 顶层键线索", match[1]
        elif match := _HEADING.match(line):
            kind, name = "Markdown 标题", match[1]
        else:
            continue
        counts[kind] = counts.get(kind, 0) + 1
        items = samples.setdefault(kind, [])
        if len(items) < MAX_ITEMS:
            items.append(f"L{number} offset={offset} {_short(name)}")
    if samples:
        kind = max(counts, key=counts.get)
        if kind == "YAML 顶层键线索" and counts[kind] < 2:
            return None
        return _index(f"{kind} {counts[kind]}", samples[kind])
    return None


def summarize_output(text: str) -> str:
    """Return a small navigation aid; unsupported or malformed data keeps the ordinary excerpt."""
    if not text or len(text) > MAX_BYTES or re.search(r"[\x00-\x08\x0e-\x1a\x1c-\x1f]", text):
        return ""
    try:
        if len(text.encode("utf-8")) > MAX_BYTES or text.count("\n") + text.count("\r") > 150_000:
            return ""
        text = text.partition("\n\n[运行状态] ")[0]
        first_line = _NUMBERED.match(text)
        body = _NUMBERED.sub("", text).partition("\n…（还有 ")[0] if first_line else text
        body = body.lstrip("\ufeff \t\r\n").removeprefix("错误：").lstrip()
        if body.startswith(("{", "[")) and not body.startswith(("[gd_scene", "[node ", "[ext_resource ")):
            if not _within_json_budget(body):
                return ""
            try:
                result = _json_index(json.loads(body))
            except json.JSONDecodeError:
                result = _diagnostics(_log_entries(text), "日志") if body.startswith("[") else None
        else:
            table = _table(body, continuation=bool(first_line and first_line[1] != "1"))
            result = table or _diagnostics(_log_entries(text), "日志") or _outline(text, body)
        if not result:
            return ""
        result.encode("utf-8")
        return result if len(result) <= MAX_SYNOPSIS else result[:MAX_SYNOPSIS - 1] + "…"
    except (ValueError, RecursionError, csv.Error):
        return ""
