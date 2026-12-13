"""Project-memory scope of user steering. The run itself keeps the full message."""
import re
from typing import Literal

SteeringMemoryScope = Literal["auto", "run", "project"]

# Only recognize explicit scope at a clause boundary. Unmarked requirements keep
# their existing project scope. A marker applies until the next explicit marker.
_SCOPE = re.compile(
    r"(?:^|(?<=[，,。.!！?？；;：:\n]))[^\S\n]*(?:请)?"
    r"(?:(?P<run>(?:仅|只)(?:适用于|限于|限在|用在|用于|针对|限|在)?(?:本轮|这轮|这一轮|本次|这次|这一次|本回合)"
    r"|(?:本轮|这轮|本次|这次)(?:仅|只)(?!要)|(?:仅|只)此(?:一次|一轮)"
    r"|(?:only (?:for |in )?this (?:run|session)|(?:for )?this (?:run|session) only)\b)"
    r"|(?P<project>整个项目(?:中|内)?|全项目|本项目|项目长期|(?:以后|今后|后续)(?:都|始终)"
    r"|(?:project[- ]wide|for the (?:whole|entire) project)\b))", re.IGNORECASE)


def project_text_spans(text: str) -> list[tuple[int, int]]:
    """Ranges in an automatic-scope message that may carry over to later runs."""
    spans = []
    start = 0
    for marker in _SCOPE.finditer(text):
        if marker["run"] and start is not None:
            if start < marker.start():
                spans.append((start, marker.start()))
            start = None
        elif marker["project"] and start is None:
            start = marker.start()
    if start is not None:
        spans.append((start, len(text)))
    return spans


def project_steering_text(item: dict) -> str | None:
    """None excludes the whole entry, including its attachments, from future prompts."""
    scope = item.get("memory_scope", "auto")
    text = item.get("text", "")
    if scope == "project":
        return text
    if scope != "auto":
        return None
    spans = project_text_spans(text)
    return "".join(text[start:end] for start, end in spans) if spans else None
