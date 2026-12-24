"""Agentic Hub client and immutable packages for Skills, experts and plugins.

The upstream server owns accounts, visibility and moderation. Packages are data:
this adapter never runs their installers, scripts or dependency commands.
"""
import asyncio
import hashlib
import io
import json
import re
import stat
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urljoin, urlsplit

import httpx
import yaml
from pydantic import Field, ValidationError

from . import __version__
from .capabilities import BROWSER_ENGINES, ROLE_IDS, SkillCapability, TeamInput, engineer_for
from .config import SkillMarketSettings
from .events import now
from .library import PluginInput, SkillInput
from .skillhub import SkillHubExport, export_skill_package
from .storage import _atomic_write

MAX_DOWNLOAD = 32 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
MAX_TEXT = 256 * 1024
MAX_PLUGIN_SKILLS = 32
TEXT_TYPES = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".rst"}
ASSET_FIELDS = {
    "asset_id", "name", "display_name", "short_desc", "detail_desc", "publisher_id", "publisher_name",
    "publisher_official", "plugin_type", "asset_type", "tags", "latest_version", "public_latest_version", "all_versions",
    "version", "visibility", "moderation_status", "version_moderation_status", "publish_result",
    "moderation_reject_reason", "version_moderation_reject_reason", "install_count", "update_time", "changelog",
}
EXPERT_TYPES = {"agent-template": "agent_template", "agent-group": "agent_group",
                "agent-expert": "agent_template", "agent-expert-group": "agent_group"}


class MarketPluginInput(PluginInput):
    """Allow larger text-only Hub bundles without changing local JSON or catalog defaults."""
    skills: list[SkillInput] = Field(min_length=1, max_length=MAX_PLUGIN_SKILLS)


class MarketError(ValueError):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def http_client():
    return httpx.AsyncClient(timeout=httpx.Timeout(45, connect=10), follow_redirects=False, trust_env=False)


def _segment(value):
    return quote(value, safe="")


def _url(value, *, query=False):
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username
                 and not parsed.password and not parsed.fragment and (query or not parsed.query)
                 and not any(ord(c) < 33 for c in value))
        parsed.port
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise MarketError("市场返回了无效的下载地址")
    return value


def _http_error(status, *, writing=False):
    messages = {
        401: "市场登录已过期或令牌无效，请在市场连接中重新配置用户令牌",
        403: "市场拒绝了此操作，请检查账号权限、资产可见性或审核状态",
        404: "市场接口或此版本不存在，请核对市场根地址和版本",
        409: "市场中已存在此版本，请核对发布结果或使用新版本号",
        422: "市场未接受此技能包或参数，请核对技能格式和版本信息",
        429: "市场请求过于频繁，请稍后重试",
    }
    message = messages.get(status, "市场服务暂时不可用")
    if writing and status >= 500:
        message += "；提交结果尚不确定，请先在“我的发布”核对，避免重复提交"
    return MarketError(message, 424 if status in {401, 403, 404, 409, 422, 429} else 502)


async def _read(response, limit):
    data = bytearray()
    async for chunk in response.aiter_bytes():
        data.extend(chunk)
        if len(data) > limit:
            raise MarketError("市场响应超过允许的大小")
    return bytes(data)


