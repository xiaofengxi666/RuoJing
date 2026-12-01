"""Locate time and random sources in the optional standalone rules module."""
import re
from .web_markers import _REGEX_TOKEN

RULE_MODULE = "src/rules.js"
_TOKEN = re.compile(r"""\s+|//[^\r\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[\w$]+|\?\.|.""", re.S)
_TEMPLATE = re.compile(r"(?:\\.|[^\\$`]|\$(?!\{))*(\$\{|`)", re.S)


def inspect_rule_source(source, name=RULE_MODULE):
    tokens = []
    offset, line = 0, 1
    nesting = []
    while offset < len(source):
        if nesting and nesting[-1] == 0:
            match = _TEMPLATE.match(source, offset)
            if not match:
                break
            if match[1] == "${":
                nesting[-1] = 1
            else:
                nesting.pop()
            token = "`"
        else:
            match = _TOKEN.match(source, offset)
            token = match[0]
            if token == "/" and (not tokens or tokens[-1][0] in {
                "=", "(", "[", "{", ",", ":", "!", "?", ";", ">", "return", "throw", "case",
            }):
                regex = _REGEX_TOKEN.match(source, offset)
                if regex:
                    match, token = regex, regex[0]
            elif token == "`":
                nesting.append(0)
            elif nesting and token in {"{", "}"}:
                nesting[-1] += 1 if token == "{" else -1
        if not token.isspace() and not token.startswith(("//", "/*")):
            tokens.append((token, line))
        offset = match.end()
        line += match[0].count("\n")
    errors = []
    members = {"Math": "random", "Date": "now"}
    for index, (token, line) in enumerate(tokens):
        if token not in members:
            continue
        tail = [t[0] for t in tokens[index + 1:index + 6]]
        member = members[token]
        if tail[:1] == ["?."] and tail[1:2] == ["["]:
            tail = tail[1:]
        if (tail[:2] in ([".", member], ["?.", member])
                or tail[:3] in (["[", f"'{member}'", "]"], ["[", f'"{member}"', "]"])):
            errors.append(f"{name}:{line} 规则模块禁止使用 {token}.{member}，请使用传入的种子和逻辑 tick")
    return any(token == "export" for token, _ in tokens), errors
