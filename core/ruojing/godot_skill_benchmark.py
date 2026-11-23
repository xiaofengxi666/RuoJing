"""Frozen input tasks for independent Godot skill evaluation in isolated projects."""
import hashlib
import json
import tempfile
from pathlib import Path

from .benchmark_data import benchmark_directory
from .engines.base import error_lines, run_process
from .engines.godot import BENIGN

SUITE = benchmark_directory() / "godot-v1.json"
SOURCE = SUITE.parent / "godot-input/main.gd"
ORACLE = Path(__file__).parent / "engines/scripts/godot_skill_oracle.gd"


def suite():
    manifest = SUITE.read_bytes()
    spec = json.loads(manifest)
    digest = hashlib.sha256()
    digest.update(manifest)
    for key, path in (("seed_source", SOURCE), ("oracle_source", ORACLE)):
        content = path.read_bytes()
        digest.update(content)
        spec[key] = content.decode("utf-8")
    digest.update(Path(__file__).read_bytes())
    spec["sha256"] = digest.hexdigest()
    return spec


def seed(root, variant, source=None):
    source = (SOURCE.read_text("utf-8") if source is None else source).replace("\r\n", "\n")
    if variant == "restart":
        source = source.replace("\t\tplayer.position.x = 0\n", "")
    elif variant == "finish":
        source = source.replace('if status.text != "PLAY":', 'if status.text == "PAUSED":')
    elif variant == "pause":
        start = source.index("\tif event.keycode == KEY_P")
        source = source[:start] + source[source.index("\tif status.text", start):]
    elif variant != "control":
        raise ValueError("未知的 Godot 评测初始状态")
    (root / "scripts/main.gd").write_text(source, encoding="utf-8")


async def evaluate(executable, root, output, case, oracle_source=None):
    output.mkdir(parents=True, exist_ok=True)
    plan = (output / "input.json").resolve()
    observations = (output / "observations.json").resolve()
    oracle = ORACLE
    if oracle_source is not None:
        oracle = (output / "oracle.gd").resolve()
        oracle.write_bytes(oracle_source.encode("utf-8"))
    # The engine receives only input and observation coordinates. Expected values stay in the host.
    plan.write_text(json.dumps([step[:4] for step in case["steps"]]), encoding="utf-8")
    checks = {step[0]: False for step in case["steps"]}
    args = [executable, "--headless", "--path", str(root.resolve())]
    with tempfile.TemporaryDirectory(prefix="rjsg-") as profile:
        env = dict(APPDATA=profile, LOCALAPPDATA=profile, HOME=profile, XDG_DATA_HOME=profile,
                   XDG_CONFIG_HOME=profile, XDG_CACHE_HOME=profile)
        import_code, log = await run_process([*args, "--import"], timeout=60, env=env)
        runtime_ok = import_code == 0 and not any(not BENIGN.search(s) for s in error_lines(log))
        if runtime_ok:
            code, runtime_log = await run_process([*args, "--fixed-fps", "60", "--script", str(oracle),
                "--quit-after", "1500", "--", str(plan), str(observations)], timeout=30, env=env)
            log += "\n" + runtime_log
            runtime_ok = code == 0 and not any(not BENIGN.search(s) for s in error_lines(runtime_log))
    (output / "godot.log").write_text(log, encoding="utf-8")
    rows = []
    if observations.is_file():
        try:
            rows = json.loads(observations.read_text("utf-8"))
        except (ValueError, UnicodeError):
            pass
    if (isinstance(rows, list) and len(rows) == len(checks)
            and all(isinstance(row, dict) and row.get("label") == step[0] and "actual" in row
                    for row, step in zip(rows, case["steps"]))):
        for row, step in zip(rows, case["steps"]):
            actual = row["actual"]
            checks[step[0]] = not isinstance(actual, bool) and actual == step[4]
    else:
        runtime_ok = False
    checks["runtime"] = runtime_ok
    return dict(passed=all(checks.values()), checks=checks, observations=rows)
