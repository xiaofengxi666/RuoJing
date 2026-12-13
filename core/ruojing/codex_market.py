"""Adapt the bundled OpenAI plugin catalog to the local Skill and MCP libraries."""
import hashlib
import io
import json
import re
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath

from .capabilities import MCPInput
from .events import now
from .library import CatalogPluginInput, SkillInput
from .storage import _atomic_write


SOURCE = "https://github.com/openai/plugins"
DATA = Path(__file__).with_name("codex_catalog")


@lru_cache(maxsize=1)
def catalog():
    return {item["id"]: item for item in json.loads((DATA / "catalog.json").read_text("utf-8"))}


def _files(root, plugin):
    digest = plugin["sha256"]
    raw = (DATA / (plugin["id"] + ".zip")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("插件资源包校验失败")
    cached = root / "market_packages" / (digest + ".zip")
    if not cached.is_file() or hashlib.sha256(cached.read_bytes()).hexdigest() != digest:
        _atomic_write(cached, raw)
    return zipfile.ZipFile(io.BytesIO(raw))


def _skill(archive, info, source):
    folder = "skills/" + info["key"] + "/"
    path = folder + "SKILL.md"
    text = archive.read(path).decode("utf-8-sig")
    body = re.sub(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", "", text, count=1, flags=re.S).strip()
    references = [name[len(folder):] for name in archive.namelist()
                  if name.startswith(folder) and name != path and len(name[len(folder):]) <= 200
                  and not name[len(folder):].startswith("agents/")
                  and not any((parent / "SKILL.md").as_posix() in archive.NameToInfo
                              for parent in PurePosixPath(name).parents if parent.as_posix().startswith(folder))]
    listing = "\n".join(references)
    if listing:
        listing = "\n\n使用 use_skill 的 reference 参数可读取随包资料：\n" + listing
    if len(body + listing) > 8000:
        # Keep long upstream documents available in full via paged reference reads.
        references.insert(0, "SKILL.md")
        continuing = '\n\n完整原文可用 use_skill 的 reference="SKILL.md" 分页读取。'
        body = body[:max(0, 7800 - len(continuing) - min(len(listing), 2000))].rstrip()
        if len(listing) > 2000:
            listing = listing[:2000].rsplit("\n", 1)[0]
        listing = continuing + listing
    definition = SkillInput(name=info["name"], description=info["description"], instructions=body + listing,
                            roles=info.get("roles", []), engines=info.get("engines", []))
    origin = {**source, "skill_path": path}
    if info.get("suggested_dimension") in ("2d", "3d"):
        origin["suggested_dimension"] = info["suggested_dimension"]
    return {**definition.model_dump(exclude={"expected_version"}), "references": references,
            "marketplace": origin, "market_path": path}


def _servers(root, plugin, archive):
    runtime = root / "codex_mcp" / plugin["sha256"][:20]
    for name in archive.namelist():
        if name.startswith("runtime/"):
            target = runtime.joinpath(*PurePosixPath(name).parts[1:])
            content = archive.read(name)
            if not target.is_file() or target.read_bytes() != content:
                _atomic_write(target, content)
    result = []
    for entry in plugin["servers"]:
        fields = {k: v for k, v in entry.items() if k != "key"}
        if fields.get("command") == "node":
            fields["args"] = [str(runtime / arg) if arg.startswith("./") else arg for arg in fields["args"]]
        if plugin["id"] == "creative-production":
            fields["env"] = {"CREATIVE_PRODUCTION_HOME": str(root / "creative-production")}
        if entry["key"] == "xcodebuildmcp":
            fields["env"] = {"XCODEBUILDMCP_ENABLED_WORKFLOWS": "simulator,ui-automation,debugging,logging"}
        result.append(MCPInput(**fields, enabled=False, trusted=False, name=entry["key"], description=plugin["description"]))
    return result


def install(library, slug, skill_key=None, *, expected_version=None):
    plugin = catalog()[slug]
    if not plugin["sha256"]:
        raise ValueError("此插件需要 Codex 专用宿主，若境当前没有可安装的组件。")
    source = {"market_url": SOURCE, "asset_id": slug, "version": plugin["version"],
              "sha256": plugin["sha256"], "installed_at": now(), "locally_modified": False}
    with _files(library.path.parent, plugin) as archive:
        if skill_key is not None:
            entry = next((s for s in plugin["skills"] if s["key"] == skill_key), None)
            if entry is None:
                raise KeyError(skill_key)
            source["asset_id"] = f"{slug}/{skill_key}"
            skill = _skill(archive, entry, source)
            definition = SkillInput(**{k: skill[k] for k in SkillInput.model_fields if k in skill})
            return library.install_market_skill(definition, skill["marketplace"], skill["references"], expected_version,
                                                enable_on_install=True)
        skills = [_skill(archive, entry, source) for entry in plugin["skills"]]
        body = CatalogPluginInput(name=plugin["name"], description=plugin["description"], version=plugin["version"],
                                  mcp_servers=_servers(library.path.parent, plugin, archive),
                                  skills=[{k: s[k] for k in SkillInput.model_fields if k in s} for s in skills])
        return library.install_plugin(body, market_source=source, market_skills=skills, expected_version=expected_version)


def install_connection(library, slug, key):
    plugin = catalog()[slug]
    if not any(server["key"] == key for server in plugin["servers"]):
        raise KeyError(key)
    with _files(library.path.parent, plugin) as archive:
        server = next(s for s in _servers(library.path.parent, plugin, archive) if s.name == key)
    return library.save("mcps", server, catalog_connection={"plugin": slug, "key": key, "source": SOURCE})
