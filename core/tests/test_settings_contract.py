"""Backend settings defaults must survive the browser's real backup parser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ruojing.config import DEFAULTS, validate_settings


def test_backend_defaults_round_trip_through_web_settings():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Settings contract verification requires Node.js 22.6+ (CI uses Node.js 24)")
    script = """
import { readFileSync } from 'node:fs';
import { makeSettingsBackup, readSettingsBackup } from './src/components/settings/settings-transfer.ts';
const defaults = JSON.parse(readFileSync(0, 'utf8'));
const backup = JSON.stringify(makeSettingsBackup(defaults));
const { next } = readSettingsBackup(backup, defaults);
process.stdout.write(JSON.stringify(next));
"""
    completed = subprocess.run([node, "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=Path(__file__).resolve().parents[2] / "web", input=json.dumps(DEFAULTS),
        capture_output=True, encoding="utf-8", timeout=30)
    assert completed.returncode == 0, completed.stderr
    restored = json.loads(completed.stdout)
    assert restored == DEFAULTS
    assert validate_settings(restored) == DEFAULTS
