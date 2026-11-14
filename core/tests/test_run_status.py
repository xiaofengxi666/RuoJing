"""运行状态分组保持互斥且完整，展示文案与前端类型不与之脱节。"""
import re
from pathlib import Path

import pytest

from ruojing import run_status
from ruojing.conversations import STATUS_LABELS


def test_groups_partition_all_statuses():
    assert run_status.EXECUTING.isdisjoint(run_status.AWAITING_USER)
    assert run_status.ACTIVE == run_status.EXECUTING | run_status.AWAITING_USER
    assert run_status.ACTIVE.isdisjoint(run_status.TERMINAL)
    assert run_status.ALL == run_status.ACTIVE | run_status.TERMINAL


def test_every_status_has_a_label():
    assert set(STATUS_LABELS) == run_status.ALL


def test_frontend_run_status_matches():
    types = Path(__file__).resolve().parents[2] / "web" / "src" / "types.ts"
    if not types.is_file():
        pytest.skip("未随源码提供前端类型定义")
    union = re.search(r"^export type RunStatus = (.+)$", types.read_text(encoding="utf-8"), re.M)
    assert union and set(re.findall(r"'([a-z_]+)'", union.group(1))) == run_status.ALL
