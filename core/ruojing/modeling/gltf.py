"""纯 Python 读写 .glb 的 JSON 块：给动画剪辑改名、做绑骨验收，不依赖 Blender。"""
import json
import struct

MAGIC, JSON_CHUNK, BIN_CHUNK = b"glTF", 0x4E4F534A, 0x004E4942


class GLBError(ValueError):
    pass


def read_glb(data: bytes) -> tuple[dict, bytes | None]:
    if len(data) < 20 or data[:4] != MAGIC:
        raise GLBError("不是 glb 文件")
    _, total = struct.unpack_from("<II", data, 4)
    offset, document, binary = 12, None, None
    while offset + 8 <= min(total, len(data)):
        length, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8:offset + 8 + length]
        if kind == JSON_CHUNK and document is None:
            document = json.loads(chunk.decode("utf-8"))
        elif kind == BIN_CHUNK and binary is None:
            binary = chunk
        offset += 8 + length
    if document is None:
        raise GLBError("glb 缺少 JSON 块")
    return document, binary


def write_glb(document: dict, binary: bytes | None) -> bytes:
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    chunks = struct.pack("<II", len(text), JSON_CHUNK) + text
    if binary is not None:
        binary += b"\0" * (-len(binary) % 4)
        chunks += struct.pack("<II", len(binary), BIN_CHUNK) + binary
    return MAGIC + struct.pack("<II", 2, 12 + len(chunks)) + chunks


def animation_names(data: bytes) -> list[str]:
    return [a.get("name", "") for a in read_glb(data)[0].get("animations", [])]


def rename_animations(data: bytes, names: list[str]) -> bytes:
    """按 glTF 中的顺序把动画剪辑改成标准动作名；段数对不上说明服务商返回的不是请求的动作。"""
    document, binary = read_glb(data)
    animations = document.get("animations", [])
    if len(animations) != len(names):
        raise GLBError(f"文件里有 {len(animations)} 段动画，但请求了 {len(names)} 个动作（{'、'.join(names)}）")
    for animation, name in zip(animations, names):
        animation["name"] = name
    return write_glb(document, binary)


def rig_report(data: bytes) -> dict:
    """绑骨验收用的确定性数据：骨骼数与每段剪辑的时长、通道数（时长取自采样器输入访问器的 max）。"""
    document, _ = read_glb(data)
    accessors = document.get("accessors", [])
    clips = []
    for animation in document.get("animations", []):
        duration = 0.0
        for sampler in animation.get("samplers", []):
            accessor = accessors[sampler["input"]] if sampler.get("input", -1) < len(accessors) else {}
            duration = max(duration, float((accessor.get("max") or [0])[0]))
        clips.append(dict(name=animation.get("name", ""), duration=round(duration, 3),
                          channels=len(animation.get("channels", []))))
    bones = max((len(skin.get("joints", [])) for skin in document.get("skins", [])), default=0)
    return dict(skinned=bones > 0, bones=bones, clips=clips)
