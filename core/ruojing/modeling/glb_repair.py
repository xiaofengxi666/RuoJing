"""导回模型的常见导出问题：诊断与修复。

只在场景根上加一层变换节点、给动作改名；不重写顶点、蒙皮、逆绑定矩阵和贴图，原文件不动。
脸朝哪边无法由数据判断，修复后仍需人工确认朝向。"""
import hashlib
import math
import struct

from .glb_measurement import Geometry, Unmeasurable, validate_glb
from .gltf import GLBError, write_glb

STAGES = ("proportions", "rigging", "animation")
RIG_STAGES = ("rigging", "animation")
STANDARD = ("idle", "walk")
GROUND_TOLERANCE = .025
# 目标单位是米：0.01 = 按厘米导出（大 100 倍），0.001 = 毫米，100 = 小 100 倍
FACTORS = (1., .01, .001, 100.)
UNIT_HINTS = {.01: "约为目标的 100 倍，常见于按厘米导出", .001: "约为目标的 1000 倍，常见于按毫米导出", 100.: "约为目标的 1/100"}
Z_UP_TO_Y_UP = (-math.sqrt(.5), 0., 0., math.sqrt(.5))  # 绕 X 轴 −90°：(x, y, z) → (x, z, −y)
ALIASES = {"idle": ("idle", "stand", "待机", "站立"), "walk": ("walk", "行走", "走路")}


def _frame(dimensions, height_m, tolerance):
    """返回 (竖直轴, 单位系数)。Y 轴能对上目标身高时不判为轴向错误；只有 Z 向尺寸超过 Y 向才考虑 Z 向上。"""
    axes = (1, 2) if dimensions[2] > dimensions[1] else (1,)
    for axis in axes:
        for factor in FACTORS:
            if abs(dimensions[axis] * factor - height_m) <= tolerance:
                return axis, factor
    for factor in FACTORS[1:]:
        # 身高本身也不对时仍能认出单位
        for axis in axes:
            if .5 <= dimensions[axis] * factor / height_m <= 2:
                return axis, factor
    return 1, 1.


def plan(model, height_m, stage):
    """根据实测结果列出可自动修复的问题。model 为 Geometry.measure() 的结果，绑骨阶段另带 clips。"""
    result = dict(fixes=[], remaining=[], clips=[], needs=[], suggested={})
    if stage not in STAGES:
        return result
    tolerance = max(.02, height_m * .02)
    dimensions, low = model["dimensions_m"], model["min_m"]
    axis, factor = _frame(dimensions, height_m, tolerance)
    if factor != 1:
        result["fixes"].append(dict(id="units", title="单位",
            detail=f"实测高 {dimensions[axis]:.3f}，{UNIT_HINTS[factor]}；整体缩放 {factor:g}"))
    if axis == 2:
        result["fixes"].append(dict(id="up_axis", title="轴向", detail="模型沿 Z 轴站立；绕 X 轴旋转 −90° 改为 Y 向上"))
    if abs(low[axis] * factor) > GROUND_TOLERANCE:
        result["fixes"].append(dict(id="ground", title="落地", detail=f"最低点在 {low[axis] * factor:.3f} m；整体平移使脚底落到 Y=0"))
    height = dimensions[axis] * factor
    if abs(height - height_m) > tolerance:
        result["remaining"].append(f"身高约 {height:.3f} m，与目标 {height_m:.3f} m 不符，且不是常见的单位或轴向错误；请在比例阶段调整")
    if stage in RIG_STAGES:
        result["clips"] = [dict(index=index, **clip) for index, clip in enumerate(model.get("clips", []))]
        valid = [clip for clip in result["clips"] if clip["duration"] > 0 and clip["channels"]]
        candidates = [clip for clip in valid if clip["name"] not in STANDARD]
        for name in STANDARD:
            count = sum(clip["name"] == name for clip in valid)
            if count > 1:
                result["remaining"].append(f"有多段名为 {name} 的动作，请在来源工具中只保留一段")
            elif not count:
                result["needs"].append(name)
                matches = [clip["index"] for clip in candidates if any(alias in clip["name"].lower() for alias in ALIASES[name])]
                if len(matches) == 1:
                    result["suggested"][name] = matches[0]
        if len(set(result["suggested"].values())) != len(result["suggested"]):
            result["suggested"] = {}  # 同一段动作同时像 idle 和 walk，交给用户选
        if len(candidates) < len(result["needs"]):
            result["remaining"].append("文件里没有足够的有效动作可改名为 " + " / ".join(result["needs"]))
        elif result["needs"]:
            result["fixes"].append(dict(id="clip_names", title="动作名",
                detail="缺少标准动作名 " + "、".join(result["needs"]) + "；将所选动作改名，关键帧不变"))
        if not model["skinned_meshes"]:
            result["remaining"].append("模型没有蒙皮骨架，改名或变换无法补出绑骨")
        if not model["skinned_meshes"] or len(candidates) < len(result["needs"]):
            result["fixes"] = []  # 修完也成不了本阶段的产物，不提供半截修复
    return result


