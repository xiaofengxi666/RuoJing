"""Package four RuoJing tools as separate JiuwenSwarm plugins."""
import ast
import hashlib
import io
import json
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "integrations/ruojing-agent-plugins"
OUTPUT = ROOT / "dist/openjiuwen"
VERSION = "0.1.0"
PRODUCTS = ("gamebalance", "visualqa", "agentmemory", "agentbudget")
REUSE = {
    "visualqa": ("visual_diff.py", ("luma_ssim",)),
    "agentmemory": ("retrieval.py", ("tokens", "rank")),
}


def runtime(name):
    # Reuse pure Core functions without shipping its application or any project settings.
    parts = [(SOURCE / "common.py").read_text("utf-8")]
    if name in REUSE:
        module, names = REUSE[name]
        source = (ROOT / "core/ruojing" / module).read_text("utf-8")
        functions = {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body
                     if isinstance(node, ast.FunctionDef) and node.name in names}
        parts.extend(functions[key] for key in names)
    parts.append((SOURCE / f"{name}.py").read_text("utf-8"))
    code = "\n\n".join(parts)
    ast.parse(code)
    return code.encode()


def bilingual(pair):
    zh, en = pair
    return dict(zh=zh, en=en)


def bundle(name):
    if name not in PRODUCTS:
        raise ValueError(name)
    slug = "ruojing-" + name
    spec = json.loads((SOURCE / "catalog.json").read_text("utf-8"))[name]
    title, description = bilingual(spec["title"]), bilingual(spec["description"])
    prompts = [bilingual(pair) for pair in spec["prompts"]]
    tags = [bilingual(pair) for pair in spec["tags"]]
    tool = {"file": "./plugin.py", "class": spec["class"], "display_name": title,
            "display_description": description}
    manifest = dict(version=VERSION, package_type="plugin", id=slug, name=title["zh"],
                    description=description["zh"], category="Engineering", source="local",
                    display_name=title, display_description=description, avatar="icon.png",
                    tags=tags, quick_inputs=prompts, default_init_input=prompts[0],
                    skills=[{"dir": "./skills/" + slug, "mode": "auto_list"}], tools=[tool])
    if name == "agentbudget":
        manifest["rails"] = [{"file": "./plugin.py", "class": "AgentBudgetRail",
                              "display_name": bilingual(["运行限额", "Invocation limits"]),
                              "display_description": bilingual(["统计模型用量并在触发限额或异常时终止任务。",
                                                                "Account for usage and stop on limits or errors."])}]
    metadata = dict(name=slug, version=VERSION, display_name=title["zh"], description=description["zh"],
                    runtime={"type": "agent-plugin"},
                    metadata={"author": "若境 RuoJing contributors", "tags": [t["zh"] for t in tags]})
    instructions = (SOURCE / f"{name}.md").read_text("utf-8")
    front = yaml.safe_dump(dict(name=slug, description=description["zh"]), allow_unicode=True, sort_keys=False)
    readme = (f"# {title['zh']} {VERSION}\n\n{description['zh']}\n\n"
              f"在 JiuwenSwarm 安装并启用本插件，选中插件后发送「{prompts[0]['zh']}」\n\n"
              "需要支持原生 Tool 和 Skill 的 openJiuwen 宿主、Python 3.11+ 和 jsonschema 4。"
              "依赖清单供宿主管理员检查，插件不会安装软件。\n\n"
              + instructions + "\n## 许可与来源\n\n[若境 RuoJing](https://atomgit.com/xiaofengxi/RuoJing) · "
              "[Apache-2.0](LICENSE) · [署名](NOTICE)\n")
    notice = (f"{title['en']}\nCopyright 2026 若境 RuoJing contributors\nApache-2.0\n"
              "https://atomgit.com/xiaofengxi/RuoJing\n")
    if name in REUSE:
        notice += "Includes RuoJing functions from core/ruojing/" + REUSE[name][0] + "\n"
    files = {
        "manifest.json": (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode(),
        "icon.png": (ROOT / "web/public/logo.png").read_bytes(),
        "README.md": readme.encode(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "NOTICE": notice.encode(),
        "plugin.py": runtime(name),
        "requirements.txt": ("jsonschema>=4.18,<5\n" + ("Pillow>=10\n" if name == "visualqa" else "")).encode(),
        f"skills/{slug}/SKILL.md": ("---\n" + front + "---\n\n" + instructions).encode(),
    }
    entries = {"plugin.yaml": yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True).encode()}
    entries.update({f"{slug}/{path}": data for path, data in files.items()})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, data in sorted(entries.items()):
            member = zipfile.ZipInfo(f"{slug}-{VERSION}/{path}", date_time=(2026, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED)
            if member.file_size > 50 * member.compress_size:
                raise ValueError(f"Agentic Hub 文件压缩比超过 50 倍 {path}")
    return buffer.getvalue()


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    releases = {f"ruojing-{name}-{VERSION}.zip": bundle(name) for name in PRODUCTS}
    hashes = []
    for filename, data in releases.items():
        (OUTPUT / filename).write_bytes(data)
        hashes.append(f"{hashlib.sha256(data).hexdigest()}  {filename}")
        print(filename, len(data))
    (OUTPUT / "native-toolkit-SHA256SUMS.txt").write_bytes(("\n".join(hashes) + "\n").encode())
