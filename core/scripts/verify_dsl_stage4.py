"""Verify DSL Cocos and Unreal exports with Windows editors, or generate source-only ZIPs."""
import argparse
import asyncio
import hashlib
import json
import shutil
import sys
import wave
import zipfile
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
ROOT = CORE.parent
sys.path.insert(0, str(CORE))

from ruojing.engines.base import run_process
from ruojing.engines.dsl import DslEngine


def make_fixture(game: Path, dimension: str) -> Path:
    assets = game / "assets"
    assets.mkdir(parents=True)
    shutil.copyfile(ROOT / f"dsl/test-data/trace-{dimension}.rj", game / "main.rj")
    audio = assets / "silence.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(4410))
    return audio


def check_archive(game: Path, target: str, audio: Path) -> dict:
    archive = game / "build" / f"{target}.zip"
    asset_dir = "assets/resources" if target == "cocos" else "Content/Imported"
    excluded = {"binaries", "intermediate", "library", "temp", "build", "deriveddatacache"}
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        asset = f"{asset_dir}/{audio.name}"
        return {
            "path": str(archive),
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "files": len(names),
            "asset_preserved": asset in names and zipped.read(asset) == audio.read_bytes(),
            "readme_included": "README.md" in names,
            "no_cache": not any(name.split("/", 1)[0].lower() in excluded for name in names),
        }


async def verify_case(engine: DslEngine, game: Path, audio: Path, target: str, editor: Path | None) -> dict:
    evidence = game.parent / f"{game.name}-{target}"
    evidence.mkdir()
    row = {"case": game.name, "target": target, "passed": False}
    try:
        print(f"{game.name} {target}: exporting", flush=True)
        result = await engine.export(game, target)
        (evidence / "export.log").write_text(result.log, encoding="utf-8")
        row["export"] = result.public()
        expected = "build_passed" if editor else "generated_unverified"
        if not result.ok or result.details.get("verification") != expected:
            raise RuntimeError(f"Expected {expected}; see export.log")
        row["archive"] = archive = check_archive(game, target, audio)
        if not all(archive[key] for key in ("asset_preserved", "readme_included", "no_cache")):
            raise RuntimeError("Export ZIP failed integrity checks")

        if editor:
            print(f"{game.name} {target}: running built project", flush=True)
            if target == "cocos":
                command = ["node", str(CORE / "scripts/verify_dsl_cocos.mjs"), "--project", str(game),
                           "--build", str(game / "export/cocos/build/web-desktop"), "--out", str(evidence)]
            else:
                command = [sys.executable, "-X", "utf8", "-B", str(CORE / "scripts/verify_dsl_unreal.py"),
                           "--project", str(game / "export/unreal"), "--editor", str(editor),
                           "--out", str(evidence), "--skip-build"]
            code, log = await run_process(command, cwd=ROOT, timeout=300)
            (evidence / "verify.log").write_text(log, encoding="utf-8")
            runtime_report = evidence / "report.json"
            row["runtime"] = runtime = json.loads(runtime_report.read_text("utf-8")) if runtime_report.is_file() else None
            if code != 0 or not isinstance(runtime, dict) or runtime.get("passed") is not True:
                raise RuntimeError("Runtime verification failed; see verify.log and runtime report")
        row["passed"] = True
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        row["error"] = str(error)
    print(f"{game.name} {target}: {'passed' if row['passed'] else row['error']}", flush=True)
    return row


async def verify(args: argparse.Namespace) -> int:
    output = args.output.resolve()
    engine = DslEngine({key: str(value.resolve()) for key, value in (
        ("engines.cocos_creator_path", args.cocos_path), ("engines.unreal_path", args.unreal_path)) if value})
    if args.without_editors:
        engine._cocos.executable = lambda: None
        engine._unreal.executable = lambda: None
    editors = {"cocos": engine._cocos.executable(), "unreal": engine._unreal.executable()}
    if not args.without_editors and not all(editors.values()):
        print("未找到编辑器：" + ", ".join(target for target, editor in editors.items() if not editor)
              + "；请指定编辑器路径，或使用 --without-editors 仅验证源码包。", file=sys.stderr)
        return 2
    output.mkdir(parents=True, exist_ok=False)
    report = {"mode": "source_only" if args.without_editors else "native", "editors": editors, "passed": False, "cases": []}
    report_path = output / "report.json"
    for dimension in ("2d", "3d"):
        game = output / dimension
        audio = make_fixture(game, dimension)
        for target, editor in editors.items():
            report["cases"].append(await verify_case(engine, game, audio, target, Path(editor) if editor else None))
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["passed"] = all(case["passed"] for case in report["cases"])
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report_path)
    return 0 if report["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory for projects, ZIPs and evidence")
    parser.add_argument("--cocos-path", type=Path, help="installed CocosCreator.exe")
    parser.add_argument("--unreal-path", type=Path, help="installed UnrealEditor-Cmd.exe")
    parser.add_argument("--without-editors", action="store_true", help="verify only source export and ZIP integrity")
    args = parser.parse_args()
    if args.without_editors:
        if args.cocos_path or args.unreal_path:
            parser.error("--without-editors cannot be combined with editor paths")
    else:
        for flag, executable in (("--cocos-path", args.cocos_path), ("--unreal-path", args.unreal_path)):
            if executable and not executable.is_file():
                parser.error(f"{flag} must point to an installed editor executable")
    if args.output.exists():
        parser.error(f"Use a new output directory to preserve earlier evidence: {args.output}")
    return asyncio.run(verify(args))


if __name__ == "__main__":
    raise SystemExit(main())
