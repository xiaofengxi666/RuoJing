"""Backend settings defaults must survive the browser's real backup parser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ruojing.agent_features import REMOVED_AGENT_KEYS
from ruojing.config import DEFAULTS, Settings, validate_settings


def test_backend_defaults_round_trip_through_web_settings():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Settings contract verification requires Node.js 22.6+ (CI uses Node.js 24)")
    script = """
import { readFileSync } from 'node:fs';
import { makeSettingsBackup, readSettingsBackup } from './src/components/settings/settings-transfer.ts';
const {defaults, retired} = JSON.parse(readFileSync(0, 'utf8'));
const backup = makeSettingsBackup(defaults);
Object.assign(backup.settings.agent, retired);
const { next } = readSettingsBackup(JSON.stringify(backup), defaults);
process.stdout.write(JSON.stringify(next));
"""
    completed = subprocess.run([node, "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=Path(__file__).resolve().parents[2] / "web",
        input=json.dumps({"defaults": DEFAULTS, "retired": dict.fromkeys(REMOVED_AGENT_KEYS, True)}),
        capture_output=True, encoding="utf-8", timeout=30)
    assert completed.returncode == 0, completed.stderr
    restored = json.loads(completed.stdout)
    assert restored == DEFAULTS
    assert validate_settings(restored) == DEFAULTS


def test_retired_dsl_switches_are_dropped_on_load_and_update(tmp_path):
    retired = {"dsl_check_source_context": True, "dsl_check_full_source": False,
               "dsl_deduplicate_source": True, "dsl_headless_bots": True}
    assert retired.keys() <= REMOVED_AGENT_KEYS
    assert REMOVED_AGENT_KEYS.isdisjoint(DEFAULTS["agent"])
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"agent": {**retired, "on_demand_tools": True}}), encoding="utf-8")
    settings = Settings(path)
    assert REMOVED_AGENT_KEYS.isdisjoint(settings.section("agent"))
    assert settings.get("agent.on_demand_tools") is True

    saved = settings.update({"agent": {**retired, "max_steps": 12}})
    assert saved["agent"]["max_steps"] == 12 and saved["agent"]["on_demand_tools"] is True
    assert REMOVED_AGENT_KEYS.isdisjoint(saved["agent"])
    assert json.loads(path.read_text("utf-8"))["agent"] == saved["agent"]
    with pytest.raises(ValueError, match="未知设置"):
        settings.update({"agent": {**retired, "dsl_unknown_setting": True}})
    assert Settings(path).masked() == saved


def test_jiuwenswarm_acp_settings_validate_and_round_trip(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    updated = settings.update({"agent": {
        "jiuwenswarm_acp_command": '"D:\\Tools\\agent-gateway-acp.exe"',
        "jiuwenswarm_gateway_url": "wss://swarm.example.invalid:9443/acp",
    }})

    assert updated["agent"]["jiuwenswarm_acp_command"] == "D:\\Tools\\agent-gateway-acp.exe"
    assert updated["agent"]["jiuwenswarm_gateway_url"] == "wss://swarm.example.invalid:9443/acp"
    with pytest.raises(ValueError, match="ws:// 或 wss://"):
        settings.update({"agent": {"jiuwenswarm_gateway_url": "https://swarm.example.invalid/acp"}})
    assert settings.get("agent.jiuwenswarm_gateway_url") == "wss://swarm.example.invalid:9443/acp"
