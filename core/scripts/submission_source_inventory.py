"""Read-only source inventory for the submission disclosure (Python stdlib only).

Run from the repository root:
    python core/scripts/submission_source_inventory.py --output docs/evidence/submission-source-inventory.json
Counts nonblank physical lines, including comments. This is not an originality
assessment, a verbatim-copy detector, or an installer-size measurement.
"""
import argparse
import ast
from collections import Counter
import hashlib
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOTS = ("core/ruojing", "web/src", "desktop/src-tauri/src", "integrations")
EXTENSIONS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".html", ".css",
    ".c", ".cpp", ".h", ".hpp", ".gd", ".glsl", ".shader", ".lua", ".vue",
}
EXCLUDED_DIRS = {
    "node_modules", "__pycache__", "dist", "build", "tmp", "tests", "test", "fixtures", "__tests__",
}
RUOLING_FILES = {
    "core/ruojing/modeling/spec.py", "core/ruojing/modeling/blender_worker.py",
}
OPENCODE_FUNCTIONS = {"_dominant_ending", "_align_lines", "_with_region_endings"}


def records():
    for source in SOURCE_ROOTS:
        for directory, dirs, names in os.walk(ROOT / source):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in EXCLUDED_DIRS
                             and not (Path(directory) / d).is_symlink())
            for name in sorted(names):
                path = Path(directory) / name
                if name.startswith(".") or path.suffix not in EXTENSIONS or path.is_symlink():
                    continue
                yield describe(path)


def describe(path):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "nonblank_lines": sum(bool(line.strip()) for line in text.splitlines()),
    }


def build_inventory():
    files = sorted(records(), key=lambda item: item["path"])
    groups = Counter()
    adapted_functions = []
    for item in files:
        relative, count = item["path"], item["nonblank_lines"]
        if relative.startswith("core/ruojing/engines/vendor/three/"):
            allocations = {"three_vendored": count}
        elif relative.startswith("integrations/dsh-blender-plugin/"):
            allocations = {"dsh_blender_plugin_including_local_changes": count}
        elif relative.startswith("integrations/mcp-for-blender/"):
            allocations = {"mcp_for_blender_including_local_changes": count}
        elif relative in RUOLING_FILES:
            allocations = {"ruoling_adapted_file_scope": count}
        elif relative == "core/ruojing/tools/builtin.py":
            source = (ROOT / relative).read_text(encoding="utf-8-sig")
            lines = source.splitlines()
            for node in ast.parse(source).body:
                if isinstance(node, ast.FunctionDef) and node.name in OPENCODE_FUNCTIONS:
                    adapted_functions.append({
                        "name": node.name, "start_line": node.lineno, "end_line": node.end_lineno,
                        "nonblank_lines": sum(bool(line.strip()) for line in lines[node.lineno - 1:node.end_lineno]),
                    })
            if {item["name"] for item in adapted_functions} != OPENCODE_FUNCTIONS:
                raise ValueError("The attributed opencode functions have changed; review the inventory scope.")
            ported = sum(fn["nonblank_lines"] for fn in adapted_functions)
            allocations = {"opencode_adapted_function_scope": ported, "other_application_code": count - ported}
        else:
            allocations = {"other_application_code": count}
        item["allocations"] = allocations
        groups.update(allocations)
    total = sum(item["nonblank_lines"] for item in files)
    assert total == sum(groups.values())
    skills_root = ROOT / "core/ruojing/skillpacks/awesome_gamedev"
    pack = json.loads((skills_root / "pack.json").read_text(encoding="utf-8"))
    resources = sorted((describe(p) for p in (skills_root / "skills").rglob("*") if p.is_file()),
                       key=lambda item: item["path"])
    digest_input = "".join(f"{item['path']}\t{item['sha256']}\n" for item in [*files, *resources])
    return {
        "schema_version": 1,
        "metric": "nonblank physical lines, including comments; attributed file/function scope, not exact copied lines",
        "roots": list(SOURCE_ROOTS),
        "extensions": sorted(EXTENSIONS),
        "excluded_directories": sorted(EXCLUDED_DIRS),
        "also_excluded": "hidden paths, symlinks; files outside roots and extensions; installed dependency packages",
        "included_vendor_builds": "core/ruojing/engines/vendor/three/*.js and its selected addons",
        "manifest_sha256": hashlib.sha256(digest_input.encode("utf-8")).hexdigest(),
        "code_file_count": len(files),
        "code_nonblank_lines": total,
        "groups": {key: {"nonblank_lines": value, "percent": round(100 * value / total, 4)}
                   for key, value in sorted(groups.items())},
        "opencode_function_scope": adapted_functions,
        "skill_resources": {
            "upstream": pack["homepage"], "skill_count": len(pack["skills"]),
            "local_pack_metadata_version": pack["version"], "file_count": len(resources),
            "nonblank_lines": sum(item["nonblank_lines"] for item in resources),
            "included_in_code_denominator": False, "files": resources,
        },
        "files": files,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write JSON evidence to this path; otherwise print to stdout")
    args = parser.parse_args()
    payload = json.dumps(build_inventory(), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")
