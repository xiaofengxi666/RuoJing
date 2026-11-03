"""Built-in example games: list them and copy one into a new, fully editable project ("remix")."""
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .payments.public_app import ProductFields
from .storage import PathError, _write_json

router = APIRouter(prefix="/api/examples", tags=["examples"])
EXAMPLES = Path(__file__).parent / "examples"
# Examples ship one game; the trial copy is generated at remix time so the two never drift
# apart in the source tree. Only src/config.js differs: the game reads TRIAL from it.
TRIAL_CONFIG = "src/config.js"
TRIAL_OFF = b"export const TRIAL = false"
TRIAL_ON = b"export const TRIAL = true"


class ExampleMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=40)
    summary: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=6)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str = Field(min_length=1, max_length=8)
    product: ProductFields


def _example_dirs() -> dict[str, Path]:
    return {path.name: path for path in sorted(EXAMPLES.iterdir())
            if path.is_dir() and (path / "example.json").is_file() and (path / "game" / "index.html").is_file()}


def _load(example_id: str) -> tuple[Path, ExampleMeta]:
    directory = _example_dirs().get(example_id)
    if not directory:
        raise HTTPException(404, "示例不存在")
    try:
        return directory, ExampleMeta.model_validate(json.loads((directory / "example.json").read_text("utf-8")))
    except (OSError, ValueError, ValidationError):
        raise HTTPException(500, f"示例 {example_id} 的描述文件无效") from None


def _game_files(directory: Path) -> list[tuple[str, bytes]]:
    root = directory / "game"
    return [(path.relative_to(root).as_posix(), path.read_bytes()) for path in sorted(root.rglob("*"))
            if path.is_file() and not any(part.startswith(".") for part in path.relative_to(root).parts)]


def _public(example_id: str, meta: ExampleMeta) -> dict:
    return {"id": example_id, **meta.model_dump(exclude={"product"}), "price_cents": meta.product.price_cents}


@router.get("")
def list_examples():
    return [_public(example_id, _load(example_id)[1]) for example_id in _example_dirs()]


@router.get("/{example_id}/preview")
def preview_example(example_id: str, request: Request):
    directory, _ = _load(example_id)
    url = request.app.state.services.preview.grant_files(
        f"example:{example_id}", dict(_game_files(directory)), "index.html", request.state.creator_origin)
    return {"url": url}


@router.post("/{example_id}/remix")
def remix_example(example_id: str, request: Request):
    directory, meta = _load(example_id)
    svc = request.app.state.services
    storage = svc.storage
    try:
        project = storage.create_project(meta.name, "web", "2d", meta.description,
                                         svc.settings.get("creation.quality", "high"),
                                         parent_directory=svc.settings.get("creation.project_directory", ""))
    except (OSError, PathError) as error:
        raise HTTPException(400, "无法创建工程，请检查默认项目目录、磁盘空间与写入权限") from error
    pid = project["id"]
    try:
        files = _game_files(directory)
        for relative, data in files:
            storage.write_game_bytes(pid, relative, data)
        trial = dict(files)
        if TRIAL_OFF in trial.get(TRIAL_CONFIG, b""):
            for relative, data in files:
                storage.write_game_bytes(pid, "trial/" + relative,
                                         data.replace(TRIAL_OFF, TRIAL_ON) if relative == TRIAL_CONFIG else data)
        _write_json(storage.project_dir(pid) / "commerce.json", dict(id=pid, **meta.product.model_dump()))
        storage.update_project(pid, example_id=example_id)
        # A first version lets the creator compare and restore after the experts change the game.
        storage.history.capture(pid, kind="example", label=f"从示例创建：{meta.name}")
    except Exception:
        storage.delete_project(pid)
        raise
    return svc.refresh_preview(pid)
