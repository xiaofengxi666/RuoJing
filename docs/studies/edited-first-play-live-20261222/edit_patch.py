"""Apply only the edited-first-play fix to a copy of the round-eight frozen draft_context."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / ".validation/f22c/after/core/ruojing"
FILE = "runtime/draft_context.py"


def sub(text, old, new):
    assert text.count(old) == 1, old[:80]
    return text.replace(old, new)


def patched():
    text = (FROZEN / FILE).read_text("utf8")
    text = sub(text, "def _read_before_play(messages, latest, reads, sources, checks, ctx):", '''def _complete_page(args, raw):
    """A whole file shown at once in canonical numbered form, with no continuation or archive."""
    if args.get("source", "game") != "game" or args.get("offset", 0) != 0:
        return False
    lines = raw.split("\\n")
    return all(line.startswith(f"{n:>5}| ") for n, line in enumerate(lines, 1))


def _read_before_play(messages, latest, reads, sources, checks, ctx):''')
    text = sub(text, "    checks, folded, hints = set(), [], {}", "    checks, sides, folded, hints = set(), set(), [], {}")
    text = sub(text, '''        if (name not in {"read_file", "write_file"} or not (args := _file_args(arguments))
                or args.get("source", "game") != "game"):
            continue
        if name == "read_file":
            if len(raw) >= 400:
                reads.append((index, msg, raw, args))
            continue''', '''        if (name not in {"read_file", "write_file", "edit_file"} or not (args := _file_args(arguments))
                or args.get("source", "game") != "game"):
            continue
        if name == "edit_file":
            path = args["path"]
            # Replay only exact, unambiguous edits on a visible full write.
            # _verified_sources still requires the result to match the current file.
            if path in candidates and (body := _literal_edit(candidates[path], args)) is not None:
                candidates[path] = body
            else:
                candidates.pop(path, None)
            continue
        if name == "read_file":
            if focus and args["path"] not in {"index.html", "src/main.js"} and _complete_page(args, raw):
                # A complete page of another file (style.css) leaves nothing
                # unread. It may accompany the first play, and still folds as before.
                sides.add(index)
            if len(raw) >= 400:
                reads.append((index, msg, raw, args))
            continue''')
    text = sub(text, "and _read_before_play(messages, latest, reads, sources, checks, ctx))",
               "and _read_before_play(messages, latest, reads, sources, checks | sides, ctx))")
    compile(text, FILE, "exec")
    return {FILE: text}


if __name__ == "__main__":
    out = Path(sys.argv[1])
    for f, text in patched().items():
        (out / f).parent.mkdir(parents=True, exist_ok=True)
        (out / f).write_text(text, "utf8", newline="")
    print("ok")
