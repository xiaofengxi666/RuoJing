"""Local file-lock simulations for durable status writes; no external services."""
import pytest

from ruojing import storage


def sharing_error(code=32):
    error = PermissionError("Synthetic Windows file-sharing conflict")
    error.winerror = code
    return error


@pytest.mark.parametrize("code", [5, 32, 33])
def test_brief_windows_lock_retries_same_file_without_exposing_partial_content(tmp_path, monkeypatch, code):
    path = tmp_path / "synthetic-status.json"
    path.write_bytes(b"old complete state")
    replace, calls, delays = storage.os.replace, [], []

    def transient(source, target):
        calls.append(source)
        assert path.read_bytes() == b"old complete state"
        assert source.read_bytes() == b"new complete state"
        if len(calls) < 3:
            raise sharing_error(code)
        replace(source, target)

    monkeypatch.setattr(storage.os, "replace", transient)
    monkeypatch.setattr(storage.time, "sleep", delays.append)
    storage._atomic_write(path, b"new complete state")
    assert len(set(calls)) == 1 and delays == [.02, .04]
    assert path.read_bytes() == b"new complete state"
    assert list(tmp_path.glob("*.tmp")) == []


def test_persistent_lock_is_bounded_and_preserves_original_file(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-status.json"
    path.write_bytes(b"original state")
    calls, delays = [], []

    def locked(source, target):
        calls.append(source)
        raise sharing_error()

    monkeypatch.setattr(storage.os, "replace", locked)
    monkeypatch.setattr(storage.time, "sleep", delays.append)
    with pytest.raises(PermissionError):
        storage._atomic_write(path, b"replacement state")
    assert len(calls) == 5 and sum(delays) == pytest.approx(.3)
    assert path.read_bytes() == b"original state"
    assert list(tmp_path.glob("*.tmp")) == []


def test_other_write_errors_are_reported_immediately(tmp_path, monkeypatch):
    calls, delays = [], []

    def denied(source, target):
        calls.append(source)
        raise PermissionError("Synthetic non-sharing access failure")

    monkeypatch.setattr(storage.os, "replace", denied)
    monkeypatch.setattr(storage.time, "sleep", delays.append)
    with pytest.raises(PermissionError):
        storage._atomic_write(tmp_path / "synthetic.json", b"state")
    assert len(calls) == 1 and not delays
    assert list(tmp_path.iterdir()) == []
