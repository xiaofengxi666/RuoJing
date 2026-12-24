"""Preview or update explicit imports of the former ruojing.world_* modules."""
import argparse
import ast
import difflib
import io
from pathlib import Path
import sys
import tokenize


MOVED = frozenset({
    "bindings", "design", "dsl_prediction", "evidence", "experiments", "forward", "gate_history",
    "godot", "hints", "model", "prediction", "rules", "source", "state", "steering",
})
MODULES = {"ruojing.world_" + name: "ruojing.world." + name for name in MOVED}
MEMBERS = {"world_" + name: name for name in MOVED}


def migrate(source: str) -> str:
    # AST positions count UTF-8 bytes, including when the original file uses a different encoding.
    tree = ast.parse(source)
    raw = source.encode("utf-8")
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    edits = {}

    def replace(node, old: str, new: str):
        start = starts[node.lineno - 1] + node.col_offset
        end = start + len(old)
        if raw[start:end] != old.encode():
            raise ValueError(f"第 {node.lineno} 行含特殊排版，请手动迁移")
        edits[start, end] = new.encode()

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level:
            module = node.module or ""
            if module in MODULES:
                replace(node, "from " + module, "from " + MODULES[module])
            elif module == "ruojing" and any(a.name in MEMBERS for a in node.names):
                if not all(a.name in MEMBERS for a in node.names):
                    raise ValueError(f"第 {node.lineno} 行混合了其他导入，请先将 world_* 导入拆成单独一行")
                replace(node, "from ruojing", "from ruojing.world")
                for alias in node.names:
                    replace(alias, alias.name, MEMBERS[alias.name] + ("" if alias.asname else " as " + alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in MODULES:
                    replace(alias, alias.name, MODULES[alias.name])
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "ruojing" and node.attr in MEMBERS):
            old = "ruojing." + node.attr
            replace(node, old, MODULES[old])

    for (start, end), replacement in sorted(edits.items(), reverse=True):
        raw = raw[:start] + replacement + raw[end:]
    revised = raw.decode("utf-8")
    ast.parse(revised)
    return revised


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scripts", type=Path, nargs="+", help="要迁移的 Python 源文件")
    parser.add_argument("--write", action="store_true", help="写回文件，默认只展示差异")
    args = parser.parse_args(argv)
    pending = {}
    try:
        for path in args.scripts:
            if path.suffix.lower() not in {".py", ".pyw", ".pyi"} or path.is_symlink() or not path.is_file():
                raise ValueError("请提供普通 Python 文件")
            raw = path.read_bytes()
            encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
            before = raw.decode(encoding)
            after = migrate(before)
            if before != after:
                pending[path] = raw, after.encode(encoding)
                sys.stdout.writelines(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                          fromfile=str(path), tofile=str(path)))
        if args.write:
            for path, (before, revised) in pending.items():
                if path.read_bytes() != before:
                    raise ValueError("文件已变化，请重新检查")
                path.write_bytes(revised)
    except (OSError, SyntaxError, ValueError) as error:
        print(f"{path} — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
