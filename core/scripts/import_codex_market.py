"""Build the offline studio catalog from an openai/plugins ZIP (Pillow, PyYAML and PyMuPDF)."""
import argparse
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path, PurePosixPath

import yaml
from PIL import Image, ImageChops


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "core/ruojing/codex_catalog"
ICONS = ROOT / "web/public/codex-plugins"
TEXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".rst"}
# Only workflows supported by the studio are offered for installation.
SELECTION = {
    "daybreak-red-team": set(), "codex-security": set(),
    "boltz-api-cli": {"boltz-check-status", "boltz-cli-setup", "boltz-small-molecule-adme"},
    "life-science-research": {"clinicaltrials-skill", "ncbi-pmc-skill", "efo-ontology-skill", "ncbi-clinicaltables-skill"},
    "ngs-analysis": {"ngs-fastq-qc", "scrna-seq-qc"},
}
GROUPS = {
    "Developer Tools": "开发工具", "Creativity": "内容创作", "Productivity": "效率提升",
    "Communication": "效率提升", "Education & Research": "调研分析", "Scientific Research": "调研分析",
    "Data & Analytics": "数据分析", "Finance": "数据分析", "Business & Operations": "效率提升",
}


def archive_bytes(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, content in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def prompts(value):
    return [entry.strip() for entry in (value if isinstance(value, list) else [value])
            if isinstance(entry, str) and entry.strip()][:3]


def read_yaml(raw):
    try:
        data = yaml.safe_load(raw)
        return data if isinstance(data, dict) else {}
    except yaml.YAMLError:
        return {}


def portable_skill(archive, path, prefix, files, translations):
    key = path[len("skills/"):-len("/SKILL.md")]
    source = archive.read(prefix + path).decode("utf-8-sig")
    head = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", source, re.S)
    meta = read_yaml(head[1]) if head else {}
    config = str(PurePosixPath(path).parent / "agents/openai.yaml")
    interface = read_yaml(archive.read(prefix + config)).get("interface", {}) if config in files else {}
    title = interface.get("display_name") or meta.get("name") or key
    desc = interface.get("short_description") or meta.get("description") or title
    examples = prompts(interface.get("default_prompt"))
    if key in translations:
        title, desc, *examples = translations[key]
    return {"key": key, "name": str(title)[:80], "description": " ".join(str(desc).split())[:300],
            "prompts": examples}


def adapt_game_studio(archive, prefix, package, skills):
    methods = json.loads(Path(__file__).with_name("game-studio-skills.json").read_text("utf-8"))
    if set(methods) != {skill["key"] for skill in skills}:
        raise ValueError("Game Studio 技能清单已变更，请核对若境适配内容")
    for skill in skills:
        key = skill["key"]
        method = methods[key]
        folder = f"skills/{key}/"
        path = folder + "SKILL.md"
        upstream = package[path]
        # use_skill reads relative to this installed skill, even when installed on its own.
        # Include the cited shared documents and their companion sheets within that scope.
        pending = set(re.findall(r"\.\./\.\./references/([\w-]+\.md)\b", upstream.decode("utf-8-sig")))
        copied = set()
        while pending:
            name = pending.pop()
            relative = "references/" + name
            content = archive.read(prefix + relative)
            package[folder + relative] = content
            copied.add(name)
            companions = re.findall(r"(?:`|\]\()(?:\./)?([\w-]+\.md)(?=[`#)])", content.decode("utf-8-sig"))
            pending.update(set(companions) - copied)

        settings = {"roles": method["roles"], "engines": method["engines"]}
        if "suggested_dimension" in method:
            settings["suggested_dimension"] = method["suggested_dimension"]
        skill.update(settings)
        head = yaml.safe_dump({"name": key, "description": skill["description"], **settings},
                              allow_unicode=True, sort_keys=False)
        steps = "\n".join(f"{i}. {step}" for i, step in enumerate(method["steps"], 1))
        body = (f"# {skill['name']}\n\n{steps}\n\n"
                f"本方法由若境依据 OpenAI Game Studio 的 {key}（MIT）适配。"
                "upstream.md 保留上游原文。用 use_skill 的 reference 参数读取本技能列出的资料。"
                "原文的 ../../references/ 对应这里的 references/。涉及引擎或工具的示例以当前工程配置为准。\n")
        package[folder + "upstream.md"] = upstream
        package[path] = f"---\n{head}---\n\n{body}".encode("utf-8")


def save_icon(archive, prefix, relative, slug):
    raw = archive.read(prefix + relative)
    if relative.lower().endswith(".svg"):
        import pymupdf
        with pymupdf.open(stream=raw, filetype="svg") as document:
            page = document[0]
            scale = 128 / max(page.rect.width, page.rect.height)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True)
            raw = pixmap.tobytes("png")
    with Image.open(io.BytesIO(raw)) as source:
        img = source.convert("RGBA")
        white = Image.new("RGB", img.size, "white")
        white.paste(img, mask=img.getchannel("A"))
        contrast = ImageChops.difference(white, Image.new("RGB", img.size, "white")).convert("L")
        bounds = contrast.point(lambda n: 255 if n > 12 else 0).getbbox()
        if bounds:
            img = img.crop(bounds)
        img.thumbnail((128, 128), Image.Resampling.LANCZOS)
        icon = f"{slug}.webp"
        img.save(ICONS / icon, "WEBP", lossless=True)
        return icon


