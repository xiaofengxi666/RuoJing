"""Build and boot a generated DSL UE project with the installed Unreal toolchain.

Run in core/: python -B scripts/verify_dsl_unreal.py --project <.uproject|directory>
--out <evidence directory> [--editor <UnrealEditor-Cmd.exe>] [--skip-build].
The smoke uses NullRHI: it verifies gameplay startup, ticking and clean exit,
including runtime ensures that UE may report despite returning exit code zero.
It does not verify rendering or compare logic traces.
"""
import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.engines.base import run_process
from ruojing.engines.unreal import UnrealEngine


async def verify(args):
    project = args.project.resolve()
    if project.is_dir():
        projects = list(project.glob("*.uproject"))
        if len(projects) != 1:
            raise ValueError("project directory must contain exactly one .uproject")
        project = projects[0]
    if not project.is_file() or project.suffix != ".uproject":
        raise ValueError(f"not a UE project: {project}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    engine = UnrealEngine({"engines.unreal_path": args.editor or ""})
    report = {"project": str(project), "editor": engine.executable(), "passed": False,
              "build": {"performed": False}, "smoke": {"performed": False}}
    try:
        if not engine.executable():
            raise RuntimeError(engine.availability()[1])
        if not args.skip_build:
            result = await engine.validate(project.parent)
            (out / "build.log").write_text(result.log, encoding="utf-8")
            report["build"] = {"performed": True, "ok": result.ok}
            if not result.ok:
                raise RuntimeError("UE build failed; see build.log")
        log_path = out / "smoke.log"
        # A previous log must never count as evidence of a new successful launch.
        log_path.write_text("", encoding="utf-8")
        code, stdout = await run_process([
            engine.executable(), str(project), "/Engine/Maps/Entry", "-game",
            "-unattended", "-nullrhi", "-nosound", "-nosplash", "-rj-smoke",
            f"-abslog={log_path}",
        ], timeout=180)
        (out / "stdout.log").write_text(stdout, encoding="utf-8")
        log = log_path.read_text(encoding="utf-8", errors="replace")
        errors = [line for line in log.splitlines()
                  if re.search(r": (?:Error|Fatal):|Ensure condition failed|Assertion failed", line)]
        markers = {"booted": "[rj] boot ok:" in log, "ticked": "[rj] smoke ok:" in log,
                   "exited": "LogExit: Exiting." in log}
        report["smoke"] = {"performed": True, "exit_code": code, **markers, "errors": errors}
        report["passed"] = code == 0 and all(markers.values()) and not errors
    except Exception as exc:
        report["error"] = str(exc)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--editor", help="installed UnrealEditor-Cmd executable")
    parser.add_argument("--skip-build", action="store_true", help="only boot an already compiled project")
    return asyncio.run(verify(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
