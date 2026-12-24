"""Build one Agentic Hub agent-group from RuoJing's web game roles and original skills."""
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_craft_plugin import PACK, ROOT, _skill_files  # noqa: E402

SOURCE = ROOT / "integrations/ruojing-game-team"
VERSION = "0.1.0"
LEADER = "leader"
AVATAR = "avatars/ruojing.png"
MAX_INSTRUCTIONS = 3000  # RuoJing imports at most this many characters per member.


def _team():
    team = json.loads((SOURCE / "team.json").read_text("utf-8"))
    if list(team["members"])[0] != LEADER:
        raise ValueError("专家团成员需以 leader 开头")
    return team


def _member_files(name, info):
    folder = SOURCE / "agents" / name
    persona = "." if name == LEADER else "persona"
    sources = sorted((folder / persona).glob("*.md")) if name != LEADER else [folder / "AGENT.md"]
    texts = [path.read_text("utf-8").replace("\r\n", "\n").strip() for path in sources]
    if not texts or not all(texts) or len("\n\n".join(texts)) > MAX_INSTRUCTIONS:
        raise ValueError(f"成员 {name} 需要 1 至 {MAX_INSTRUCTIONS} 字的角色指令")
    manifest = {
        "version": VERSION, "package_type": "agent_template", "name": info["title"]["zh"],
        "description": info["description"], "display_name": info["title"],
        "persona": {"dir": persona},
    }
    files = {f"agents/{name}/manifest.json": (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()}
    for path, text in zip(sources, texts):
        files[f"agents/{name}/{path.relative_to(folder).as_posix()}"] = (text + "\n").encode()
    return files


def _readme(team, skills):
    rows = [f"| `{name}` | {info['title']['zh']} | {info['description']} |" for name, info in team["members"].items()]
    return "\n".join([
        f"# {team['title']['zh']}", "",
        team["description"]["zh"], "",
        "## 成员", "",
        "| 成员 | 角色 | 职责 |", "| --- | --- | --- |", *rows, "",
        "## 试一试", "",
        *(f"{i}. {prompt['zh']}" for i, prompt in enumerate(team["prompts"], 1)), "",
        "第二题可以用随包的[塔防第二波算例](skills/tower-defense-waves/references/wave-two.md)核对："
        "东路补塔后西路漏一个，剩 4 金；西路升级后东路漏一个，剩 2 金。", "",
        "## 共享技能", "",
        *(f"- [{title}](skills/{slug}/SKILL.md)" for slug, title in skills), "",
        "## 使用条件", "",
        "规划、写 GDD 和推演数值可以直接使用。实现和自测需要宿主提供文件读写和运行网页的工具。"
        "体验官和测试工程师需要能实际操作浏览器的工具；没有时只列待测步骤，不编造试玩结论。", "",
        "试玩若境项目时，可以另行安装并连接「若境游戏自动试玩与验收」连接器（`ruojing-gameplay-mcp`），"
        "它提供 `game_use`、`game_frame`、`game_delivery`、`verify_game` 等工具，需要本机运行若境 Core。"
        "本专家团不强制依赖该连接器，未连接时也能安装。", "",
        "来源为 [若境 RuoJing](https://atomgit.com/xiaofengxi/RuoJing) 的制作人、策划、网页工程师、体验官和测试工程师角色，"
        "以及「若境实战方法」原创技能。按 [Apache-2.0](LICENSE) 授权，署名见 [NOTICE](NOTICE)。", "",
    ]).encode()


def build_package() -> bytes:
    team = _team()
    slug = team["name"]
    pack = json.loads((PACK / "pack.json").read_text("utf-8"))
    if pack["id"] != "ruojing-craft" or pack["original"] is not True or pack["license"] != "Apache-2.0":
        raise ValueError("仅可打包若境原创技能集")
    entries = {entry["path"].rsplit("/", 1)[1]: entry for entry in pack["skills"]}
    files, skills = {}, []
    for name in team["skills"]:
        entry = entries[name]
        content = dict(_skill_files(entry))
        header = content["SKILL.md"].decode("utf-8").replace("\r\n", "\n").removeprefix("---\n").partition("\n---\n")[0]
        if yaml.safe_load(header).get("name") != name:
            raise ValueError(f"技能名称与目录不一致 {name}")
        files.update({f"skills/{name}/{path}": data for path, data in content.items()})
        skills.append((name, entry["name"]))
    for name, info in team["members"].items():
        files.update(_member_files(name, info))

    manifest = {
        "version": VERSION, "package_type": "agent_group", "name": slug,
        "description": team["description"]["zh"], "display_name": team["title"],
        "display_description": team["description"], "category": team["category"], "tags": team["tags"],
        "instruction": team["instruction"], "agents": list(team["members"]),
        "skills": [name for name, _ in skills],
        "default_init_input": team["prompts"][0], "quick_inputs": team["prompts"], "avatar": AVATAR,
    }
    hub = {
        "name": slug, "version": VERSION, "display_name": team["title"]["zh"],
        "description": team["description"]["zh"], "runtime": {"type": "agent-group"},
        "metadata": {"author": "若境 RuoJing contributors", "tags": [tag["zh"] for tag in team["tags"]]},
    }
    files["manifest.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    files["README.md"] = _readme(team, skills)
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["NOTICE"] = (SOURCE / "NOTICE").read_bytes() + b"\n" + (PACK / "NOTICE").read_bytes()
    files[AVATAR] = (ROOT / "web/public/logo.png").read_bytes()

    prefix = f"{slug}-{VERSION}"
    archive_entries = {"plugin.yaml": yaml.safe_dump(hub, allow_unicode=True, sort_keys=False).encode()}
    archive_entries.update({f"{slug}/{name}": data for name, data in files.items()})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in sorted(archive_entries.items()):
            info = zipfile.ZipInfo(f"{prefix}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            if info.file_size > 50 * info.compress_size:
                raise ValueError(f"超过 Agentic Hub 单文件压缩比上限 {name}")
    return output.getvalue()


if __name__ == "__main__":
    raw = build_package()
    target = ROOT / "dist/openjiuwen" / f"{_team()['name']}-{VERSION}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    print(f"{target}\nSHA-256 {hashlib.sha256(raw).hexdigest()}")
