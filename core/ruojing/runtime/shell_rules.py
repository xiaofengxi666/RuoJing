"""Shell command segmentation, wrapper stripping, and rule matching for host_run_command."""
import ast
import fnmatch
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from ..paths import protected_host_file

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
_DESTRUCTIVE_CMDS = frozenset({
    "remove-item", "clear-content", "del", "erase", "rd", "rmdir",
    "rm", "ri", "unlink", "diskpart", "format-volume", "format",
})
_URL_LAUNCH_CMDS = frozenset({"start-process", "start", "saps"})
_SHELL_C_CMDS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash"})
_SU_CMDS = frozenset({"su"})
_PS_CMDS = frozenset({"powershell", "pwsh"})
_CMD_CMDS = frozenset({"cmd"})
_PRIVILEGE_WRAPPERS = frozenset({"sudo", "doas", "runas"})
_INLINE_SCRIPT_CMDS = frozenset({"python", "python2", "python3", "py", "node", "bun", "deno",
                                 "ruby", "perl", "php", "lua"})


@dataclass(frozen=True)
class CommandSegment:
    raw: str
    tokens: tuple[str, ...]
    normalized: str


@dataclass(frozen=True)
class ParsedCommand:
    segments: tuple[CommandSegment, ...]
    opaque: bool = False


def _strip_exe(name: str) -> str:
    base = os.path.basename(name.strip().strip('"\'')).lower()
    for ext in (".exe", ".com", ".cmd", ".bat", ".ps1"):
        if base.endswith(ext):
            return base[:-len(ext)]
    return base


def _has_opaque_constructs(command: str) -> bool:
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            i += 1
            continue
        if not in_single:
            if ch == "`":
                return True
            if ch == "$" and i + 1 < n and command[i + 1] == "(":
                return True
            if not in_double and ch in ("(", ")", "<", ">"):
                if ch in ("(", ")"):
                    return True
                if i + 1 < n and command[i + 1] == "(":
                    return True
        i += 1
    return in_single or in_double


