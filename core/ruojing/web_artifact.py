"""Bind a DSL browser build to the authoring inputs and the actual playable files."""
import json
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .preview import ordinary_file
from .storage import FileConflictError, _write_json, content_revision

DSL_WEB = Path("export/web")
DSL_ENTRY = (DSL_WEB / "index.html").as_posix()
STATIC_EXTENSIONS = {'.html', '.htm', '.css', '.js', '.mjs', '.json', '.wasm', '.bin', '.data',
                     '.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.ico', '.avif', '.bmp',
                     '.mp3', '.wav', '.ogg', '.m4a', '.mp4', '.webm', '.woff', '.woff2', '.ttf', '.otf',
                     '.gltf', '.glb', '.obj', '.mtl', '.txt', '.xml', '.atlas', '.fnt', '.csv'}
PRIVATE_NAMES = {'settings.json', 'credentials.json', 'package.json', 'package-lock.json', 'tsconfig.json'}
SKIP_DIRS = {'node_modules', '__pycache__', 'tests', 'server'}


def _live_receipt(store, pid):
    return store.project_dir(pid) / "runtime" / "dsl-web-build.json"


def _is_staged(store, pid):
    return store.game_dir(pid) != store.published_game_dir(pid)


def _receipt(store, pid):
    if _is_staged(store, pid):
        return store.game_dir(pid).parent / "dsl-web-build.json"
    return _live_receipt(store, pid)


def is_public_web_file(name):
    path = Path(name)
    return (name == path.as_posix() and not path.is_absolute() and not path.drive and ":" not in name and "\\" not in name
            and all(not part.startswith(".") for part in path.parts)
            and not SKIP_DIRS.intersection(part.lower() for part in path.parts[:-1]) and path.name.lower() not in PRIVATE_NAMES
            and (path.suffix.lower() in STATIC_EXTENSIONS or name == "vendor/three/LICENSE"))


def public_web_files(outputs):
    if not isinstance(outputs, list) or "index.html" not in outputs or not all(isinstance(name, str) for name in outputs):
        raise ValueError("DSL 网页生成清单不完整")
    return sorted({name for name in outputs if is_public_web_file(name)})


@contextmanager
def staged_web_files(root, files):
    """Give existing file-based validators and browsers exactly the bytes eligible for publication."""
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        for name in files:
            source = ordinary_file(root, name)
            destination = stage / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        yield stage


def _checksum(receipt):
    return content_revision(json.dumps(receipt, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def record_web_build(store, pid, source_revision, files):
    with store._lock:
        if store.source_revision(pid) != source_revision:
            raise FileConflictError("生成网页期间 DSL 源码已改变，请重新生成网页版本")
        root = store.game_dir(pid)
        files = public_web_files(files)
        for name in files:
            ordinary_file(root, (DSL_WEB / name).as_posix())
        receipt = dict(target="web", source_revision=source_revision, revision=store.game_revision(pid), files=files)
        if store.source_revision(pid) != source_revision:
            raise FileConflictError("记录网页构建时 DSL 源码已改变，请重新生成网页版本")
        _write_json(_receipt(store, pid), {**receipt, "checksum": _checksum(receipt)})


def web_build_files(store, pid, revision):
    try:
        ordinary_file(store.game_dir(pid), DSL_ENTRY)
        receipt_path = _receipt(store, pid)
        if not receipt_path.is_file() and _is_staged(store, pid):
            receipt_path = _live_receipt(store, pid)
        receipt = json.loads(receipt_path.read_text("utf-8"))
        if not isinstance(receipt, dict) or receipt.pop("checksum", None) != _checksum(receipt):
            raise ValueError("invalid receipt")
        files = receipt["files"]
        if files != public_web_files(files):
            raise ValueError("invalid file list")
    except (OSError, ValueError, KeyError, TypeError):
        raise FileConflictError("没有可核对的 DSL 网页构建记录，请先生成网页版本。") from None
    if receipt.get("target") != "web" or receipt.get("revision") != revision:
        raise FileConflictError("DSL 源码、模型来源或网页产物已变化，请重新生成网页版本。")
    return frozenset(files)
