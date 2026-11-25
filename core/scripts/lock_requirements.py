"""Generate the hashed CPython 3.12 runtime and test requirements used by CI and packaging."""
import argparse
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path


CORE = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report stale locks without writing them")
    mode.add_argument("--upgrade", action="store_true", help="allow updates to previously pinned versions")
    args = parser.parse_args()
    project = tomllib.loads((CORE / "pyproject.toml").read_text("utf-8"))["project"]
    dev = "\n".join(project["optional-dependencies"]["dev"]) + "\n"

    with tempfile.TemporaryDirectory() as directory:
        runtime = Path(directory) / "requirements.lock"
        tests = Path(directory) / "requirements-test.lock"
        for target, sources, stdin in (
            (runtime, ["requirements.txt", "pyproject.toml"], None),
            (tests, ["-", "--constraint", str(runtime)], dev),
        ):
            existing = CORE / target.name
            if existing.is_file() and not args.upgrade:
                shutil.copyfile(existing, target)  # uv prefers the versions in its existing output.
            subprocess.run(
                ["uv", "pip", "compile", *sources, "--universal", "--python-version", "3.12",
                 "--only-binary", ":all:", "--generate-hashes", "--no-annotate", "--quiet",
                 "--custom-compile-command", "python scripts/lock_requirements.py",
                 "--output-file", str(target)],
                cwd=CORE, input=stdin, text=True, check=True,
            )

        for target in (runtime, tests):
            existing = CORE / target.name
            resolved = target.read_text("utf-8")
            if existing.is_file() and existing.read_text("utf-8") == resolved:
                continue
            if args.check:
                parser.exit(1, f"{target.name} is stale. Run python scripts/lock_requirements.py from core.\n")
            existing.write_text(resolved, encoding="utf-8", newline="\n")
            print(f"Updated {target.name}")


if __name__ == "__main__":
    main()
