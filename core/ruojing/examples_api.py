"""Built-in example games: list them and copy one into a new, fully editable project ("remix")."""
from fastapi import APIRouter, HTTPException, Request, Response

from .paths import filesystem_path
from .storage import PathError, _write_json
from .template_manifest import (
    BUNDLED_EXAMPLES, BundledTemplate, bundled_cover, bundled_scenarios,
    read_bundled_file, read_bundled_manifest,
)

router = APIRouter(prefix="/api/examples", tags=["examples"])
EXAMPLES = filesystem_path(BUNDLED_EXAMPLES)
# Examples ship one game; the trial copy is generated at remix time so the two never drift
# apart in the source tree. Only src/config.js differs: the game reads TRIAL from it.
TRIAL_CONFIG = "src/config.js"
TRIAL_OFF = b"export const TRIAL = false"
TRIAL_ON = b"export const TRIAL = true"


def _example_dirs():
    return {path.parent.name: path.parent for path in sorted(EXAMPLES.glob("*/template.json"))}


def _load(example_id):
    directory = _example_dirs().get(example_id)
    if directory is None:
        raise HTTPException(404, "示例不存在")
    try:
        return directory, read_bundled_manifest(directory, example=True)
    except (OSError, ValueError) as error:
        raise HTTPException(500, f"示例 {example_id} 的清单无效：{error}") from None


def _game_files(directory, record=None):
    record = record or read_bundled_manifest(directory, example=True)
    return [(name, read_bundled_file(directory, name, entry)) for name, entry in record.files.items()]


def example_reference(example_id):
    if example_id not in _example_dirs():
        return None
    directory, record = _load(example_id)
    return dict(id=example_id, kind="example", name=record.name, revision=record.source.revision), dict(_game_files(directory, record))


def _public(record: BundledTemplate) -> dict:
    return {**record.example.model_dump(exclude={"product"}),
            "id": record.id, "name": record.name, "description": record.description, "tags": record.tags,
            "controls": record.controls, "cover_url": f"/api/examples/{record.id}/cover",
            "translations": {lang: fields.model_dump() for lang, fields in record.translations.items()},
            "price_cents": record.example.product.price_cents}


@router.get("")
def list_examples():
    return [_public(_load(example_id)[1]) for example_id in _example_dirs()]


@router.get("/{example_id}/preview")
def preview_example(example_id: str, request: Request):
    directory, record = _load(example_id)
    try:
        files = dict(_game_files(directory, record))
    except (OSError, ValueError) as error:
        raise HTTPException(422, f"无法读取示例工程：{error}") from None
    url = request.app.state.services.preview.grant_files(
        f"example:{example_id}", files, record.entry, request.state.creator_origin)
    return {"url": url}


@router.get("/{example_id}/cover", response_class=Response, responses={
    200: {"content": {"image/webp": {"schema": {"type": "string", "format": "binary"}}}}
})
def example_cover(example_id: str):
    directory, record = _load(example_id)
    try:
        return Response(bundled_cover(directory, record), media_type="image/webp")
    except (OSError, ValueError) as error:
        raise HTTPException(422, f"无法读取示例封面：{error}") from None


@router.post("/{example_id}/remix")
def remix_example(example_id: str, request: Request):
    directory, record = _load(example_id)
    try:
        files = _game_files(directory, record)
        scenarios = bundled_scenarios(directory, record)
    except (OSError, ValueError) as error:
        raise HTTPException(422, f"无法读取示例工程：{error}") from None
    svc = request.app.state.services
    storage = svc.storage
    parent_directory = svc.settings.get("creation.project_directory", "")
    try:
        project = storage.create_project(record.name, record.engine, record.dimension, record.description,
                                         svc.settings.get("creation.quality", "high"),
                                         parent_directory=parent_directory)
    except (OSError, PathError) as error:
        raise HTTPException(400, "无法创建工程，请检查默认项目目录、磁盘空间与写入权限") from error
    pid = project["id"]
    try:
        for relative, data in files:
            storage.write_game_bytes(pid, relative, data)
        trial = dict(files)
        if TRIAL_OFF in trial.get(TRIAL_CONFIG, b""):
            for relative, data in files:
                storage.write_game_bytes(pid, "trial/" + relative,
                                         data.replace(TRIAL_OFF, TRIAL_ON) if relative == TRIAL_CONFIG else data)
        _write_json(storage.project_dir(pid) / "commerce.json", dict(id=pid, **record.example.product.model_dump()))
        storage.update_project(pid, example_id=example_id, example_revision=record.source.revision)
        # A first version lets the creator compare and restore after the experts change the game.
        version = storage.history.capture(pid, kind="example", label=f"从示例创建：{record.name}")
        storage.baselines.install_template(pid, version, scenarios, source="example")
    except Exception:
        storage.discard_project_copy(project, parent_directory)
        raise
    return svc.refresh_preview(pid)
