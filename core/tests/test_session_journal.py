"""Journal storage failures must not invalidate already committed execution records."""
import json
from pathlib import Path

import pytest

from ruojing.runtime.rollout import JournalError, SessionJournal


IDENTITY = dict(project_id="prj_test", run_id="run_test", session_id="task:journal", role="test")


def test_failed_sync_requires_reopening_before_any_further_append(tmp_path, monkeypatch):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "before"})

    def fail_sync(_):
        raise OSError("disk unavailable")

    with monkeypatch.context() as patch:
        patch.setattr("ruojing.runtime.rollout.os.fsync", fail_sync)
        with pytest.raises(JournalError):
            journal.append("checkpoint", {"value": "unconfirmed"})

    failed_bytes = journal.path.read_bytes()
    with pytest.raises(JournalError):
        journal.append("checkpoint", {"value": "must not be written"})
    assert journal.path.read_bytes() == failed_bytes
    assert journal.latest("checkpoint") == {"value": "before"}

    reopened = SessionJournal.existing(journal.path)
    reopened.append("checkpoint", {"value": "recovered"})
    assert SessionJournal.existing(journal.path).latest("checkpoint") == {"value": "recovered"}


@pytest.mark.parametrize("torn_tail", [False, True])
def test_stale_appender_cannot_overwrite_or_duplicate_newer_records(tmp_path, torn_tail):
    writer = SessionJournal(tmp_path, IDENTITY)
    writer.append("checkpoint", {"value": "before"})
    if torn_tail:
        with writer.path.open("ab") as stream:
            stream.write(b'{"seq":3,"unfinished":')

    stale = SessionJournal.existing(writer.path)
    writer = SessionJournal.existing(writer.path)
    writer.append("checkpoint", {"value": "newer committed result"})
    committed = writer.path.read_bytes()

    with pytest.raises(JournalError):
        stale.append("checkpoint", {"value": "stale result"})
    assert writer.path.read_bytes() == committed
    assert SessionJournal.existing(writer.path).latest("checkpoint") == {"value": "newer committed result"}


@pytest.mark.parametrize("sequence", [True, 1.0, "1", None])
def test_sequence_requires_an_integer_even_when_checksum_matches(tmp_path, sequence):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "saved"})
    records = journal.path.read_bytes().splitlines()
    header = json.loads(records[0])
    header.pop("checksum")
    header["seq"] = sequence
    header["checksum"] = SessionJournal._checksum(header)
    records[0] = json.dumps(header).encode()
    journal.path.write_bytes(b"\n".join(records) + b"\n")

    with pytest.raises(JournalError, match="损坏"):
        SessionJournal.existing(journal.path)


def test_crlf_records_and_incomplete_unicode_tail_survive_recovery(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "保留原始记录"})
    committed = journal.path.read_bytes().replace(b"\n", b"\r\n")
    tail = b'{"seq":3,"data":{"value":"\xe4\xbd'
    journal.path.write_bytes(committed + tail)

    reopened = SessionJournal.existing(journal.path)
    reopened.append("checkpoint", {"value": "恢复成功"})

    assert journal.path.read_bytes().startswith(committed)
    assert [path.read_bytes() for path in tmp_path.glob("*.bin")] == [tail]
    assert SessionJournal.existing(journal.path).latest("checkpoint") == {"value": "恢复成功"}


@pytest.mark.parametrize("raise_error", [False, True])
def test_partial_append_is_preserved_and_requires_reopening(tmp_path, monkeypatch, raise_error):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "committed"})
    committed = journal.path.read_bytes()
    path_open = Path.open

    class PartialWriter:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def write(self, content):
            written = self.stream.write(content[:len(content) // 2])
            if raise_error:
                raise OSError("partial write")
            return written

    def partial_open(path, mode="r", *args, **kwargs):
        stream = path_open(path, mode, *args, **kwargs)
        return PartialWriter(stream) if path == journal.path and mode == "ab" else stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", partial_open)
        with pytest.raises(JournalError):
            journal.append("checkpoint", {"value": "partially written"})

    damaged = journal.path.read_bytes()
    assert damaged.startswith(committed) and len(damaged) > len(committed)
    with pytest.raises(JournalError):
        journal.append("checkpoint", {"value": "must not follow a partial record"})
    assert journal.path.read_bytes() == damaged

    reopened = SessionJournal.existing(journal.path)
    assert reopened.latest("checkpoint") == {"value": "committed"}
    reopened.append("checkpoint", {"value": "recovered"})
    assert [path.read_bytes() for path in tmp_path.glob("*.bin")] == [damaged[len(committed):]]
    assert journal.path.read_bytes().startswith(committed)
    assert SessionJournal.existing(journal.path).latest("checkpoint") == {"value": "recovered"}


@pytest.mark.parametrize("failure", ["backup", "truncate_sync"])
def test_failed_tail_repair_keeps_committed_records_and_blocks_the_handle(tmp_path, monkeypatch, failure):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "committed"})
    committed = journal.path.read_bytes()
    tail = b'{"seq":3,"unfinished":'
    journal.path.write_bytes(committed + tail)
    reopened = SessionJournal.existing(journal.path)

    from ruojing.runtime import rollout
    fsync = rollout.os.fsync
    sync_count = 0

    def fail_backup(*_):
        raise OSError("backup failed")

    def fail_truncate_sync(fd):
        nonlocal sync_count
        sync_count += 1
        if sync_count == 2:
            raise OSError("tail truncation sync failed")
        fsync(fd)

    with monkeypatch.context() as patch:
        if failure == "backup":
            patch.setattr(rollout, "_atomic_write", fail_backup)
        else:
            patch.setattr(rollout.os, "fsync", fail_truncate_sync)
        with pytest.raises(JournalError):
            reopened.append("checkpoint", {"value": "must not be committed"})

    expected = committed + tail if failure == "backup" else committed
    assert journal.path.read_bytes() == expected
    with pytest.raises(JournalError):
        reopened.append("checkpoint", {"value": "still blocked"})
    assert journal.path.read_bytes() == expected

    recovered = SessionJournal.existing(journal.path)
    recovered.append("checkpoint", {"value": "recovered"})
    assert [path.read_bytes() for path in tmp_path.glob("*.bin")] == [tail]
    assert journal.path.read_bytes().startswith(committed)
    assert SessionJournal.existing(journal.path).latest("checkpoint") == {"value": "recovered"}


def test_snapshot_folding_keeps_legacy_message_records_unchanged(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    original = [{"role": "user", "content": "original"}, {"role": "assistant", "content": "old"}]
    journal.append("checkpoint", {"messages": original})
    journal.append("checkpoint", {"base": 2, "tail": [{"role": "user", "content": "extra"}]})
    journal.append("checkpoint", {"base": 1, "tail": [{"role": "assistant", "content": "replaced"}]})

    expected = [original[0], {"role": "assistant", "content": "replaced"}]
    assert journal.snapshot()["messages"] == expected
    assert journal.events[1]["data"]["messages"] == original
    assert SessionJournal.existing(journal.path).snapshot()["messages"] == expected


def test_invalid_latest_checkpoint_cannot_fall_back_to_an_older_one(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"messages": [{"role": "user", "content": "old"}]})
    journal.append("checkpoint", {"messages": {"role": "user", "content": "invalid"}})

    with pytest.raises(JournalError, match="检查点消息无效"):
        SessionJournal.existing(journal.path).snapshot()