def _split_top_level(command: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(command)

    def flush():
        seg = "".join(buf).strip()
        if seg:
            parts.append(seg)
        buf.clear()

    while i < n:
        ch = command[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in (";", "\n", "\r"):
                flush()
                i += 1
                continue
            if ch in ("&", "|"):
                flush()
                if i + 1 < n and command[i + 1] == ch:
                    i += 2
                else:
                    i += 1
                continue
        buf.append(ch)
        i += 1
    flush()
    return parts


def _strip_outer_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        return token[1:-1]
    return token


def _tokenize(segment: str) -> tuple[list[str], bool]:
    posix = os.name != "nt"
    try:
        tokens = shlex.split(segment, posix=posix)
        if not posix:
            tokens = [_strip_outer_quotes(tok) for tok in tokens]
        return tokens, False
    except ValueError:
        return segment.split(), True


def _strip_wrappers(tokens: list[str]) -> tuple[list[str], bool]:
    opaque = False
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if _ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        cmd = _strip_exe(tok)
        if cmd == "env":
            idx += 1
            while idx < len(tokens):
                arg = tokens[idx]
                if arg == "--":
                    idx += 1
                    break
                if _ENV_ASSIGN_RE.match(arg):
                    idx += 1
                    continue
                if arg.startswith("-") and len(arg) > 1:
                    if arg == "-S" or arg.startswith("-S") or arg.startswith("--split-string"):
                        opaque = True
                        idx += 1
                        continue
                    opaque = True
                    if arg in ("-u", "-C", "-P", "-a", "--unset", "--chdir"):
                        idx += 2
                        continue
                    idx += 1
                    continue
                break
            continue
        if cmd == "timeout":
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                flag = tokens[idx]
                if flag in ("-k", "-s", "--kill-after", "--signal"):
                    idx += 2
                else:
                    idx += 1
            if idx < len(tokens):
                idx += 1  # duration
            continue
        if cmd == "nice":
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                flag = tokens[idx]
                if flag in ("-n", "--adjustment"):
                    idx += 2
                else:
                    idx += 1
            continue
        if cmd in ("nohup", "command", "builtin", "exec"):
            idx += 1
            while idx < len(tokens) and tokens[idx] == "--":
                idx += 1
            continue
        if cmd in _PRIVILEGE_WRAPPERS:
            opaque = True
            idx += 1
            while idx < len(tokens):
                arg = tokens[idx]
                if arg == "--":
                    idx += 1
                    break
                is_option = arg.startswith("-") or (cmd == "runas" and arg.startswith("/"))
                if not is_option:
                    break
                if arg in {"-u", "--user", "-g", "--group", "-C", "--close-from", "-D", "--chdir",
                           "-h", "--host", "-p", "--prompt", "-R", "--chroot", "-T", "--command-timeout",
                           "-U", "--other-user", "-r", "--role", "-t", "--type", "/user"}:
                    idx += 2
                else:
                    idx += 1
            continue
        break
    return tokens[idx:], opaque


def _extract_nested_script(tokens: list[str]) -> str | None:
    if len(tokens) < 3:
        return None
    cmd = _strip_exe(tokens[0])
    if cmd in _SHELL_C_CMDS:
        for i in range(1, len(tokens) - 1):
            arg = tokens[i]
            if arg == "-c" or (arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]):
                return tokens[i + 1]
    if cmd in _CMD_CMDS:
        for i in range(1, len(tokens) - 1):
            if tokens[i].lower() in ("/c", "/k"):
                return " ".join(tokens[i + 1:])
    if cmd in _PS_CMDS:
        for i in range(1, len(tokens) - 1):
            if tokens[i].lower() in ("-c", "-command", "/c"):
                return " ".join(tokens[i + 1:])
    if cmd in _SU_CMDS:
        for i in range(1, len(tokens) - 1):
            if tokens[i] in ("-c", "--command"):
                return " ".join(tokens[i + 1:])
    return None


def _safe_inline_python(tokens: list[str]) -> bool:
    if _strip_exe(tokens[0]) not in {"python", "python2", "python3", "py"}:
        return False
    script = next((tokens[index + 1] for index, value in enumerate(tokens[:-1]) if value == "-c"), None)
    if script is None:
        return False
    try:
        statements = ast.parse(script, mode="exec").body
    except SyntaxError:
        return False
    if len(statements) == 1:
        statement = statements[0]
        call = statement.value if isinstance(statement, ast.Expr) else None
        return (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "print"
                and len(call.args) == 1 and isinstance(call.args[0], ast.Constant)
                and isinstance(call.args[0].value, str) and not call.keywords)
    if len(statements) == 2 and isinstance(statements[0], ast.Import):
        imported = statements[0].names
        call = statements[1].value if isinstance(statements[1], ast.Expr) else None
        return (len(imported) == 1 and imported[0].name == "time" and imported[0].asname is None
                and isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name) and call.func.value.id == "time"
                and call.func.attr == "sleep" and len(call.args) == 1
                and type(getattr(call.args[0], "value", None)) in {int, float} and not call.keywords)
    return False


