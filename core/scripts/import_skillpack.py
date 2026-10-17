"""从上游仓库导入 awesome-gamedev-agent-skills 技能包。

用法（core/ 目录下）：python scripts/import_skillpack.py <awesome-gamedev-agent-skills 仓库目录>

只复制 pack.json 中收录的技能：SKILL.md、references/ 与 assets/ 中的文本资料，外加上游 LICENSE 与 NOTICE。
文件原样复制，不做修改；若境的适配说明在加载时附加（见 ruojing/skillpacks）。scripts/ 中的脚本在若境中不可执行，不复制。
"""
import json
import re
import shutil
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "ruojing" / "skillpacks" / "awesome_gamedev"
TEXT = {".md", ".json", ".txt"}


def main(source: Path):
    manifest = json.loads((PACK / "pack.json").read_text("utf-8"))
    for name in ("LICENSE", "NOTICE"):
        if not (source / name).is_file():
            raise SystemExit(f"上游目录缺少 {name}：{source}")
    target = PACK / "skills"
    shutil.rmtree(target, ignore_errors=True)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(source / name, PACK / name)
    copied = 0
    for entry in manifest["skills"]:
        origin = source / entry["path"]
        head = re.match(r"---\r?\n(.*?)\r?\n---", (origin / "SKILL.md").read_text("utf-8"), re.S)
        if not head or not re.search(rf"^name:\s*{re.escape(origin.name)}\s*$", head.group(1), re.M):
            raise SystemExit(f"{entry['path']}/SKILL.md 的 name 与目录名不一致")
        destination = PACK / entry["path"]
        destination.mkdir(parents=True)
        shutil.copyfile(origin / "SKILL.md", destination / "SKILL.md")
        for folder in ("references", "assets"):
            for file in sorted((origin / folder).glob("*")) if (origin / folder).is_dir() else []:
                if file.is_file() and file.suffix in TEXT:
                    (destination / folder).mkdir(exist_ok=True)
                    shutil.copyfile(file, destination / folder / file.name)
        copied += 1
    listed = {entry["path"] for entry in manifest["skills"]} | {entry["path"] for entry in manifest["excluded"]}
    upstream = {str(path.parent.relative_to(source)).replace("\\", "/") for path in source.glob("skills/*/*/SKILL.md")}
    unlisted = sorted(path for path in upstream if path not in listed and not any(path.startswith(item + "/") for item in listed))
    if unlisted:
        print("上游有未登记的技能，请在 pack.json 中收录或排除：\n  " + "\n  ".join(unlisted))
    print(f"已导入 {copied} 个技能到 {PACK.relative_to(PACK.parents[2])}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve())
