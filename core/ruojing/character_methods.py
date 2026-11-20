"""Stage methods describe capabilities, independently of artifact contracts."""
from typing import Literal

Tool = Literal["blender", "web", "tripo", "meshy", "ue", "unity", "other"]
Route = Literal["refined", "quick", "free"]
TOOLS = {"blender": "Blender", "web": "网页 / Python", "tripo": "Tripo", "meshy": "Meshy",
         "ue": "Unreal Engine", "unity": "Unity", "other": "其他工具（含 Maya / Mixamo）"}
PRODUCTION = ["materials", "proportions", "rigging", "animation", "avatar"]
METHODS = [
    dict(id="image_agent", tool="other", label="图片编辑服务", stages=["references"], modes=["agent"], requires=["llm", "image_reference"]),
    dict(id="model_agent", tool="other", label="所选 AI3D 服务", stages=["candidates"], modes=["agent"], requires=["llm", "model3d"]),
    dict(id="blender", tool="blender", label="Blender", stages=PRODUCTION, modes=["agent", "manual", "external"], requires=["llm", "blender", "blender_live"]),
    dict(id="web", tool="web", label="工作台 / Python", stages=["references", "candidates", "materials", "proportions", "animation", "avatar"], modes=["manual", "external"], requires=[]),
    dict(id="tripo", tool="tripo", label="Tripo", stages=["candidates", "rigging"], modes=["agent", "manual", "external"], requires=["llm", "tripo"]),
    dict(id="meshy", tool="meshy", label="Meshy", stages=["candidates", "rigging"], modes=["agent", "manual", "external"], requires=["llm", "meshy"]),
    dict(id="ue", tool="ue", label="UE 导入及动作验证", stages=["animation"], modes=["manual", "external"], requires=[]),
    dict(id="unity", tool="unity", label="Unity 导入及动作验证（需 glTFast）", stages=["animation"], modes=["manual", "external"], requires=[]),
    dict(id="other", tool="other", label=TOOLS["other"], stages=["references", "candidates", *PRODUCTION], modes=["manual", "external"], requires=[]),
]
METHOD_MAP = {method["id"]: method for method in METHODS}
# 各工具导回 GLB 时的设置；交接说明和工具面板共用同一份文字，导回后以实测为准
EXPORT_NOTES = {
    "ue": "UE 内部使用厘米、Z 向上。只做导入与动作验证、没有改模型时，直接登记已确认的 GLB；需要从 UE 重新导出时，用 glTF Exporter 导出 .glb，"
          "导出缩放按厘米转米（0.01）设置，连同动画序列一起导出，动作命名 idle / walk。",
    "unity": "Unity 使用米、Y 向上的左手坐标系，导入 GLB 需要 glTFast 包。只做导入与动作验证、没有改模型时，直接登记已确认的 GLB；"
             "重新导出时，所用导出包是否带出蒙皮和动画因版本而异，导回后以导入检查的实测为准，动作命名 idle / walk。",
    "other": "导出单个 .glb：单位米、Y 向上、贴图内嵌、不使用 Draco / Meshopt 压缩；骨架和动作阶段要带蒙皮和名为 idle / walk 的动作。"
             "Maya 默认厘米，导出时换算为米；Mixamo 只提供 FBX，需先转换为 GLB 并把动作合并到同一个文件。",
}
REPAIR_NOTE = "导回后工作台会实测单位、轴向、落地和动作名；常见导出错误可在导入检查中修复并另存为新尝试，原文件不改。朝向无法自动判断，需人工确认。"


def default_method(version, stage):
    if stage == "references":
        return "image_agent"
    if stage == "candidates":
        return "model_agent"
    if version.get("route", "refined") == "quick":
        if stage == "rigging":
            return version["provider"] if version["provider"] in {"tripo", "meshy"} else "other"
        return "web"
    return "blender" if version.get("route", "refined") == "refined" else "other"


def method_options(stage, capabilities):
    methods = [{**method, "requires": [key for key in method["requires"] if not (method["id"] == "blender" and stage == "animation" and key == "blender_live")]} for method in METHODS]
    return [{**method, "export_notes": EXPORT_NOTES.get(method["tool"], ""), "availability": {mode: dict(available=not (missing := [key for key in method["requires"]
               if not capabilities.get(key)]) if mode == "agent" else True,
               missing=missing if mode == "agent" else []) for mode in method["modes"]}}
            for method in methods if stage in method["stages"]]


def project_file(result):
    """Old working_file records always mean Blender; other tools never use that alias."""
    value = result.get("project_file")
    if value:
        return value
    working = result.get("working_file")
    return {"tool": "blender", **working} if working else None


def approved_project(approval):
    if approval.get("project_file"):
        return approval["project_file"]
    if approval.get("working_asset_id"):
        return dict(tool="blender", asset_id=approval["working_asset_id"], sha256=approval["working_sha256"])
    return None


def requires_blender(version, result):
    source = project_file(result)
    return version.get("route", "refined") == "refined" or result.get("tool") == "blender" or bool(source and source["tool"] == "blender")


def fingerprints(result):
    source = project_file(result)
    return dict(model=result["outputs"][0]["sha256"], working=source["sha256"] if source else None)
