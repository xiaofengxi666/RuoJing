"""从上游仓库导入 awesome-gamedev-agent-skills 技能包。

用法（core/ 目录下）：python scripts/import_skillpack.py [--check] <上游仓库目录>

只复制 pack.json 中收录的技能：SKILL.md、references/ 与 assets/ 中的文本资料，外加上游 LICENSE 与 NOTICE。
上游文件原样复制，保留清单标注的若境本地改编文件。中文执行步骤在加载时附加。只导入文本资料。
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "ruojing" / "skillpacks" / "awesome_gamedev"
TEXT = {".md", ".json", ".txt"}
NOTICES = ("LICENSE", "NOTICE")
RESOURCE_LINK = re.compile(r"(?:`|\]\()(?:\./)?((?:references|assets)/[\w./-]+\.(?:md|json|txt))(?:#[\w.-]+)?(?=[`)])")


def upstream_files(source: Path, manifest: dict) -> dict[str, bytes]:
    selected = [entry["path"] for entry in manifest["skills"]]
    if not selected or not all(re.fullmatch(r"skills/[a-z0-9-]+/[a-z0-9-]+", path) for path in selected):
        raise ValueError("pack.json 必须收录有效的 skills/<分类>/<技能名> 路径")
    if len({Path(path).name for path in selected}) != len(selected):
        raise ValueError("pack.json 收录了重名技能")
    origins = {}
    for entry in manifest["skills"]:
        relative = entry["path"]
        origin = entry.get("source", relative + "/SKILL.md")
        if origin not in {relative + "/SKILL.md", "router/SKILL.md"} or Path(origin).parent.name != Path(relative).name:
            raise ValueError(f"无效的技能来源：{origin}")
        origins[relative] = origin.removesuffix("/SKILL.md")
    excluded = {entry["path"] for entry in manifest.get("excluded", [])}
    upstream = {path.parent.relative_to(source).as_posix() for path in source.glob("skills/*/*/SKILL.md")}
    if (source / "router/SKILL.md").is_file():
        upstream.add("router")
    unlisted = sorted(path for path in upstream.difference(origins.values())
                      if not any(path == item or path.startswith(item + "/") for item in excluded))
    if unlisted:
        raise ValueError("上游有未登记的技能，请在 pack.json 中收录或排除：\n  " + "\n  ".join(unlisted))

    files = {}

    def read(relative: str, destination: str | None = None) -> str:
        path = source / relative
        if not path.resolve().is_relative_to(source) or not path.is_file():
            raise ValueError(f"上游目录缺少文件或路径越界：{relative}")
        raw = path.read_bytes()
        files[destination or relative] = raw
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"上游文件不是 UTF-8 文本：{relative}") from error

    for name in NOTICES:
        if not read(name).strip():
            raise ValueError(f"上游文件为空：{name}")
    for relative, origin in origins.items():
        body = read(f"{origin}/SKILL.md", f"{relative}/SKILL.md")
        head = re.match(r"---\r?\n(.*?)\r?\n---(?:\r?\n|$)", body, re.S)
        if not head or not re.search(rf"^name:[ \t]*{re.escape(Path(relative).name)}[ \t]*\r?$", head[1], re.M):
            raise ValueError(f"{relative}/SKILL.md 的 name 与目录名不一致")
        body = body[head.end():].strip()
        if not body:
            raise ValueError(f"{relative}/SKILL.md 缺少正文")
        for folder in ("references", "assets"):
            directory = source / origin / folder
            if directory.exists():
                for path in directory.iterdir():
                    if path.suffix in TEXT and path.is_file():
                        read(path.relative_to(source).as_posix(), f"{relative}/{folder}/{path.name}")
        for resource in sorted(set(RESOURCE_LINK.findall(body))):
            if f"{relative}/{resource}" not in files:
                raise ValueError(f"{relative}/SKILL.md 引用了未收录的资料：{relative}/{resource}")
    return files


def differences(pack: Path, files: dict[str, bytes]) -> dict[str, str]:
    local = {path.relative_to(pack).as_posix() for path in (pack / "skills").rglob("*") if path.is_file()}
    local.update(name for name in NOTICES if (pack / name).is_file())
    changes = {}
    for path in sorted(local | files.keys()):
        if path not in local:
            changes[path] = "新增"
        elif path not in files:
            changes[path] = "移除"
        elif (pack / path).read_bytes() != files[path]:
            changes[path] = "更新"
    return changes


def publish(pack: Path, files: dict[str, bytes], roots: set[str]) -> None:
    work = Path(tempfile.mkdtemp(prefix=".gamedev-", dir=pack.parent))
    staged, backup = work / "new", work / "old"
    committed = False
    try:
        backup.mkdir()
        for relative, content in files.items():
            if relative.split("/", 1)[0] in roots:
                target = staged / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        with ExitStack() as rollback:
            for name in sorted(roots):
                current, previous, replacement = pack / name, backup / name, staged / name
                if current.exists():
                    current.replace(previous)
                    rollback.callback(previous.replace, current)
                replacement.replace(current)
                rollback.callback(current.replace, replacement)
            rollback.pop_all()
            committed = True
    finally:
        if committed or not backup.exists() or not any(backup.iterdir()):
            if work.resolve().parent != pack.parent:
                raise ValueError(f"暂存目录位置已改变，未清理：{work}")
            shutil.rmtree(work)
        else:
            print(f"未能完全回滚，请保留并检查备份：{backup}", file=sys.stderr)


def main(source: Path, *, check: bool = False) -> int:
    try:
        source, pack = source.resolve(), PACK.resolve()
        if source.is_relative_to(pack) or pack.is_relative_to(source):
            raise ValueError("上游目录与内置技能包目录不能相同或相互包含")
        manifest = json.loads((pack / "pack.json").read_text("utf-8"))
        files = upstream_files(source, manifest)
        for entry in manifest["skills"]:
            for filename in entry.get("adapted_files", []):
                relative = f"{entry['path']}/{filename}"
                if relative not in files:
                    raise ValueError(f"上游缺少已改编文件：{relative}")
                files[relative] = (pack / relative).read_bytes()
        changes = differences(pack, files)
        summary = f"{len(manifest['skills'])} 个技能，{len(files)} 个文件（含 LICENSE、NOTICE）"
        if not changes:
            print(f"与上游一致：{summary}；未写入文件。")
            return 0
        for path, action in changes.items():
            print(f"{action}  {path}")
        if check:
            print(f"只读检查：{summary}；{len(changes)} 个文件有差异，未写入文件。")
            return 1
        publish(pack, files, {path.split("/", 1)[0] for path in changes})
        print(f"已同步：{summary}。")
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"技能包同步失败：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="上游 awesome-gamedev-agent-skills 仓库目录")
    parser.add_argument("--check", action="store_true", help="只读逐文件对比：一致返回 0，有差异返回 1，错误返回 2")
    args = parser.parse_args()
    raise SystemExit(main(args.source, check=args.check))
