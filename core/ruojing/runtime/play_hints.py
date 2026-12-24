"""Bounded static hints for the first Web playtest. No source is run or treated as evidence."""
import re
from itertools import islice
from typing import NamedTuple


_BUTTON = re.compile(r"""<button\b[^>]{0,300}?\s+id\s*=\s*["']([A-Za-z_][A-Za-z0-9_-]{0,39})["']""", re.I | re.ASCII)
_MAIN_SCRIPT = re.compile(r"""<script\b[^>]{0,300}?\s+src\s*=\s*["'](?:\./)?src/main\.js["']""", re.I | re.ASCII)
_HTML_COMMENT = re.compile(r"<!--[\s\S]*?(?:-->|\Z)")
_KEY = re.compile(r"""["'](Space|Enter|Escape|Arrow(?:Left|Right|Up|Down)|Key[A-Z]|Digit\d)["']"""
                  r"""|\b(Key[A-Z]|Digit\d|Enter|Space)\s*:|===?\s*["']([a-zA-Z0-9 ])["']""", re.ASCII)
_PHASE = re.compile(r"""\bphase["']?\s*(?:[!=]={0,2}|:)\s*["']([a-zA-Z_][\w-]{0,23})["']""", re.ASCII)
_NAME = r"[A-Za-z_$][A-Za-z0-9_$]{0,63}"
_DECL = re.compile(rf"\b(?:function\s+({_NAME})\s*\(|(?:const|let|var)\s+({_NAME})\s*=\s*(?!=))")
_FUNCTION = re.compile(rf"(?:function(?:\s+{_NAME})?\s*\([^()]{{0,160}}\)|(?:\([^()]{{0,160}}\)|{_NAME})\s*=>)\s*")
_EVENT = re.compile(rf"(?:function(?:\s+{_NAME})?\s*)?\(\s*({_NAME})\s*\)|({_NAME})\s*=>")
_LOOKUP = re.compile(rf"(?<![\w$.])({_NAME})\s*\[\s*({_NAME})\s*\.\s*code\s*\]")
_LOWER_KEY = re.compile(rf"\bconst\s+({_NAME})\s*=\s*({_NAME})\s*\.\s*key\s*\.\s*toLowerCase\(\)")
_MAP_ENTRY = re.compile(
    r"""\s*(["']?)(Space|Enter|Escape|Arrow(?:Left|Right|Up|Down)|Key[A-Z]|Digit[0-9])\1\s*:\s*"""
    r"""(["'])([A-Za-z_][A-Za-z0-9_-]{0,39})\3\s*""")
