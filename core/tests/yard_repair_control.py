"""Handwritten positive control, outside the maker's project and frozen runtime."""
from pathlib import Path


def reference_edits(source):
    helper = Path(__file__).parent / "fixtures/yard_repair/solvable.js"
    start = source.index("function deadlockedCrate(")
    stop = source.index("\n\nmount({", start)
    return [dict(old=source[start:stop], new=helper.read_text("utf8").strip()),
            dict(old="crates.some(deadlockedCrate)", new="pushing && !canFinish(position, crates)"),
            dict(old="木箱卡在墙角。", new="盐箱已卡死，无法全部送达。")]


def reference_source(source):
    for edit in reference_edits(source):
        if source.count(edit["old"]) != 1:
            raise ValueError("Unexpected starter revision")
        source = source.replace(edit["old"], edit["new"])
    return source