def _asset(data):
    if (not isinstance(data, dict) or not isinstance(data.get("asset_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", data["asset_id"])):
        raise MarketError("市场资产信息格式不兼容")
    result = {"asset_id": data["asset_id"]}
    for key in ASSET_FIELDS - {"asset_id"}:
        value = data.get(key)
        if key in {"tags", "all_versions"}:
            result[key] = [entry[:200] for entry in value[:200] if isinstance(entry, str)] if isinstance(value, list) else []
        elif key in {"install_count", "update_time"}:
            if type(value) in {int, float}:
                result[key] = value
        elif key == "publisher_official":
            result[key] = value is True
        elif isinstance(value, str):
            result[key] = value[:16000]
    if not result.get("plugin_type") and result.get("asset_type"):
        result["plugin_type"] = result["asset_type"]
    return result


class SkillMarket:
    def __init__(self, services):
        self.services = services
        self.config = SkillMarketSettings(**services.settings.section("skill_market"))
        self.base = self.config.base_url

    async def request(self, method, route, *, params=None, authenticated=True, headers=None, **kwargs):
        outgoing = {"User-Agent": f"RuoJing-Skill-Market/{__version__}", **(headers or {})}
        if authenticated and self.config.api_key:
            outgoing.update(Authorization="Bearer " + self.config.api_key,
                            **{"X-OAuth-Provider": self.config.oauth_provider})
        writing = method != "GET"
        try:
            async with http_client() as client:
                async with client.stream(method, self.base + "/api/v1" + route,
                                         params=params, headers=outgoing, **kwargs) as response:
                    if response.status_code not in {200, 201, 204}:
                        raise _http_error(response.status_code, writing=writing)
                    if response.status_code == 204:
                        return {}
                    raw = await _read(response, 4 * 1024 * 1024)
            payload = json.loads(raw)
            if not isinstance(payload, dict) or payload.get("code") not in {200, 201} or not isinstance(payload.get("data"), dict):
                raise MarketError("市场接口返回格式不兼容，请核对市场服务版本")
            return payload["data"]
        except httpx.HTTPError:
            suffix = "；提交结果尚不确定，请先在市场核对" if writing else "，请检查网络和市场地址"
            raise MarketError("无法连接市场" + suffix) from None
        except (json.JSONDecodeError, UnicodeError):
            raise MarketError("市场返回的不是有效 JSON，请填写市场根地址") from None

    async def account(self):
        if not self.config.api_key:
            raise MarketError("请先在市场连接中保存用户令牌", 422)
        data = await self.request("GET", "/auth/me")
        if not data.get("id"):
            raise MarketError("市场未返回有效的用户信息")
        return {key: data.get(key) for key in ("id", "login", "username", "name")}

    async def search(self, *, keyword="", plugin_type="", page=1, page_size=12, order_by="install_count", mine=False, asset_id=""):
        params = {"page": page, "page_size": page_size, "order_by": order_by, "desc": "true"}
        if keyword:
            params["search_keyword"] = keyword
        if plugin_type:
            params["plugin_type"] = plugin_type
        if asset_id:
            params["asset_id"] = asset_id
        if mine:
            params["publisher_id"] = str((await self.account())["id"])
        data = await self.request("GET", "/plugins", params=params)
        if not isinstance(data.get("items"), list) or not isinstance(data.get("total"), int):
            raise MarketError("市场列表格式不兼容")
        return {"items": [_asset(item) for item in data["items"][:page_size]],
                "total": data["total"], "page": page, "page_size": page_size}

    async def detail(self, asset_id, version):
        return _asset(await self.request("GET", "/plugins/" + _segment(asset_id) + "/versions/" + _segment(version)))

    async def download(self, asset_id, version):
        # Equipment uses the original archive served by Hub's web download.
        data = await self.request("GET", "/artifacts/" + _segment(asset_id),
                                  params={"version": version, "is_cli_download": "false"})
        checksum = str(data.get("checksum_sha256", "")).lower()
        if (data.get("asset_id") != asset_id or data.get("version") != version
                or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise MarketError("市场返回的版本或 SHA-256 信息不完整")
        size = data.get("file_size")
        if type(size) is not int or not 0 < size <= MAX_DOWNLOAD:
            raise MarketError("市场包大小无效或超过 32 MiB")
        url = _url(data.get("download_url", ""), query=True)
        try:
            # Presigned object-storage URLs never receive the market's credential.
            async with http_client() as client:
                for _ in range(5):
                    async with client.stream("GET", url) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            target = _url(urljoin(url, response.headers.get("location", "")), query=True)
                            if urlsplit(url).scheme == "https" and urlsplit(target).scheme != "https":
                                raise MarketError("下载地址发生不受支持的协议变更")
                            url = target
                            continue
                        if response.status_code != 200:
                            raise _http_error(response.status_code)
                        raw = await _read(response, MAX_DOWNLOAD)
                        break
                else:
                    raise MarketError("下载地址重定向次数过多")
        except httpx.HTTPError:
            raise MarketError("市场包下载失败，请检查网络后重试") from None
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != checksum:
            raise MarketError("市场包与市场声明的大小或 SHA-256 不一致，请重新获取")
        return data, raw

    async def preview(self, asset_id, version):
        metadata, raw = await self.download(asset_id, version)
        return {**inspect_package(raw, metadata.get("plugin_type") or metadata.get("asset_type"), version),
                "market_url": self.base, "asset_id": asset_id, "version": version,
                "sha256": metadata["checksum_sha256"].lower(), "file_size": len(raw)}

    async def install(self, asset_id, version, checksum, expected_version, *, kind="skill", expert=None):
        metadata, raw = await self.download(asset_id, version)
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise MarketError("市场包已变化，请重新预览后安装", 409)
        package = inspect_package(raw, metadata.get("plugin_type") or metadata.get("asset_type"), version)
        if not package["compatible"]:
            raise MarketError(package["reason"], 422)
        if package["kind"] != kind:
            raise MarketError("市场包类型与待安装内容不一致，请重新预览", 409)
        if (kind == "expert") != (expert is not None):
            raise MarketError("导入专家需要选择游戏引擎和成员角色", 422)
        source = {"market_url": self.base, "asset_id": asset_id, "version": version,
                  "sha256": checksum, "installed_at": now(), "locally_modified": False}
        library = self.services.library
        team = expert_team(package["equipment"], expert.engine, expert.roles) if expert else None
        _atomic_write(library.path.parent / "market_packages" / (checksum + ".zip"), raw)
        if kind == "skill":
            return library.install_market_skill(SkillInput(**package["skill"]),
                                                {**source, "skill_path": package["skill_path"]},
                                                package["references"], expected_version)
        equipment = package["equipment"]
        skills = []
        for entry in equipment["skills"]:
            skill = {**entry["skill"], "marketplace": {**source, "skill_path": entry["skill_path"]},
                     "references": entry["references"], "market_path": entry["market_path"]}
            if expert:
                skill["roles"] = [expert.roles[index] for index in entry["members"]]
            skills.append(skill)
        if team is not None:
            return library.install_market_team(team, source, skills, expected_version)
        plugin = MarketPluginInput(name=equipment["name"], description=equipment["description"], version=version,
                                   skills=[entry["skill"] for entry in equipment["skills"]])
        return library.install_plugin(plugin, market_source=source, market_skills=skills,
                                      expected_version=expected_version)

    async def updates(self):
        installed = [item for item in self.services.library.entries("skills")
                     if item.get("marketplace", {}).get("market_url") == self.base]
        semaphore = asyncio.Semaphore(4)

        async def one(skill):
            async with semaphore:
                try:
                    found = await self.search(asset_id=skill["marketplace"]["asset_id"], page_size=1)
                    asset = found["items"][0] if found["items"] else None
                    latest = (asset.get("public_latest_version") or asset.get("latest_version")) if asset else None
                    return {"skill_id": skill["id"], "asset": asset, "available_version": latest,
                            "changed": bool(latest and latest != skill["marketplace"]["version"]),
                            "error": "" if asset else "此资产已不可见或已下架"}
                except MarketError as error:
                    return {"skill_id": skill["id"], "asset": None, "available_version": None,
                            "changed": False, "error": str(error)}
        return await asyncio.gather(*(one(skill) for skill in installed))

    async def publish(self, spec: SkillHubExport, *, asset_id="", visibility="public", version_desc=""):
        return await self.publish_package(spec.filename, spec.version, publication_package(spec),
                                          asset_id=asset_id, visibility=visibility, version_desc=version_desc)

    async def publish_package(self, filename, version, raw, *, asset_id="", visibility="private", version_desc=""):
        if not self.config.api_key:
            raise MarketError("发布前请先配置市场用户令牌", 422)
        form = {"plugin_version": version, "version_desc": version_desc,
                "force": "false", "visibility": visibility}
        if asset_id:
            form["plugin_id"] = asset_id
        data = await self.request("POST", "/plugins", data=form,
                                  headers={"X-Checksum-SHA256": hashlib.sha256(raw).hexdigest()},
                                  files={"file": (filename, raw, "application/zip")})
        return {key: data.get(key) for key in ("asset_id", "plugin_id", "name", "version", "status",
                                              "publish_result", "visibility", "deduplicated")}

    async def delete_version(self, asset_id, version):
        if not self.config.api_key:
            raise MarketError("请先配置市场用户令牌", 422)
        return await self.request("DELETE", "/plugins/" + _segment(asset_id) + "/versions/" + _segment(version))


def _members(archive):
    members = archive.infolist()
    if len(members) > 1000 or sum(info.file_size for info in members) > MAX_EXPANDED:
        raise MarketError("市场包的文件数或解压后大小超过限制", 422)
    seen = set()
    for info in members:
        path = PurePosixPath(info.filename)
        name = path.as_posix().casefold()
        if (not info.filename or "\\" in info.filename or path.is_absolute() or ".." in path.parts
                or ":" in info.filename or any(ord(c) < 32 for c in info.filename)
                or name in seen or stat.S_ISLNK(info.external_attr >> 16)
                or info.flag_bits & 1):
            raise MarketError("市场包包含不支持的路径、重复条目或文件类型", 422)
        seen.add(name)
    return members


def _text(archive, entry):
    if entry.file_size > MAX_TEXT:
        raise ValueError(f"{entry.filename} 超出 256 KiB 的文本读取限制")
    return archive.read(entry).decode("utf-8-sig").strip()


def _import_skill(archive, files, path, *, enabled=False):
    text = _text(archive, files[path])
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, flags=re.S)
    if not match or len(match[1]) > 16384:
        raise ValueError("SKILL.md 缺少有效的 YAML 元数据")
    if any(isinstance(event, yaml.events.AliasEvent) for event in yaml.parse(match[1])):
        raise ValueError("Skill 元数据不支持 YAML 别名")
    metadata = yaml.safe_load(match[1])
    if not isinstance(metadata, dict):
        raise ValueError("Skill 元数据必须是对象")
    body = text[match.end():].strip()
    references = []
    for candidate, info in files.items():
        if candidate == path or not candidate.is_relative_to(path.parent):
            continue
        relative = candidate.relative_to(path.parent).as_posix()
        if candidate.suffix.lower() in TEXT_TYPES and info.file_size <= MAX_TEXT and len(relative) <= 200:
            try:
                _text(archive, info)
            except UnicodeError:
                continue
            references.append(relative)
    if references:
        listing = "\n".join("- " + name for name in references)
        body += "\n\n## 随包资料\n使用 use_skill 的 reference 参数按需读取以下路径：\n" + listing
    nested = metadata.get("metadata") if isinstance(metadata.get("metadata"), dict) else {}
    raw_caps = nested.get("ruojing-capabilities")
    capabilities = []
    if raw_caps is not None:
        if isinstance(raw_caps, str):
            try:
                raw_caps = json.loads(raw_caps)
            except ValueError:
                raise ValueError("Skill 元数据中的 ruojing-capabilities 不是有效的 JSON") from None
        if not isinstance(raw_caps, list):
            raise ValueError("Skill 元数据中的 ruojing-capabilities 必须是数组")
        try:
            capabilities = [SkillCapability.model_validate(item) for item in raw_caps]
        except ValidationError:
            raise ValueError("Skill 元数据中的 ruojing-capabilities 包含无效能力声明") from None
    try:
        skill = SkillInput(name=metadata.get("display_name") or metadata.get("name"),
                           description=metadata.get("description"), instructions=body,
                           capabilities=capabilities, enabled=enabled)
    except ValidationError:
        raise ValueError("Skill 需提供名称、简介和指令。名称最多 80 字、简介 300 字、指令及资料目录合计 8000 字，且能力声明不能重复") from None
    return {"skill": skill.model_dump(exclude={"expected_version"}), "skill_path": files[path].filename,
            "references": references}


def _manifest(archive, files, path, package_type):
    try:
        document = json.loads(_text(archive, files[path]))
    except (KeyError, json.JSONDecodeError):
        raise ValueError(f"缺少有效的 {path}") from None
    if not isinstance(document, dict):
        raise ValueError(f"{path} 应为 JSON 对象")
    declared = document.get("package_type") or document.get("packageType")
    if declared not in (package_type, package_type.replace("_", "-")):
        raise ValueError(f"{path} 的包类型与市场类型不符")
    return document


def _localized(*values):
    for value in values:
        if isinstance(value, dict):
            value = next((value[key] for key in ("zh", "zh-CN", "en")
                          if isinstance(value.get(key), str) and value[key].strip()), "")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _package_path(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("市场包使用了无效的文件路径")
    value = value.strip().replace("\\", "/")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in value or any(ord(c) < 32 for c in value):
        raise ValueError("市场包使用了包外路径")
    return path


def _persona(archive, files, root, manifest):
    spec = manifest.get("persona")
    directory = root / _package_path(spec.get("dir", "persona") if isinstance(spec, dict) else "persona")
    rules = root / "AGENT.md"
    paths = [path for path in sorted(files) if path.is_relative_to(directory) and path.suffix.lower() == ".md"
             and path != rules and not path.stem.casefold().startswith(("readme", "license"))
             and (directory != root or path.parent == root)]
    texts = [_text(archive, files[path]) for path in ([rules] if rules in files else []) + paths]
    result = "\n\n".join(text for text in texts if text)
    if not result or len(result) > 3000:
        raise ValueError("每位专家需包含 1 至 3000 字的角色指令")
    return result


def _equipment(archive, files, kind, package_type, version, notes):
    manifests = sorted((path for path in files if path.name == "manifest.json"), key=lambda path: len(path.parts))
    if not manifests or (len(manifests) > 1 and len(manifests[0].parts) == len(manifests[1].parts)):
        raise ValueError("市场包需包含唯一的顶层 manifest.json")
    root = manifests[0].parent
    manifest = _manifest(archive, files, manifests[0], package_type)
    name = _localized(manifest.get("display_name"), manifest.get("displayName"), manifest.get("name"), manifest.get("id"))
    description = _localized(manifest.get("display_description"), manifest.get("displayDescription"), manifest.get("description"))
    if not name or not description or len(name) > 80 or len(description) > 300:
        raise ValueError("市场包需提供名称和简介，最多分别为 80 字和 300 字")
    members, sources = [], [(root, manifest, None)]
    instructions = ""
    if kind == "expert":
        if package_type == "agent_group":
            instructions = _localized(manifest.get("instruction"))
            agents = manifest.get("agents")
            if not isinstance(agents, list) or not 1 <= len(agents) <= len(ROLE_IDS):
                raise ValueError("专家团清单缺少有效的成员目录")
            names = [_package_path(agent) for agent in agents]
            if len(set(names)) != len(names) or any(len(agent.parts) != 1 for agent in names):
                raise ValueError("专家团清单的成员目录无效或重复")
            for index, agent in enumerate(names):
                folder = root / "agents" / agent
                member = _manifest(archive, files, folder / "manifest.json", "agent_template")
                label = _localized(member.get("display_name"), member.get("displayName"), member.get("name"), agent.name)
                members.append({"name": label[:80], "lead": agent.name == "leader",
                                "instructions": _persona(archive, files, folder, member)})
                sources.append((folder, member, index))
        else:
            members.append({"name": name, "lead": False, "instructions": _persona(archive, files, root, manifest)})
            sources[0] = (root, manifest, 0)
        if len(instructions) > 8000:
            raise ValueError("专家团协作说明超出 8000 字")

    max_skills = MAX_PLUGIN_SKILLS if kind == "plugin" else 20
    indexed = {}
    for folder, document, member_index in sources:
        specs = document.get("skills", [])
        if not isinstance(specs, list):
            raise ValueError("市场包的 skills 清单格式不兼容")
        for spec in specs:
            directory = _package_path(spec.get("dir") if isinstance(spec, dict) else spec)
            if isinstance(spec, str) and len(directory.parts) == 1:
                path = folder / "skills" / directory / "SKILL.md"
                if path not in files:
                    path = folder / directory / "SKILL.md"
            else:
                path = folder / directory / "SKILL.md"
            if path not in indexed:
                if len(indexed) >= max_skills:
                    raise ValueError(f"每个市场包最多可导入 {max_skills} 个 Skill")
                try:
                    entry = _import_skill(archive, files, path, enabled=True)
                except (KeyError, ValueError, yaml.YAMLError) as error:
                    reason = "找不到声明的 SKILL.md" if isinstance(error, KeyError) else str(error)
                    notes.append(f"跳过 {path} · {reason}")
                    continue
                indexed[path] = {**entry, "market_path": path.relative_to(root).as_posix(), "members": []}
            if member_index is not None and member_index not in indexed[path]["members"]:
                indexed[path]["members"].append(member_index)
    skills = list(indexed.values())
    if kind == "plugin":
        if not skills:
            raise ValueError("此插件没有可导入的文本 Skill，可下载完整包")
        MarketPluginInput(name=name, description=description, version=version, skills=[entry["skill"] for entry in skills])
    if any(document.get(key) for _, document, _ in sources
           for key in ("tools", "rails", "mcps", "mcp", "connectors", "hooks", "workflow")):
        notes.append("随包工具、连接器、钩子和工作流需要九问运行时。")
    return {"name": name, "description": description, "instructions": instructions, "members": members, "skills": skills}


def expert_team(equipment, engine, roles):
    members = equipment["members"]
    if len(roles) != len(members) or len(set(roles)) != len(roles):
        raise MarketError("请为每位专家选择不同的若境角色", 422)
    assigned = dict(zip(roles, (member["instructions"] for member in members)))
    required = ["producer", engineer_for(engine), "qa"]
    if engine in BROWSER_ENGINES:
        required.append("playtester")
    for role in required:
        assigned.setdefault(role, "")
    try:
        return TeamInput(name=equipment["name"], description=equipment["description"], engine=engine,
                         instructions=equipment["instructions"],
                         members=[{"role": role, "instructions": text} for role, text in assigned.items()])
    except ValidationError:
        raise MarketError("请选择与游戏引擎匹配的若境角色", 422) from None


def inspect_package(raw, plugin_type, version="1.0.0"):
    result = {"compatible": False, "reason": "", "skill": None, "skill_path": "",
              "references": [], "files": [], "notes": [], "kind": None, "equipment": None}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files = {PurePosixPath(info.filename): info for info in _members(archive) if not info.is_dir()}
            result["files"] = [info.filename for info in files.values()]
            if plugin_type == "skill":
                candidates = [path for path in files if path.name == "SKILL.md"]
                if len(candidates) != 1 or files[candidates[0]].file_size > MAX_TEXT:
                    raise ValueError("需要且只能包含一个不超过 256 KiB 的 SKILL.md")
                result.update(kind="skill", **_import_skill(archive, files, candidates[0]))
            elif plugin_type in EXPERT_TYPES:
                result.update(kind="expert", equipment=_equipment(archive, files, "expert", EXPERT_TYPES[plugin_type],
                                                                  version, result["notes"]))
            elif plugin_type in {"agent-plugin", "plugin"}:
                result.update(kind="plugin", equipment=_equipment(archive, files, "plugin", "plugin", version,
                                                                  result["notes"]))
            else:
                raise ValueError("此资产需要九问运行时，可下载完整包")
            if any(path.suffix.lower() in {".py", ".js", ".mjs", ".sh", ".ps1", ".bat", ".exe"} for path in files):
                result["notes"].append("随包脚本和程序保留在原始 ZIP 中，若境只读取指令和文本资料。")
            result["compatible"] = True
    except (zipfile.BadZipFile, zlib.error, UnicodeError, RuntimeError, NotImplementedError, yaml.YAMLError, RecursionError):
        raise MarketError("无法读取市场 ZIP 或其中的配置，请在市场检查原始包", 422) from None
    except MarketError:
        raise
    except ValueError as error:
        result["reason"] = str(error)
    return result


def read_market_reference(root: Path, skill: dict, reference: str):
    source = skill.get("marketplace", {})
    checksum = source.get("sha256", "")
    if reference not in skill.get("references", []) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("Skill 资料不在本次运行冻结的版本中")
    raw = (root / "market_packages" / (checksum + ".zip")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError("Skill 资料包校验失败")
    target = (PurePosixPath(source["skill_path"]).parent / reference).as_posix()
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            info = archive.getinfo(target)
            if info.file_size > MAX_TEXT:
                raise ValueError("Skill 资料超过大小限制")
            return archive.read(info).decode("utf-8-sig")
    except (KeyError, zipfile.BadZipFile, UnicodeError):
        raise ValueError("Skill 资料包中没有可读取的此版本资料") from None


def publication_package(spec: SkillHubExport):
    output = io.BytesIO()
    manifest = {"name": spec.slug, "version": spec.version, "display_name": spec.skill.name,
                "description": spec.skill.description, "runtime": {"type": "skill"},
                "metadata": {"author": spec.author, "tags": ["game-development", "ruojing", *spec.skill.engines]}}
    with zipfile.ZipFile(io.BytesIO(export_skill_package(spec))) as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        info = zipfile.ZipInfo(spec.slug + "/plugin.yaml", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        target.writestr(info, yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False).encode("utf-8"))
    return output.getvalue()
