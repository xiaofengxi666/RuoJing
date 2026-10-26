"""Offline GLB container and dependency checks, without reading or fetching referenced URIs."""
import hashlib
import struct
from pathlib import Path

from .gltf import BIN_CHUNK, JSON_CHUNK, MAGIC, GLBError, read_glb


def _document(data: bytes) -> dict:
    if len(data) < 20 or data[:4] != MAGIC:
        raise GLBError("不是完整的 GLB 文件")
    version, total = struct.unpack_from("<II", data, 4)
    if version != 2 or total != len(data):
        raise GLBError("GLB 版本或声明长度无效")
    offset, kinds = 12, []
    while offset < total:
        if offset + 8 > total:
            raise GLBError("GLB 块头不完整")
        length, kind = struct.unpack_from("<II", data, offset)
        if length % 4 or offset + 8 + length > total:
            raise GLBError("GLB 块长度无效或数据被截断")
        kinds.append(kind)
        offset += 8 + length
    if not kinds or kinds[0] != JSON_CHUNK or kinds.count(JSON_CHUNK) != 1 or kinds.count(BIN_CHUNK) > 1:
        raise GLBError("GLB 必须以唯一 JSON 块开头，且最多包含一个二进制块")
    document, _ = read_glb(data)
    if not isinstance(document, dict) or not isinstance(document.get("asset"), dict):
        raise GLBError("GLB 缺少有效的 asset 元数据")
    if document["asset"].get("version") != "2.0":
        raise GLBError("仅能检查 glTF 2.0 文档")
    return document


def audit_glb(path: Path) -> dict:
    """Count distinct external buffer/image URIs; unsupported extensions remain explicitly unknown."""
    result = dict(asset_sha256=None, external_assets=None, external_asset_uris=[],
                  dependency_scope="GLB buffers[*].uri / images[*].uri；不访问外部地址，未验证自定义扩展依赖",
                  checks={}, errors=[], warnings=[])
    try:
        data = path.read_bytes()
        result["asset_sha256"] = hashlib.sha256(data).hexdigest()
        document = _document(data)
    except (OSError, ValueError, RecursionError) as error:
        result["checks"] = {"glb_container": {"status": "failed"},
                            "external_assets": {"status": "unknown", "reason": "GLB 无法读取或解析"}}
        result["errors"].append(dict(kind="glb_container", detail=str(error)))
        return result
    result["checks"]["glb_container"] = {"status": "passed"}
    uris, extensions = set(), set()
    try:
        for field in ("buffers", "images"):
            entries = document.get(field, [])
            if not isinstance(entries, list):
                raise GLBError(f"{field} 必须是数组")
            for item in entries:
                if not isinstance(item, dict):
                    raise GLBError(f"{field} 包含无效条目")
                if "uri" not in item:
                    continue
                uri = item["uri"]
                if not isinstance(uri, str) or not uri.strip():
                    raise GLBError(f"{field} 包含无效 URI")
                if not uri.lower().startswith("data:"):
                    uris.add(uri)
        for field in ("extensionsUsed", "extensionsRequired"):
            entries = document.get(field, [])
            if not isinstance(entries, list) or any(not isinstance(name, str) for name in entries):
                raise GLBError(f"{field} 必须是扩展名数组")
            extensions.update(entries)
        pending = [document]
        while pending:
            item = pending.pop()
            if isinstance(item, dict):
                if "extensions" in item:
                    if not isinstance(item["extensions"], dict):
                        raise GLBError("extensions 必须是对象")
                    extensions.update(item["extensions"])
                pending.extend(value for key, value in item.items() if key != "extras")
            elif isinstance(item, list):
                pending.extend(item)
    except (ValueError, RecursionError) as error:
        result["external_asset_uris"] = sorted(uris)
        result["checks"]["external_assets"] = {"status": "failed" if uris else "unknown",
                                                "detected_count": len(uris), "reason": str(error)}
        result["errors"].append(dict(kind="dependency_scan", detail=str(error)))
        return result
    result["external_asset_uris"] = sorted(uris)
    result["external_assets"] = None if extensions else len(uris)
    status = "failed" if uris else "unknown" if extensions else "passed"
    result["checks"]["external_assets"] = {"status": status, "detected_count": len(uris)}
    if uris:
        result["errors"].append(dict(kind="external_assets", detail=f"检测到 {len(uris)} 个外部资源引用，不能确认单文件交付完整"))
    if extensions:
        result["unverified_extensions"] = sorted(extensions)
        result["checks"]["external_assets"]["reason"] = "标准资源引用已扫描，但扩展的自定义依赖未检查"
        result["warnings"].append(dict(kind="extension_dependencies", detail="存在未验证扩展，外部依赖总数未知"))
    return result
