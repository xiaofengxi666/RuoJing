"""Creator-only product editing and independent Vibe Pay storefront export."""
import json
import os
import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .payments.public_app import Product, ProductFields, game_file
from .storage import _write_json, safe_join

router = APIRouter(prefix='/api/projects/{pid}/commerce', tags=['commerce'])
RUNTIME = Path(__file__).parent / 'payments'
STATIC_EXTENSIONS = {'.html', '.htm', '.css', '.js', '.mjs', '.json', '.wasm', '.bin', '.data',
                     '.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.ico', '.avif', '.bmp',
                     '.mp3', '.wav', '.ogg', '.m4a', '.mp4', '.webm', '.woff', '.woff2', '.ttf', '.otf',
                     '.gltf', '.glb', '.obj', '.mtl', '.txt', '.xml', '.atlas', '.fnt', '.csv'}
PRIVATE_NAMES = {'settings.json', 'credentials.json', 'package.json', 'package-lock.json', 'tsconfig.json'}
SKIP_DIRS = {'node_modules', '__pycache__', 'tests', 'server'}


def context(request, pid):
    storage = request.app.state.services.storage
    try:
        project = storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, '项目不存在') from None
    return storage, project, safe_join(storage.project_dir(pid), 'commerce.json')


def read_product(path):
    try:
        return Product.model_validate_json(path.read_text('utf-8')).model_dump() if path.exists() else None
    except (OSError, ValueError):
        raise HTTPException(422, '商品配置无效，请重新保存商品信息') from None


def readiness(storage, project):
    root = storage.game_dir(project['id'])
    issues = []
    if project['engine'] != 'web':
        issues.append('当前独立商店支持 HTML5 / Web 项目；其他引擎请先导出浏览器版本')
    try:
        game_file(root, 'index.html')
    except HTTPException:
        issues.append('缺少可发布的 game/index.html，请先完成游戏制作')
    try:
        game_file(root, 'trial/index.html')
        trial = True
    except HTTPException:
        trial = False
    return issues, trial


@router.get('')
def get_commerce(pid: str, request: Request):
    storage, project, path = context(request, pid)
    issues, trial = readiness(storage, project)
    return dict(product=read_product(path), default_title=project['name'], issues=issues, trial=trial)


@router.put('')
def save_commerce(pid: str, request: Request, body: ProductFields):
    _, _, path = context(request, pid)
    _write_json(path, dict(id=pid, **body.model_dump()))
    return get_commerce(pid, request)


def add_game(archive, root):
    for directory, dirs, files in os.walk(root, followlinks=False):
        folder = Path(directory)
        dirs[:] = sorted(name for name in dirs if not name.startswith('.') and name not in SKIP_DIRS
                         and not (folder / name).is_symlink()
                         and not getattr(folder / name, 'is_junction', lambda: False)())
        for name in sorted(files):
            path = folder / name
            if name.startswith('.') or name.lower() in PRIVATE_NAMES or path.suffix.lower() not in STATIC_EXTENSIONS:
                continue
            relative = path.relative_to(root)
            try:
                source = game_file(root, relative.as_posix())
            except HTTPException:
                continue
            trial = relative.parts[0] == 'trial'
            destination = Path('game/trial') / Path(*relative.parts[1:]) if trial else Path('game/full') / relative
            archive.write(source, destination.as_posix())


@router.get('/download')
def export_storefront(pid: str, request: Request):
    storage, project, path = context(request, pid)
    issues, _ = readiness(storage, project)
    if issues:
        raise HTTPException(400, '；'.join(issues))
    product = read_product(path)
    if not product:
        raise HTTPException(400, '请先保存商品信息和售后联系方式')
    team = request.app.state.team
    if any(not task.done() and team.runs[rid]['project_id'] == pid for rid, task in list(team.active.items())):
        raise HTTPException(409, '项目正在制作中，请等待完成或取消运行后导出商店')
    fd, name = tempfile.mkstemp(suffix='.zip')
    os.close(fd)
    archive_path = Path(name)
    try:
        with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for filename in ('__init__.py', 'alipay.py', 'orders.py', 'public_app.py', 'storefront.html'):
                archive.write(RUNTIME / filename, 'payments/' + filename)
            archive.write(RUNTIME / 'DEPLOY.md', 'README.md')
            archive.write(RUNTIME / 'env.example', '.env.example')
            archive.writestr('product.json', json.dumps(product, ensure_ascii=False, indent=2))
            archive.writestr('requirements.txt', 'fastapi>=0.115,<1\nuvicorn[standard]>=0.30,<1\nhttpx>=0.27,<1\npydantic>=2.8,<3\ncryptography>=43\n')
            archive.writestr('.gitignore', '.env\n*.pem\n*.key\ndata/\n.venv/\n__pycache__/\n')
            add_game(archive, storage.game_dir(pid))
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise
    return FileResponse(archive_path, media_type='application/zip', filename=f'{pid}-storefront.zip',
                        background=BackgroundTask(archive_path.unlink, missing_ok=True))