def repair_glb(source, target, *, height_m, stage, clips=None, expected_sha256=None):
    """按诊断结果写出修复后的新 GLB。没有可修复项、或还缺必要输入时报错且不写文件。"""
    if stage not in STAGES:
        raise GLBError("此阶段不提供导入修复")
    snapshot = source.read_bytes()
    if expected_sha256 is not None and hashlib.sha256(snapshot).hexdigest() != expected_sha256:
        raise GLBError("修复来源在读取期间已改变，请重新导入")
    try:
        geometry = Geometry(snapshot)
        del snapshot
        model = geometry.measure()
        if stage in RIG_STAGES:
            model["clips"] = geometry.clips()
    except Unmeasurable as error:
        raise GLBError("压缩模型无法离线修复，请先解压后导回：" + str(error)) from None
    except GLBError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError, struct.error) as error:
        raise GLBError("模型数据无法读取：" + str(error)[:300]) from None
    doc = geometry.doc
    if "VRMC_vrm" in doc.get("extensions", {}):
        raise GLBError("VRM 请在来源工具中修正后重新导出")
    found = plan(model, height_m, stage)
    fixes = {fix["id"]: fix for fix in found["fixes"]}
    applied = []
    chosen = {**found["suggested"], **(clips or {})}
    if "clip_names" in fixes:
        if not set(chosen) <= set(found["needs"]):
            raise GLBError("只能为缺少的标准动作指定来源")
        if missing := [name for name in found["needs"] if name not in chosen]:
            raise GLBError("请选择要作为 " + " / ".join(missing) + " 的动作")
        usable = {clip["index"]: clip for clip in found["clips"] if clip["duration"] > 0 and clip["channels"] and clip["name"] not in STANDARD}
        if not set(chosen.values()) <= usable.keys() or len(set(chosen.values())) != len(chosen):
            raise GLBError("所选动作无效或重复，请为每个标准动作选择不同的有效剪辑")
        for name, index in chosen.items():
            doc["animations"][index]["name"] = name
            applied.append(dict(id="clip_names", detail=f"动作「{usable[index]['name'] or '第 %d 段' % (index + 1)}」改名为 {name}"))
    elif clips:
        raise GLBError("没有可改名的标准动作，不需要指定来源")
    if fixes.keys() & {"units", "up_axis", "ground"}:
        axis, factor = _frame(model["dimensions_m"], height_m, max(.02, height_m * .02))
        scenes = doc.get("scenes", [])
        if len(scenes) > 1:
            raise GLBError("文件包含多个场景，请只导出角色所在的场景")
        roots = list(scenes[0].get("nodes", [])) if scenes else [index for index in geometry.active_nodes() if index not in geometry.parents]
        # 根变换对静态网格和蒙皮网格都成立：骨骼是场景根的后代，世界矩阵一起被左乘，动作通道只写骨骼自身的局部变换
        wrapper = dict(name="RuoJingImportFix", children=roots, scale=[factor] * 3,
                       translation=[0., -factor * model["min_m"][axis], 0.])
        if axis == 2:
            wrapper["rotation"] = list(Z_UP_TO_Y_UP)
        doc["nodes"].append(wrapper)
        if scenes:
            scenes[0]["nodes"] = [len(doc["nodes"]) - 1]
        else:
            doc["scenes"], doc["scene"] = [dict(nodes=[len(doc["nodes"]) - 1])], 0
        applied.extend(dict(id=key, detail=fixes[key]["detail"]) for key in ("units", "up_axis", "ground") if key in fixes)
    if not applied:
        raise GLBError("没有可自动修复的问题" + ("：" + "；".join(found["remaining"]) if found["remaining"] else ""))
    target.write_bytes(write_glb(doc, geometry.binary))
    validation = validate_glb(target, height_m, stage)
    # 关节不在场景层级内等情况下根变换不会生效；以修复后的实测为准，不把没修好的文件交出去
    again = {fix["id"] for fix in plan(validation["model"], height_m, stage)["fixes"]} if "model" in validation else {"unreadable"}
    if again & ({item["id"] for item in applied} | {"unreadable"}):
        target.unlink()
        raise GLBError("修复后复测仍有同样的问题，请在来源工具中修正后重新导出")
    return dict(applied=applied, remaining=found["remaining"], validation=validation)
