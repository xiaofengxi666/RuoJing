"""Creator-recorded device checks tied to a compiled WeChat game preview."""
import json

from pydantic import BaseModel, ConfigDict, Field

from .engines.base import BuildResult
from .engines.wechat import WechatEngine
from .events import now
from .preview import ordinary_file
from .storage import IGNORED_DIRS, FileConflictError, _atomic_write, _write_json, content_revision


class DeviceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    preview_id: str = Field(pattern=r"^preview-[a-f0-9]{32}$")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    device: str = Field(min_length=1, max_length=120)
    steps: str = Field(min_length=2, max_length=1200)
    passed: bool = Field(strict=True)


class RecordedDeviceReview(BaseModel):
    device: str
    steps: str
    passed: bool
    recorded_at: str


class WechatPreview(BaseModel):
    preview_id: str
    revision: str
    qr_url: str
    review: RecordedDeviceReview | None


def _directory(store, pid):
    return store.project_dir(pid) / "runtime" / "wechat-previews"


def _latest_preview(store, pid):
    path = _directory(store, pid) / "latest.json"
    if path.is_file():
        return json.loads(path.read_text("utf-8"))
    return None


def _workspace(store, pid):
    root = store.game_dir(pid)
    if root == store.published_game_dir(pid):
        return None
    # Only server-created candidate directories may be revisited by the creator UI.
    return root.relative_to(store.project_dir(pid)).as_posix()


def _public(record):
    return {key: record[key] for key in ("preview_id", "revision", "qr_url", "review")}


def review_revision(store, pid):
    with store._lock:
        revision = store.game_revision(pid)
        workspace = store.game_dir(pid)
        try:
            _, root, kind = WechatEngine.project_config(workspace)
        except (OSError, ValueError):
            return revision  # The engine reports invalid configuration during validation.
        # A converted project may explicitly place its gameRoot inside a build directory
        # omitted from the ordinary project revision. Include that source in device evidence.
        if kind == "game" and root.is_dir() and any(part in IGNORED_DIRS for part in root.relative_to(workspace.resolve()).parts):
            with store.use_game_dir(pid, root):
                return content_revision(bytes.fromhex(revision) + bytes.fromhex(store.source_revision(pid)))
        return revision


def _intact_qr(store, pid, record):
    qr = _directory(store, pid) / (record["preview_id"] + ".png")
    return qr.is_file() and content_revision(qr.read_bytes()) == record["qr_hash"]


def current_preview(store, pid, *, include_candidate=True):
    """An active candidate can be scanned before its QA allows publication."""
    with store._lock:
        record = _latest_preview(store, pid)
        if record and _matches_workspace(store, pid, record, include_candidate) and _intact_qr(store, pid, record):
            return _public(record)


def _matches_workspace(store, pid, record, include_candidate=True):
    if review_revision(store, pid) == record["revision"]:
        return True
    candidate = record["candidate"]
    if include_candidate and candidate:
        directory = store.project_dir(pid) / candidate
        if directory.is_dir():
            with store.use_game_dir(pid, directory):
                return review_revision(store, pid) == record["revision"]
    return False


def record_preview(store, pid, revision, result):
    """Copy the exact CLI output out of the mutable game tree before publishing its receipt."""
    qr = ordinary_file(store.game_dir(pid), result.artifacts[0])
    data = qr.read_bytes()
    if content_revision(data) != result.details["qr_sha256"]:
        raise FileConflictError("编译产物已被替换，请重新导出微信预览。")
    with store._lock:
        if review_revision(store, pid) != revision:
            raise FileConflictError("编译期间工程已更新，请重新导出微信预览。")
        directory = _directory(store, pid)
        copy = directory / qr.name
        _atomic_write(copy, data)
        record = dict(preview_id=qr.stem, revision=revision, qr_url=store.url(pid, copy),
                      candidate=_workspace(store, pid), qr_hash=content_revision(data), review=None)
        _write_json(directory / "latest.json", record)
        return _public(record)


def submit_review(store, pid, body: DeviceReview):
    with store._lock:
        record = _latest_preview(store, pid)
        if (not record or record["preview_id"] != body.preview_id or record["revision"] != body.revision
                or not _matches_workspace(store, pid, record)):
            raise FileConflictError("预览或工程版本已更新，请打开当前版本的二维码重新验证。")
        if not _intact_qr(store, pid, record):
            raise FileConflictError("本次预览二维码已改变或缺失，请重新导出。")
        review = body.model_dump(include={"device", "steps", "passed"})
        if record["review"]:
            if any(record["review"][key] != value for key, value in review.items()):
                raise FileConflictError("此预览已有真机记录。再次验收请导出新的预览。")
        else:
            record["review"] = dict(**review, recorded_at=now())
            _write_json(_directory(store, pid) / "latest.json", record)
        return _public(record)


def device_run(store, pid, revision, pending):
    with store._lock:
        if review_revision(store, pid) != revision:
            return BuildResult(False, "run", "工程版本已更新，请重新检查。", error_code="REVISION_CHANGED")
        record = _latest_preview(store, pid)
        if not record or record["revision"] != revision or not _intact_qr(store, pid, record):
            return pending
        public = _public(record)
        pending.details["wechat_preview"] = public
        review = record["review"]
        if review is None:
            pending.log = "本版本预览已编译，请创作者在工程面板扫码并提交真机记录，随后重新执行运行检查。"
            return pending
        passed = review["passed"]
        return BuildResult(passed, "run", f"创作者真机记录（{review['device']}）\n{review['steps']}",
                           usage=pending.usage, error_code=None if passed else "DEVICE_REVIEW_FAILED",
                           details=dict(verification="device_review_passed" if passed else "device_review_failed",
                                        wechat_preview=public, compile_type="game"))
