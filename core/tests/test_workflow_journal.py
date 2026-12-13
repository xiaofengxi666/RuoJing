import asyncio

import pytest

from ruojing.runtime.workflow_journal import (
    JournalDivergenceError,
    JournalLimitError,
    JournalParseError,
    JournalSequenceError,
    WorkflowJournal,
    request_hash,
)


def test_workflow_journal_persists_replays_and_detects_divergence(tmp_path):
    path = tmp_path / "workflow.jsonl"
    journal = WorkflowJournal.load(path)
    calls = []

    def run_stage(name):
        calls.append(name)
        return {"stage": name, "ok": True}

    first = journal.step(0, "stage", {"id": "design", "prompt": "v1"}, lambda: run_stage("design"))
    second = journal.step(1, "stage", {"id": "build", "deps": ["design"]}, lambda: run_stage("build"))
    assert first["stage"] == "design" and second["stage"] == "build"
    assert calls == ["design", "build"]

    # Reload from disk and replay without invoking the host callbacks again.
    reloaded = WorkflowJournal.load(path)
    assert len(reloaded) == 2
    assert reloaded.step(0, "stage", {"prompt": "v1", "id": "design"}, lambda: pytest.fail("should replay")) == first
    assert reloaded.step(1, "stage", {"deps": ["design"], "id": "build"}, lambda: pytest.fail("should replay")) == second

    # Divergent payload or kind raises JournalDivergenceError.
    with pytest.raises(JournalDivergenceError):
        reloaded.step(0, "stage", {"id": "design", "prompt": "v2"}, lambda: run_stage("design"))
    with pytest.raises(JournalDivergenceError):
        reloaded.step(1, "other", {"id": "build", "deps": ["design"]}, lambda: run_stage("build"))


def test_workflow_journal_truncates_torn_tail_and_supports_async_steps(tmp_path):
    path = tmp_path / "torn.jsonl"
    journal = WorkflowJournal.load(path)

    async def work():
        return await journal.async_step(0, "validate", {"target": "web"}, lambda: asyncio.sleep(0, {"passed": True}))

    assert asyncio.run(work()) == {"passed": True}
    # Simulate crash mid-write on the second line.
    with path.open("ab") as handle:
        handle.write(b'{"seq":1,"kind":"playtest","req_hash":"abc')

    recovered = WorkflowJournal.load(path)
    assert len(recovered) == 1
    assert recovered.replay(0, "validate", {"target": "web"}) == {"passed": True}
    recovered.append(1, "playtest", {"device": "desktop"}, {"ok": True})
    assert len(WorkflowJournal.load(path)) == 2


def test_workflow_journal_enforces_sequence_parse_and_limits(tmp_path):
    path = tmp_path / "limits.jsonl"
    journal = WorkflowJournal.load(path, max_entries=1)
    journal.append(0, "step", {"n": 0}, {"ok": True})
    with pytest.raises(JournalSequenceError):
        journal.append(2, "step", {"n": 2}, {"ok": True})
    with pytest.raises(JournalLimitError):
        journal.append(1, "step", {"n": 1}, {"ok": True})

    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"seq":0}\n{"seq":1,"kind":"a","req_hash":"x","result":1}\n', encoding="utf-8")
    with pytest.raises(JournalParseError):
        WorkflowJournal.load(bad)

    assert request_hash("k", {"a": 1, "b": 2}) == request_hash("k", {"b": 2, "a": 1})
