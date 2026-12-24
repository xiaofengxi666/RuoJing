"""Build one Agentic Hub agent-plugin from RuoJing's original skill pack."""
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "core/ruojing/skillpacks/ruojing_craft"
SLUG = "ruojing-game-dev"
VERSION = "0.1.0"
TITLE = {"zh": "若境游戏开发工具箱", "en": "RuoJing Game Development Toolkit"}
TAGS = [
    {"zh": "游戏开发", "en": "Game development"},
    {"zh": "关卡设计", "en": "Level design"},
    {"zh": "试玩测试", "en": "Playtesting"},
]
PROMPTS = [
    {
        "zh": "请用塔防第二波的 6 金示例，比较东路补塔和西路升级。两种方案各漏在哪里，波末还剩多少钱？",
        "en": "Use the 6-gold wave-two example. Compare adding an east tower with upgrading the west tower. "
              "Which lane leaks and how much gold remains in each case?",
    },
    {
        "zh": "新手第 8 秒可以操作，第 10 秒点叶子没反应，第 17 秒得到提示，第 19 秒拖动成功。请复盘首局，设计一次无提示复测。",
        "en": "Controls unlock at 8s. A tap on a leaf at 10s does nothing. A hint at 17s leads to a successful "
              "drag at 19s. Review the first minute and plan a retest without hints.",
    },
    {
        "zh": "我的游戏在暂停后重开，偶尔会重复发奖励。请列出最短复现步骤、正常对照和每一步要检查的状态。",
        "en": "Restarting after a pause sometimes awards the same reward twice. Give a minimal reproduction, "
              "a control run and the state to check at each step.",
    },
]


def _readme(pack, catalog):
    rows = [f"| {pack['categories'][key]} | {'、'.join(names)} |" for key, names in catalog.items()]
    return "\n".join([
        f"# {TITLE['zh']}", "",
        "在 JiuwenSwarm 中启用插件，选中它后描述游戏、遇到的问题和已有记录。"
        "可以直接用下面的问题试用，也可以点名某一项技能。", "",
        "## 试一局", "",
        *(f"{i}. {prompt['zh']}" for i, prompt in enumerate(PROMPTS, 1)), "",
        "第一题可以用[第二波的两次部署](skills/tower-defense-waves/references/wave-two.md)核对。"
        "东路补塔后，西路漏一个，剩 4 金。西路升级后，东路漏一个，剩 2 金。"
        "两种方案的漏怪总数相同，下一波可用的钱和需要补防的位置都不同。", "",
        "## 按任务选技能", "",
        "| 任务 | 技能 |", "| --- | --- |", *rows, "",
        "## 使用条件", "",
        "设计推演和手工检查可以直接使用。技能中的资料路径以各自的 SKILL.md 所在目录为起点。"
        "示例脚本和配置供查阅或移植，插件不会自动运行它们。", "",
        "实际试玩需由宿主提供项目、浏览器或引擎及相应工具。若境的 play_game 等接口、游戏模板、"
        "Blender 和各小游戏平台开发工具需另备。没有运行记录时只列待测步骤，真人体验需独立观察。", "",
        f"来源为[若境 RuoJing]({pack['homepage']})的「{pack['name']}」第 {pack['version']} 版。"
        "技能按 [Apache-2.0](LICENSE) 授权，署名与设计参考见 [NOTICE](NOTICE)。", "",
    ]).encode()


def _skill_files(entry):
    path = entry["path"]
    if not re.fullmatch(r"skills/[a-z0-9-]+/[a-z0-9-]+", path):
        raise ValueError(f"无效的原创技能路径 {path}")
    folder = PACK / path
    # Keep the skill tree intact while dropping only the RuoJing category level.
    for pattern in ("SKILL.md", "references/*.md", "assets/*.json", "assets/*.js", "agents/openai.yaml"):
        for file in sorted(folder.glob(pattern)):
            if not file.resolve(strict=True).is_relative_to(PACK.resolve()):
                raise ValueError(f"技能文件超出原创包目录 {file}")
            yield file.relative_to(folder).as_posix(), file.read_bytes()


def build_package() -> bytes:
    pack = json.loads((PACK / "pack.json").read_text("utf-8"))
    if pack["id"] != "ruojing-craft" or pack["original"] is not True or pack["license"] != "Apache-2.0":
        raise ValueError("仅可打包若境原创技能集")
    skills, catalog, files = [], {}, {}
    for entry in pack["skills"]:
        category, slug = entry["path"].split("/")[1:]
        directory = f"skills/{slug}"
        content = dict(_skill_files(entry))
        text = content["SKILL.md"].decode("utf-8").replace("\r\n", "\n")
        header, sep, body = text.removeprefix("---\n").partition("\n---\n")
        meta = yaml.safe_load(header)
        if (not text.startswith("---\n") or not sep or not body.strip() or meta.get("name") != slug
                or not meta.get("description") or meta.get("kind") or f"{directory}/SKILL.md" in files):
            raise ValueError(f"技能名称重复或入口格式不符 {slug}")
        skills.append({"dir": f"./{directory}", "mode": "auto_list"})
        files.update({f"{directory}/{name}": data for name, data in content.items()})
        catalog.setdefault(category, []).append(f"[{entry['name']}]({directory}/SKILL.md)")
    description = {
        "zh": f"用 {len(skills)} 项原创技能设计游戏关卡、推演数值、打磨视听和操作，复盘首局并验证玩法改动。",
        "en": f"Use {len(skills)} original skills to design levels, balance mechanics, refine controls and audiovisual "
              "feedback, review the first minute of play and test changes.",
    }
    manifest = {
        "version": VERSION, "package_type": "plugin", "id": SLUG, "name": TITLE["zh"],
        "description": description["zh"], "category": "Design", "source": "local",
        "display_name": TITLE, "display_description": description, "tags": TAGS,
        "default_init_input": PROMPTS[0], "quick_inputs": PROMPTS,
        "avatar": "avatars/ruojing.png", "skills": skills,
    }
    hub = {
        "name": SLUG, "version": VERSION, "display_name": TITLE["zh"], "description": description["zh"],
        "runtime": {"type": "agent-plugin"},
        "metadata": {"author": "若境 RuoJing contributors", "tags": [tag["zh"] for tag in TAGS]},
    }
    files["manifest.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    files["README.md"] = _readme(pack, catalog)
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["NOTICE"] = (PACK / "NOTICE").read_bytes()
    files[manifest["avatar"]] = (ROOT / "web/public/logo.png").read_bytes()
    prefix = f"{SLUG}-{VERSION}"
    entries = {"plugin.yaml": yaml.safe_dump(hub, allow_unicode=True, sort_keys=False).encode()}
    entries.update({f"{SLUG}/{name}": data for name, data in files.items()})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(f"{prefix}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            if info.file_size > 50 * info.compress_size:
                raise ValueError(f"超过 Agentic Hub 单文件压缩比上限 {name}")
    return output.getvalue()


if __name__ == "__main__":
    raw = build_package()
    target = ROOT / "dist/openjiuwen" / f"{SLUG}-{VERSION}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    print(f"{target}\nSHA-256 {hashlib.sha256(raw).hexdigest()}")
