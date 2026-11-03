"""Agentic Hub HTTP client and immutable, local Skill packages.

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
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urljoin, urlsplit

import httpx
import yaml
from pydantic import ValidationError

from . import __version__
from .config import SkillMarketSettings
from .events import now
from .library import SkillInput
from .skillhub import SkillHubExport, export_skill_package
from .storage import _atomic_write

MAX_DOWNLOAD = 32 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
MAX_TEXT = 256 * 1024
TEXT_TYPES = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".rst"}
ASSET_TYPES = {"skill", "swarmskill", "agent-plugin", "agent-connector", "agent-expert", "agent-expert-group"}
ASSET_FIELDS = {
    "asset_id", "name", "display_name", "short_desc", "detail_desc", "publisher_id", "publisher_name",
    "publisher_official", "plugin_type", "tags", "latest_version", "public_latest_version", "all_versions",
    "version", "visibility", "moderation_status", "version_moderation_status", "publish_result",
    "moderation_reject_reason", "version_moderation_reject_reason", "install_count", "update_time", "changelog",
}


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
        data = await self.request("GET", "/artifacts/" + _segment(asset_id),
                                  params={"version": version, "is_cli_download": "true"})
        checksum = str(data.get("checksum_sha256", "")).lower()
        if (data.get("asset_id") != asset_id or data.get("version") != version
                or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise MarketError("市场返回的版本或 SHA-256 信息不完整")
        size = data.get("file_size")
        if type(size) is not int or not 0 < size <= MAX_DOWNLOAD:
            raise MarketError("技能包大小无效或超过 32 MiB")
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
            raise MarketError("技能包下载失败，请检查网络后重试") from None
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != checksum:
            raise MarketError("技能包与市场声明的大小或 SHA-256 不一致，请重新获取")
        return data, raw

    async def preview(self, asset_id, version):
        metadata, raw = await self.download(asset_id, version)
        return {**inspect_package(raw, metadata.get("plugin_type")),
                "market_url": self.base, "asset_id": asset_id, "version": version,
                "sha256": metadata["checksum_sha256"].lower(), "file_size": len(raw)}

    async def install(self, asset_id, version, checksum, expected_version):
        metadata, raw = await self.download(asset_id, version)
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise MarketError("技能包已变化，请重新预览后安装", 409)
        package = inspect_package(raw, metadata.get("plugin_type"))
        if not package["compatible"]:
            raise MarketError(package["reason"], 422)
        source = {"market_url": self.base, "asset_id": asset_id, "version": version,
                  "sha256": checksum, "skill_path": package["skill_path"], "installed_at": now(),
                  "locally_modified": False}
        directory = self.services.library.path.parent / "market_packages"
        directory.mkdir(parents=True, exist_ok=True)
        _atomic_write(directory / (checksum + ".zip"), raw)
        return self.services.library.install_market_skill(SkillInput(**package["skill"]), source,
                                                         package["references"], expected_version)

    async def updates(self):
        installed = [item for item in self.services.library.skills()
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
        if not self.config.api_key:
            raise MarketError("发布前请先配置市场用户令牌", 422)
        raw = publication_package(spec)
        form = {"plugin_version": spec.version, "version_desc": version_desc,
                "force": "false", "visibility": visibility}
        if asset_id:
            form["plugin_id"] = asset_id
        data = await self.request("POST", "/plugins", data=form,
                                  headers={"X-Checksum-SHA256": hashlib.sha256(raw).hexdigest()},
                                  files={"file": (spec.filename, raw, "application/zip")})
        return {key: data.get(key) for key in ("asset_id", "plugin_id", "name", "version", "status",
                                              "publish_result", "visibility", "deduplicated")}

    async def delete_version(self, asset_id, version):
        if not self.config.api_key:
            raise MarketError("请先配置市场用户令牌", 422)
        return await self.request("DELETE", "/plugins/" + _segment(asset_id) + "/versions/" + _segment(version))


def _members(archive):
    members = archive.infolist()
    if len(members) > 1000 or sum(info.file_size for info in members) > MAX_EXPANDED:
        raise MarketError("技能包的文件数或解压后大小超过限制", 422)
    seen = set()
    for info in members:
        path = PurePosixPath(info.filename)
        if (not info.filename or "\\" in info.filename or path.is_absolute() or ".." in path.parts
                or ":" in info.filename or any(ord(c) < 32 for c in info.filename)
                or info.filename.casefold() in seen or stat.S_ISLNK(info.external_attr >> 16)
                or info.flag_bits & 1):
            raise MarketError("技能包包含不支持的路径、重复条目或文件类型", 422)
        seen.add(info.filename.casefold())
    return members


def inspect_package(raw, plugin_type):
    result = {"compatible": False, "reason": "", "skill": None, "skill_path": "",
              "references": [], "files": [], "notes": []}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = _members(archive)
            result["files"] = [info.filename for info in members if not info.is_dir()]
            if plugin_type != "skill":
                result["reason"] = "此资产需要上游运行协议，目前可下载完整包，不能直接作为若境 Skill 安装"
                return result
            candidates = [info for info in members if not info.is_dir() and PurePosixPath(info.filename).name == "SKILL.md"]
            if len(candidates) != 1 or candidates[0].file_size > MAX_TEXT:
                result["reason"] = "需要且只能包含一个不超过 256 KiB 的 SKILL.md"
                return result
            entry = candidates[0]
            text = archive.read(entry).decode("utf-8-sig")
            match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, flags=re.S)
            if not match or len(match[1]) > 16384:
                result["reason"] = "SKILL.md 缺少有效的 YAML 元数据"
                return result
            # Frontmatter is scalar metadata; aliases and tagged objects have no role here.
            if any(isinstance(event, yaml.events.AliasEvent) for event in yaml.parse(match[1])):
                raise MarketError("Skill 元数据不支持 YAML 别名", 422)
            metadata = yaml.safe_load(match[1])
            if not isinstance(metadata, dict):
                raise MarketError("Skill 元数据必须是对象", 422)
            body = text[match.end():].strip()
            base = PurePosixPath(entry.filename).parent
            references = []
            has_scripts = False
            for info in members:
                candidate = PurePosixPath(info.filename)
                if info.is_dir() or candidate == PurePosixPath(entry.filename) or not candidate.is_relative_to(base):
                    continue
                relative = candidate.relative_to(base).as_posix()
                if candidate.suffix.lower() in TEXT_TYPES and info.file_size <= MAX_TEXT and len(relative) <= 200:
                    try:
                        archive.read(info).decode("utf-8-sig")
                    except UnicodeError:
                        continue
                    references.append(relative)
                elif candidate.suffix.lower() in {".py", ".js", ".mjs", ".sh", ".ps1", ".bat", ".exe"}:
                    has_scripts = True
            if references:
                listing = "\n".join("- " + name for name in references)
                body += "\n\n## 随包资料\n使用 use_skill 的 reference 参数按需读取以下路径：\n" + listing
            if has_scripts:
                result["notes"].append("包中有脚本或程序。安装仅加载指令和文本资料，不安装依赖、不执行随包程序；原文件保留在 ZIP 中。")
            result.update(skill_path=entry.filename, references=references)
            skill = SkillInput(name=metadata.get("display_name") or metadata.get("name"),
                               description=metadata.get("description"), instructions=body,
                               enabled=False, activation="on_demand")
            result.update(compatible=True, skill=skill.model_dump(exclude={"expected_version"}))
    except (zipfile.BadZipFile, UnicodeError, RuntimeError, NotImplementedError, yaml.YAMLError, RecursionError):
        raise MarketError("无法读取技能 ZIP 或 SKILL.md，请在市场检查原始包", 422) from None
    except ValidationError:
        result["reason"] = "此 Skill 超出若境内容限制：名称 80 字、描述 300 字、正文及资料目录合计 8000 字；可下载后适配"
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