def build_plugin(archive, prefix, slug, category, zh):
    files = {i.filename[len(prefix):]: i for i in archive.infolist()
             if i.filename.startswith(prefix) and not i.is_dir()}
    manifest = json.loads(archive.read(prefix + ".codex-plugin/plugin.json"))
    interface = manifest.get("interface", {})
    allowed = SELECTION.get(slug)
    paths = sorted(p for p in files if p.startswith("skills/") and p.endswith("/SKILL.md"))
    selected = [p for p in paths if allowed is None or p.split("/")[1] in allowed]
    translations = {k[len(slug)+1:]: v for k, v in zh["skills"].items() if k.startswith(slug + "/")}
    skills = [portable_skill(archive, p, prefix, files, translations) for p in selected]
    roots = {PurePosixPath(p).parent for p in paths}
    selected_roots = {PurePosixPath(p).parent for p in selected}
    package = {}
    for relative, info in files.items():
        path = PurePosixPath(relative)
        if ".." in path.parts or path.is_absolute() or "\\" in relative:
            raise ValueError(f"Invalid archive member: {relative}")
        owner = next((parent for parent in path.parents if parent in roots), None)
        license_file = path.name.lower().split(".")[0] in {"license", "notice", "copying"}
        if license_file or (owner in selected_roots and path.suffix.lower() in TEXT
                            and "scripts" not in path.parts and info.file_size <= 256 * 1024):
            content = archive.read(info)
            try:
                content.decode("utf-8-sig")
            except UnicodeDecodeError:
                continue
            package[relative] = content

    servers, notes = [], []
    if slug == "game-studio":
        adapt_game_studio(archive, prefix, package, skills)
        notes.append("技能按若境的引擎和专家分工加载。Web 工程使用现有 Canvas 或本地 three.js，DSL 工程从 .rj 源码实现。各技能附上游原文和可离线读取的专项资料。")
    configs = json.loads(archive.read(prefix + ".mcp.json"))["mcpServers"] if ".mcp.json" in files else {}
    for key, config in configs.items():
        if config.get("url", "").startswith("https://"):
            servers.append({"key": key, "url": config["url"], "transport": "http"})
        elif slug in {"creative-production", "data-analytics"}:
            for relative in files:
                if (relative.startswith(("mcp/", "assets/", "skills/produce/helpers/moodboards/assets/mood-board-app/"))
                        or relative == ".codex-plugin/plugin.json"):
                    package["runtime/" + relative] = archive.read(prefix + relative)
            servers.append({"key": key, "transport": "stdio", "command": "node", "args": config["args"]})
        elif slug == "build-ios-apps":
            servers.append({"key": key, "transport": "stdio", "command": "npx", "args": config["args"]})
            notes.append("模拟器连接需要 macOS、Xcode 和 Node.js。")
        elif slug == "openai-developers":
            notes.append("API 密钥确认工具依赖 Codex 的交互授权，可在若境使用开发技能。")
    if allowed == set():
        notes.append("此插件依赖 Codex 专用运行环境。")
    elif len(selected) < len(paths):
        notes.append(f"若境收录此包的 {len(selected)} 项查询与分析技能。")
    if ".app.json" in files:
        notes.append("Codex 应用连接器需要在原宿主授权。" if not servers else
                     "若境通过 MCP 单独连接服务，可在连接设置中填写服务方签发的凭据。")
    if any("/scripts/" in p for p in files) and skills:
        notes.append("技能正文与随包文本资料可按需读取。涉及外部 CLI 或脚本的步骤需准备相应工具。")
    icon = None
    candidates = [interface.get("logo"), interface.get("composerIcon")]
    candidates.extend(sorted(p for p in files if p.endswith("/assets/icon-large.svg")))
    for candidate in candidates:
        if not candidate:
            continue
        relative = candidate.removeprefix("./")
        if relative in files and PurePosixPath(relative).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".svg"}:
            icon = save_icon(archive, prefix, relative, slug)
            break
    description = zh["plugins"].get(slug) or interface.get("shortDescription") or manifest["description"]
    version = str(manifest.get("version", "1.0"))
    author = interface.get("developerName") or manifest.get("author", {}).get("name") or slug
    package["SOURCE.json"] = json.dumps({"source": "https://github.com/openai/plugins", "directory": f"plugins/{slug}",
                                        "version": version, "author": author, "license": manifest.get("license")}, indent=2)
    digest = None
    if skills or servers:
        raw = archive_bytes(package)
        digest = hashlib.sha256(raw).hexdigest()
        (DATA / (slug + ".zip")).write_bytes(raw)
    group = GROUPS.get(category, "其他")
    if slug in {"figma", "magicpath", "product-design", "canva"}:
        group = "界面设计"
    if slug in {"build-web-data-visualization", "data-analytics", "mixpanel-headless", "posthog"}:
        group = "数据分析"
    return {"id": slug, "name": interface.get("displayName") or slug, "author": author, "version": version,
            "description": description, "category": group, "icon": icon, "license": manifest.get("license", ""),
            "prompts": zh["examples"].get(slug) or prompts(interface.get("defaultPrompt")), "notes": notes, "skills": skills, "servers": servers,
            "sha256": digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    zh = json.loads(Path(__file__).with_name("codex-market-zh.json").read_text("utf-8"))
    DATA.mkdir(parents=True, exist_ok=True)
    ICONS.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.archive) as archive:
        market = next(name for name in archive.namelist() if name.endswith(".agents/plugins/marketplace.json"))
        root = market.removesuffix(".agents/plugins/marketplace.json")
        entries = {}
        for filename in ["marketplace", "api_marketplace"]:
            for item in json.loads(archive.read(root + f".agents/plugins/{filename}.json"))["plugins"]:
                if item["source"]["source"] == "local":
                    entries[item["name"]] = item
        catalog = []
        for slug, item in sorted(entries.items()):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug) or item["source"]["path"].removeprefix("./") != f"plugins/{slug}":
                raise ValueError(f"Invalid local plugin: {slug}")
            catalog.append(build_plugin(archive, root + f"plugins/{slug}/", slug, item.get("category"), zh))
    (DATA / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")
    print(f"{len(catalog)} plugins, {sum(len(p['skills']) for p in catalog)} skills, "
          f"{sum(len(p['servers']) for p in catalog)} MCP connections")


if __name__ == "__main__":
    main()