_HANDLER = re.compile(r"""\baddEventListener\s*\(\s*["']keydown["']\s*,\s*|\bonkeydown\s*=(?!=)\s*""")
_INSPECT = re.compile(r"\b__ruojingInspect\s*=(?!=)\s*")
_BOOT = re.compile(r"\bbootstrapGame\s*\(\s*\{")
_FIELD = re.compile(r"""\s*["']?([A-Za-z_$][\w$]{0,31})["']?\s*(?=:|$)""", re.ASCII)
_LITERAL = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""")
_PAIRS = {"{": "}", "[": "]", "(": ")"}
_RETURN = re.compile(r"\breturn[ \t]*\(?\s*(?=\{)")
_FUNCTION_LIMIT = 4200


def _scan(text, *, find_return=False):
    """Find balanced members or the first top-level returned object in a function."""
    if not text or text[0] not in _PAIRS:
        return []
    stack, parts, start, pos = [_PAIRS[text[0]]], [], 1, 1
    returned = None
    while pos < len(text):
        if literal := _LITERAL.match(text, pos):
            pos = literal.end()
            continue
        ch = text[pos]
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
        elif ch in ")]}":
            if stack.pop() != ch:
                return []
            if not stack:
                if find_return:
                    return _scan(text[returned:pos]) if returned is not None else []
                return [*parts, text[start:pos]]
        elif len(stack) == 1:
            if ch == ",":
                parts.append(text[start:pos])
                start = pos + 1
            elif find_return and ch == "r" and returned is None and (result := _RETURN.match(text, pos)):
                returned = result.end()
        pos += 1
    return []


def _resolve(source, declarations, value):
    """Resolve one local identifier or inline function. Ambiguous names are skipped."""
    if not _FUNCTION.match(value):
        ref = re.match(_NAME + r"(?=\s*[,;)}]|\s*$)", value)
        start = declarations.get(ref[0]) if ref else None
        if start is None:
            return "", ""
        value = source[start:start + _FUNCTION_LIMIT]
    match = _FUNCTION.match(value)
    return (match[0], value[match.end():]) if match else ("", "")


def _button_map(source, declarations, signature, body, buttons):
    """Only literal keyboard lookups in a registered handler for known button IDs."""
    if not buttons or not (event := _EVENT.match(signature)):
        return
    parameter = event[1] or event[2]
    code = _LITERAL.sub(" ", body)
    for lookup in islice(_LOOKUP.finditer(code), 8):
        start = declarations.get(lookup[1])
        if start is None or lookup[2] != parameter:
            continue
        table = source[start:start + _FUNCTION_LIMIT]
        if not table.startswith("{"):
            continue
        mapping = {}
        for entry in _scan(table):
            if not entry.strip():
                continue
            pair = _MAP_ENTRY.fullmatch(entry)
            if not pair or pair[2] in mapping:
                break  # Computed members or overrides make the lookup ambiguous.
            mapping[pair[2]] = "#" + pair[4]
        else:
            for key, button in mapping.items():
                if button in buttons:
                    yield key, button


def _keys(source, code_only, declarations, buttons, bindings):
    for match in islice(_HANDLER.finditer(code_only), 12):
        value = source[match.end():match.end() + _FUNCTION_LIMIT]
        signature, block = _resolve(source, declarations, value)
        body = ",".join(_scan(block)) if block.startswith("{") else ""
        if event := _EVENT.match(signature):
            # A lower-cased event.key still denotes Enter or an arrow. A quoted
            # word in a label does not establish a keyboard binding.
            lower = _LITERAL.sub(lambda m: m[0] if m[0][1:-1] in {
                "enter", "escape", "arrowup", "arrowdown", "arrowleft", "arrowright"} else " ", body)
            for alias, param in islice(_LOWER_KEY.findall(lower), 4):
                if param != (event[1] or event[2]):
                    continue
                for code in ("Enter", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"):
                    if re.search(rf"""(?<![\w$.]){re.escape(alias)}\s*===?\s*["']{code.lower()}["']""", lower):
                        yield code
        for code, prop, char in _KEY.findall(body):
            if code or prop:
                yield code or prop
            elif char == " ":
                yield "Space"
            elif char.isdigit():
                yield "Digit" + char
            else:
                yield "Key" + char.upper()
        for key, button in _button_map(source, declarations, signature, body, buttons):
            bindings[key] = button if bindings.get(key, button) == button else None
            yield key


def _hooks(source, code_only):
    for match in islice(_INSPECT.finditer(code_only), 8):
        yield source[match.end():match.end() + _FUNCTION_LIMIT]
    for match in islice(_BOOT.finditer(code_only), 8):
        for member in _scan(source[match.end() - 1:match.end() + 8000]):
            if prop := re.match(r"\s*inspect\s*:\s*", member):
                yield member[prop.end():]
            elif member.strip() == "inspect":
                yield "inspect"


def _fields(source, code_only, declarations):
    for value in islice(_hooks(source, code_only), 12):
        _, body = _resolve(source, declarations, value)
        members = _scan(body[1:].lstrip()) if body.startswith("(") else _scan(body, find_return=True)
        for member in members:
            if field := _FIELD.match(member):
                yield field[1]


class Candidates(NamedTuple):
    buttons: list[str]
    keys: list[str]
    fields: list[str]
    phases: list[str]
    bindings: tuple[str, ...] = ()

    def text(self):
        names = ("按钮", "键码", "__ruojingInspect 字段", "phase 值", "按键与按钮候选")
        rows = [label + " " + " ".join(values) for label, values in zip(names, self) if values]
        return "\n源码候选，仅供 play_game 实测，不能作验收结论。\n" + "\n".join(rows) if rows else ""


def candidates(source, *, entry=""):
    """Expose only bounded identifiers. Ignore comments, retain quoted key values and markup."""
    source = _LITERAL.sub(lambda m: " " if m[0].startswith("/") else m[0], source)
    # Do not treat strings describing a listener or hook as actual registrations.
    # Preserve offsets for reading the corresponding function from the source.
    code_only = _LITERAL.sub(lambda m: m[0] if m[0] in ("'keydown'", '"keydown"') else "\0" * len(m[0]), source)
    declarations = {}
    for match in _DECL.finditer(code_only):
        name = match[1] or match[2]
        declarations[name] = None if name in declarations else (match.start() if match[1] else match.end())
    buttons = list(dict.fromkeys("#" + name for name in _BUTTON.findall(_HTML_COMMENT.sub("", source))))[:8]
    targets = set(buttons)
    entry = _HTML_COMMENT.sub("", entry)
    if entry and _MAIN_SCRIPT.search(entry):
        targets.update("#" + match[1] for match in islice(_BUTTON.finditer(entry), 8))
    bindings = {}
    groups = [buttons]
    for values, limit in (
        (_keys(source, code_only, declarations, targets, bindings), 8),
        (_fields(source, code_only, declarations), 12),
        (_PHASE.findall(source), 6),
    ):
        selected = []
        for value in values:
            if value not in selected:
                selected.append(value)
                if len(selected) == limit:
                    break
        groups.append(selected)
    return Candidates(*groups, tuple(f"{key}→{button}" for key, button in bindings.items() if button))


def play_hints(source):
    return candidates(source).text()
