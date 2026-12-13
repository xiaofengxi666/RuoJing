"""Locate the keyboard handlers exercised by a failed Chromium playtest step."""
import re
from urllib.parse import unquote, urlsplit

from .code_view import source_declarations
from .preview import ordinary_file


_FRAME = re.compile(r"^\s*at (?:(.+?) \()?(https?://[^\s()]+):(\d+):(\d+)\)?$")


def key_sources(root, origin, registrations, definitions):
    if not isinstance(registrations, list):
        return []
    located = []
    for row in registrations[:32]:
        if (not isinstance(row, dict) or row.get("type") not in ("keydown", "keyup")
                or not isinstance(row.get("code"), str)):
            continue
        frames = []
        for line in str(row.get("stack", ""))[:4096].splitlines():
            match = _FRAME.fullmatch(line)
            if not match or not match[2].startswith(origin + "/"):
                continue
            path = unquote(urlsplit(match[2]).path).lstrip("/")
            try:
                source = ordinary_file(root, path)
            except (ValueError, OSError):
                continue
            frame = dict(path=path, line=int(match[3]), column=int(match[4]))
            if name := match[1]:
                symbol = name.rsplit(".", 1)[-1]
                frame["symbol"] = symbol
                if path not in definitions:
                    code, hits = source_declarations(source)
                    definitions[path] = [(label, code.count("\n", 0, offset) + 1) for offset, label in hits]
                matches = [n for label, n in definitions[path] if label == symbol and n <= frame["line"]]
                if len(matches) == 1:
                    frame["definition_line"] = matches[0]
            frames.append(frame)
            if len(frames) == 4:
                break
        if frames:
            item = dict(event=row["type"], key=row["code"], registration=frames[0], callers=frames[1:])
            if item not in located:
                located.append(item)
        if len(located) == 6:
            break
    return located
