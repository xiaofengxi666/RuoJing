"""Model-facing references for source lines already present in the same read-only batch."""
import re
from pathlib import Path


NUMBERED_LINE = re.compile(r" *([0-9]+)\| ")


def source_span(root, file_key, revision, start, end):
    """Use the same resolved file identity as edit_file, stored relative to the project."""
    return dict(path=Path(file_key).relative_to(root.resolve()).as_posix(), revision=revision, start=start, end=end)


def _reference_lines(body, read_lines):
    lines = body.split("\n")
    result = []
    index = 0
    while index < len(lines):
        matches = []
        while index < len(lines) and lines[index] in read_lines:
            matches.append(lines[index])
            index += 1
        if matches:
            first, last = (NUMBERED_LINE.match(line)[1] for line in (matches[0], matches[-1]))
            reference = f"（第 {first}–{last} 行见同轮 read_file）" if first != last else f"（第 {first} 行见同轮 read_file）"
            original = "\n".join(matches)
            result.append(reference if len(reference) < len(original) else original)
        if index < len(lines):
            result.append(lines[index])
            index += 1
    return "\n".join(result)


def batch_model_texts(calls, outputs):
    """Keep every tool response and its id. Original ToolOutputs are used for journaling/replay."""
    texts = [output.text for _, output in outputs]
    reads = {}
    for call, (ok, output) in zip(calls, outputs):
        if call.name == "read_file" and ok:
            for span in output.source_spans:
                body = output.text[span["start"]:span["end"]]
                covered = reads.setdefault((span["path"], span["revision"]), set())
                covered.update(line for line in body.split("\n") if NUMBERED_LINE.match(line))
    if reads:
        for index, (ok, output) in enumerate(outputs):
            if ok:
                continue
            for span in reversed(output.source_spans):
                covered = reads.get((span["path"], span["revision"]))
                if covered:
                    start, end = span["start"], span["end"]
                    text = texts[index]
                    texts[index] = text[:start] + _reference_lines(text[start:end], covered) + text[end:]
    return texts
