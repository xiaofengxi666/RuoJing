"""Synthetic rows exercise counting and input checks, never research findings."""
from io import StringIO
import json
from pathlib import Path

import pytest

from scripts.summarize_human_playtests import summarize

TEMPLATE = Path(__file__).resolve().parents[2] / "docs/studies/human-playtest/template.csv"


def table(*rows):
    return StringIO(TEMPLATE.read_text(encoding="utf-8").rstrip() + "\n" + "\n".join(rows))


def test_paired_results_and_denominators_do_not_expose_rows():
    data = summarize(table(
        "P001,abcdef12,yes,1,0,1,0,1,1,0",
        "P002,abcdef12,yes,0,1,0,0,1,1,1",
        "P003,abcdef12,yes,,,1,1,1,,",
        "P004,abcdef12,yes,1,1,,,,,",
    ))
    assert data == {
        "participants": 4,
        "experience": {"n": 3, "metric_passed": 2, "passed_but_rejected": 1, "failed_but_accepted": 1},
        "twin": {"n": 3, "default_matches": 2, "calibrated_matches": 2, "gained": 1, "lost": 1},
        "lessons": {"n": 2, "lesson_unaided": 2, "transfer_unaided": 1, "both_unaided": 1},
    }
    assert "P001" not in json.dumps(data)


@pytest.mark.parametrize("row", [
    "P001,abcdef12,yes,1,1,,,,,",  # duplicate
    "P002,abcdef13,yes,1,1,,,,,",  # different revision
    "P002,abcdef12,no,1,1,,,,,",
    "P002,abcdef12,,1,1,,,,,",
    "Name,abcdef12,yes,1,1,,,,,",
    "P002,abcdef12,yes,,,,,,,",
    "P002,abcdef12,yes,1,,,,,,",
    "P002,abcdef12,yes,1,1,,,,2,0",
    "P002,abcdef12,yes,1,1,,,,,extra,",
    "P002,abcdef12,yes,1,1",
])
def test_invalid_batch_yields_no_partial_counts(row):
    with pytest.raises(ValueError, match="第 3 行"):
        summarize(table("P001,abcdef12,yes,1,1,,,,,", row))


def test_empty_template_is_not_a_study():
    with pytest.raises(ValueError, match="空表"):
        summarize(table())
    with pytest.raises(ValueError, match="表头"):
        summarize(StringIO("name,notes\n"))