def parse_command_segments(command: str, *, _depth: int = 0) -> ParsedCommand:
    opaque = _has_opaque_constructs(command)
    if re.search(r"[%!^$`{}<>]|(?:^|\s)(?:cd|chdir|pushd|set-location)(?:\s|$)", command, re.I):
        opaque = True
    segments: list[CommandSegment] = []
    for raw in _split_top_level(command):
        tokens, tok_opaque = _tokenize(raw)
        if tok_opaque:
            opaque = True
        stripped, wrap_opaque = _strip_wrappers(tokens)
        if wrap_opaque:
            opaque = True
        if not stripped:
            continue
        normalized = " ".join(stripped)
        segments.append(CommandSegment(raw=raw, tokens=tuple(stripped), normalized=normalized))
        nested = _extract_nested_script(stripped)
        if nested and _depth < 6:
            sub = parse_command_segments(nested, _depth=_depth + 1)
            opaque |= sub.opaque or not sub.segments
            segments.extend(sub.segments)
        elif nested or _strip_exe(stripped[0]) in (_PS_CMDS | _CMD_CMDS | _SHELL_C_CMDS | _SU_CMDS
                                                    | _INLINE_SCRIPT_CMDS | _PRIVILEGE_WRAPPERS):
            version_check = len(stripped) == 2 and stripped[1] in {"-V", "--version", "-v"}
            opaque |= not (version_check or _safe_inline_python(stripped))
    return ParsedCommand(segments=tuple(segments), opaque=opaque)


def _segment_matches(segment: CommandSegment, pattern: str) -> bool:
    pat = pattern.strip()
    if not pat:
        return False
    if fnmatch.fnmatchcase(segment.normalized, pat) or fnmatch.fnmatchcase(segment.normalized.lower(), pat.lower()):
        return True
    if segment.tokens:
        head_norm = " ".join((_strip_exe(segment.tokens[0]), *segment.tokens[1:]))
        if fnmatch.fnmatchcase(head_norm, pat) or fnmatch.fnmatchcase(head_norm.lower(), pat.lower()):
            return True
    return False


def command_matches_patterns(command: str, patterns: tuple[str, ...], *, effect: str) -> bool:
    if not patterns:
        return False
    parsed = parse_command_segments(command)
    if not parsed.segments:
        return False
    if effect == "allow":
        if parsed.opaque:
            return False
        return all(any(_segment_matches(seg, pat) for pat in patterns) for seg in parsed.segments)
    return any(_segment_matches(seg, pat) for seg in parsed.segments for pat in patterns)


def _segment_is_high_risk(segment: CommandSegment) -> bool:
    if not segment.tokens:
        return False
    cmd = _strip_exe(segment.tokens[0])
    if cmd in _DESTRUCTIVE_CMDS or cmd.startswith("mkfs"):
        return True
    if cmd == "git" and len(segment.tokens) >= 2:
        sub = segment.tokens[1].lower()
        rest = [t.lower() for t in segment.tokens[2:]]
        if sub == "reset" and "--hard" in rest:
            return True
        if sub == "clean" and any(t.startswith("-") and "f" in t.lstrip("-") for t in rest):
            return True
        if sub == "push" and any(t in ("-f", "--force", "--force-with-lease") or t.startswith("--force=") for t in rest):
            return True
    if cmd in _URL_LAUNCH_CMDS and any(re.search(r"https?://", t, re.I) for t in segment.tokens[1:]):
        return True
    return False


def is_high_risk_command(command: str) -> bool:
    parsed = parse_command_segments(command)
    return parsed.opaque or any(_segment_is_high_risk(seg) for seg in parsed.segments)


def command_paths(command: str, cwd: Path):
    """Literal operands and redirection targets. Dynamic shell syntax takes the ask path."""
    for segment in parse_command_segments(command).segments:
        tokens = list(segment.tokens[1:])
        # A redirection can be attached to a word or to its quoted target.
        tokens.extend(match.group(1) for match in re.finditer(r"""[<>]+\s*("[^"]*"|'[^']*'|[^\s;&|<>]+)""", segment.raw))
        for token in tokens:
            operand = token.split("=", 1)[-1].strip("'\"")
            if not operand or operand.startswith("-") or "://" in operand:
                continue
            operand = re.sub(r"\$env:(\w+)|%(\w+)%", lambda m: os.getenv(m[1] or m[2], m[0]), operand, flags=re.I)
            yield cwd / Path(os.path.expandvars(operand)).expanduser()


def command_touches_protected_file(command: str, cwd: Path, *stores: Path) -> bool:
    return any(protected_host_file(path, *stores) for path in command_paths(command, cwd))
