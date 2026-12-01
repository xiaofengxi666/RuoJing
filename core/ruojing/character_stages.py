"""Character-production stages: actual artifacts first, creator approval between stages."""
import json


def slot(id, label, kind="model", select=False):
    return dict(id=id, label=label, kind=kind, select=select)


STAGES = [
    dict(id="references", title="多视图参考", short="参考图", role="artist", requires=["llm", "image_reference"],
         description="先统一角色设计，再分别检查头部、身体和整体比例。",
         slots=[*[slot(f"{part}_{view}", f"{label} · {direction}", "image")
                  for part, label in (("head", "头部"), ("body", "身体"))
                  for view, direction in (("front", "正面"), ("left", "左侧"), ("right", "右侧"), ("back", "背面"))],
                *[slot(f"proportion_{view}", f"全身比例 · {direction}", "image")
                  for view, direction in (("front", "正面"), ("right", "右侧"), ("back", "背面"))]],
         checks=["发型、服装、配饰与原图一致", "不同方向的造型和配色一致", "身体姿态与头身比例可用于建模"]),
    dict(id="candidates", title="头身候选", short="模型候选", role="modeler", requires=["llm", "model3d"],
         description="头部和身体分别生成候选；浏览模型后，各选一个进入下一步。",
         slots=[slot("head", "头部候选", select=True), slot("body", "身体候选", select=True)],
         checks=["已旋转检查头部与身体的正面、侧面和背面", "轮廓和细节符合参考图", "已明确选定一个头部与一个身体"]),
    dict(id="materials", title="部件与纹理", short="部件纹理", role="modeler", requires=["llm", "blender", "blender_live"],
         description="在 Blender 中整理部件、UV 和材质，保留可编辑工程。",
         slots=[slot("model", "材质与部件模型")],
         checks=["头发、头部、服装与配饰分组合理", "UV、贴图和透明边缘没有明显错误", "材质效果与参考一致，已查看可编辑工程"]),
    dict(id="proportions", title="比例调整", short="比例调整", role="modeler", requires=["llm", "blender", "blender_live"],
         description="对照三视图修正头身关系、接缝、身高和脚底位置。",
         slots=[slot("model", "比例确认模型")],
         checks=["正面与侧面的头身比例合适", "头颈接缝、肢体位置和脚底正确", "已检查目标身高与模型尺度"]),
    dict(id="rigging", title="骨架与权重", short="骨架权重", role="modeler", requires=["llm", "blender", "blender_live"],
         description="完成骨架和蒙皮，保留已确认的网格、UV 与材质。",
         slots=[slot("model", "带骨架与动作的模型")],
         checks=["模型有可用骨架和蒙皮", "肩、肘、髋、膝等关节变形可接受", "头发和衣服没有明显穿插或异常拉伸"]),
    dict(id="animation", title="动作检查与交付", short="动作交付", role="modeler", requires=["llm", "blender"],
         description="检查 idle / walk 动作，确认后交付 GLB 与 Blender 工程。",
         slots=[slot("model", "最终角色模型")],
         checks=["已播放并检查待机与行走动作", "循环、脚底接触和各视角没有明显异常", "已确认最终外观和交付文件"]),
]
AVATAR_STAGE = dict(id="avatar", title="表情、物理与 VRM 交付", short="VRM 交付", role="modeler",
    requires=["llm", "blender", "blender_live"],
    description="保留已确认模型，补齐表情、摆动骨骼与碰撞体，导出 MToon 材质的 VRM 1.0。",
    slots=[{**slot("model", "VRM 角色"), "format": "vrm"}],
    checks=["已检查 MToon、贴图、透明度和轮廓", "已测试眨眼、张嘴及其他已制作表情", "已开关物理并轻推模型，检查头发、服装或配饰响应", "已播放动作并确认关节、碰撞和变形", "已核对作者、使用条件与 VRM 交付文件"])
ALL_STAGES = [*STAGES, AVATAR_STAGE]
STAGE_MAP = {stage["id"]: stage for stage in ALL_STAGES}


def workflow_stages(delivery="glb"):
    return ALL_STAGES if delivery == "vrm" else STAGES


def stage_spec(stage, route="refined", *, imported_parts=False):
    spec = STAGE_MAP[stage]
    if imported_parts and stage == "materials":
        return {**spec, "title": "分件装配", "short": "分件装配", "requires": [],
                "description": "标记部件与覆盖关系，多视角检查贴合和材质，再确认装配模型。",
                "checks": ["已从正面、侧面和背面检查装配轮廓", "已核对素体、衣物和配饰的层次与贴合", "已检查材质、UV 和内嵌贴图"]}
    if route == "refined" or stage in {"references", "candidates"}:
        return spec
    descriptions = dict(materials="拼装已选头身并整理材质，交付贴图内嵌的 GLB。工程文件可选。",
        proportions="从确认的 GLB 继续，检查头身关系、接缝、目标身高和脚底位置。",
        rigging="使用所选工具或服务完成真实骨架、蒙皮和 idle / walk。",
        animation="在工作台播放并检查 idle / walk，完成测量与人工确认后交付 GLB。",
        avatar="从已确认 GLB 继续，检查真实表情与摆动链并导出 VRM 1.0。")
    checks = [c.replace("材质效果与参考一致，已查看可编辑工程", "材质效果与参考一致，已检查实际交付模型") for c in spec["checks"]]
    if stage == "animation":
        checks.append("已在待机和行走中检查头颈接缝，没有明显开裂或错位")
    return {**spec, "description": descriptions[stage], "requires": [], "checks": checks}

INSTRUCTIONS = {
    "references": "先用 view_image 观察原图并归纳统一设计。调用 generate_image 时必须传 reference_asset_id，将原始参考图作为实际图片编辑输入，保留角色身份、发型、服装、配饰和配色。局部修改时可使用 previous_outputs 中对应图片为编辑输入，同时对照原图。制作头部和 T/A 姿态身体各四个方向，以及全身正面、右侧、背面比例图，共 11 张独立图片资产。头部含头发，身体保留脖子。左右以角色自身为准。每个槽位使用独立图片；不可把同一张图登记为多个方向。用 view_image 逐张比对一致性；接口不支持参考编辑时明确停止，不退回文生图。",
    "candidates": "只使用已经人工确认的参考。按指定 candidate_count 为头部、身体分别生成候选 GLB，调用 generate_3d_model 并明确传 provider。Meshy 使用 image_asset_ids 传入同一部位已确认的正、右、背、左四方向图；其他服务使用 image_asset_id 传入已确认正面图并在限制里说明单图输入，其他视图用于观察比对。不要混合头部和身体图片，不宣称调用了 Smart Mesh、四边面或特定面数接口。登记全部候选，选择权留给用户；不自动挑一个继续组装。",
    "materials": "使用 Blender 实时工具，先查看现有场景，在自己的集合中导入用户选定的头部与身体，保留其他场景内容。按头发、头部、上半身、下半身、配饰整理部件，整理 UV、材质和纹理连接，保留透明度。需要补贴图时可用 generate_image；实际分辨率必须如实报告，不能把放大图片称为新增 4K 细节。不要用基础体替代原模型。保存本阶段独立 .blend，导出新的 GLB，并 review_model 对照原图检查。",
    "proportions": "从上阶段冻结的 Blender 工程副本继续，结合已确认比例三视图调整头身比例、头颈接缝和目标总高度。glTF 尺寸使用米、Y 向上；Blender 使用米、Z 向上。保持纹理、UV 和分组，保存新的 .blend 和 GLB，使用正面与侧面截图检查；不要只改变网页预览缩放。",
    "rigging": "从已确认比例工程副本继续，建立人形骨架、蒙皮与权重，添加 idle 和 walk 命名动画。可调用已配置的 rig_and_animate 获取骨架/动作，但必须检查生成前后网格、纹理、UV，不盲目覆盖已确认造型；必要时在 Blender 中转移骨架和权重。检查关节、头发与衣服变形，保存独立 .blend 和带 skin、idle、walk 的 GLB。物理、表情、VRM 并非本流程的默认交付，未实现时明确说明。",
    "animation": "只检查当前已确认的带骨架模型。用 review_animation 检查实际 idle / walk 采样帧，必要时用 Blender 修正并导出新版本；未修改可沿用上阶段已确认模型与工程。记录真实检查的动作、视角与限制，不用静态预览声称物理或动态质量通过。提交可播放的 GLB 与可编辑 .blend，等待用户最终确认，不自动宣布外观合格。",
    "avatar": (
        "从已确认动作阶段的独立 Blender 副本继续，保持网格、UV、纹理与 idle/walk。为眼睛和嘴建立真实顶点形变的 blink、aa 形态键，可增加其他表情；不能只添加空形态键。"
        "为需要摆动的头发、衣服或配饰建立额外骨骼链和实际蒙皮权重，末端骨骼保留非零长度；不能把人形主骨架作为弹簧骨骼。"
        "调用 inspect_character_avatar(working_file) 从保存的工程实际导出 GLB，并取得节点、骨骼、形态键列表。根据实际名字配置 humanoid、expressions、springs、球形 colliders，通过 export_character_avatar 导出 VRM 1.0 和 MToon。"
        "球形碰撞体坐标采用 glTF 节点局部坐标（米、Y 向上），勿直接填 Blender 的 Z 向上坐标。没有需要摆动的部件时可明确设 physics_required=false 并说明；不可新增与设计不符的头发凑数。"
        "作者和使用条件只使用用户保存的 avatar_meta，缺少时请用户在工作台填写。导出工具保留源网格和贴图，仅检查结构，不代替实际播放与人工验收。"
        "仅在用户要求独立动作时，使用 export_character_motion(source_asset_id=导出的VRM资产ID, clip_names=实际动作名, working_file=保存的工程相对路径) 导出 VRMA；含人形旋转、hips 位移及可明确映射的表情和视线，检查报告中的未导出项；配饰运动使用 GLB/FBX，不替代 VRM 模型槽位或人工确认。"
        "需要视线时，先创建真实眼骨或四个视线形态键，并在 AvatarConfig.look_at 中设置 bone/expression 类型和范围。用户要求把 VRMA 保存到工程时，使用工作台的保存动作入口或 bake_character_motion；不会自动替用户确认版本。"
        "登记返回的 VRM 资产及本次 working.blend，然后等待确认。"),
}


def stage_prompt(version, stage, attempt, inputs, game_dir):
    from .character_methods import default_method, EXPORT_NOTES, METHOD_MAP, REPAIR_NOTE, TOOLS
    imported_parts = bool(version.get("source_model_id"))
    spec = stage_spec(stage, imported_parts=imported_parts)
    method = METHOD_MAP[attempt.get("method") or default_method(version, stage)]
    tool = attempt.get("tool", method["tool"])
    output_dir = f"character-studio/{version['id']}/{stage}/{attempt['id']}"
    payload = dict(stage=stage, candidate_count=version["candidate_count"], height_m=version["height_m"],
                   provider=version["provider"], brief=version["brief"], reference_asset_id=version["reference_asset_id"], inputs=inputs,
                   delivery=version.get("delivery", "glb"), avatar_meta=version.get("avatar_meta"), route=version.get("route", "refined"), tool=tool, method=method["id"])
    if tool in {"tripo", "meshy"}:
        payload["provider"] = tool
    instruction = INSTRUCTIONS[stage]
    needs_blend = stage not in {"references", "candidates"} and (version.get("route", "refined") == "refined" or tool == "blender")
    if not needs_blend and stage not in {"references", "candidates"}:
        instruction = {
            "materials": "从人工选定的头部与身体 GLB 拼装，保留部件、UV、内嵌贴图和标准 PBR 材质，导出单个 GLB。不做网页雕刻、重拓扑或自动焊接；记录头颈接缝限制。",
            "proportions": "从已确认 GLB 的副本继续。未绑骨时可调整部件变换、目标身高与落地；glTF 使用米、Y 向上。需写回新的 GLB，不能只改预览。已绑骨模型须返回绑骨前阶段。",
            "rigging": "从已确认比例的 GLB 副本继续。使用所选的真实绑骨服务（rig_and_animate 显式传 provider），或外部工具，交付包含实际 skin、JOINTS_0、WEIGHTS_0 和有效 idle/walk 的 GLB。对照生成前后网格、UV、贴图；不能只创建空骨架或空剪辑。",
            "animation": "播放已确认的 GLB 内实际 idle/walk，检查循环、关节和头颈接缝；导出真实可播放模型。纯 Python 测量只覆盖静止姿态，不能声称已检查动作画面或物理；记录实际检查范围和限制。",
            "avatar": "以已确认的 GLB 为源，使用 inspect_character_avatar(source_asset_id=已确认模型ID) 检查实际人形骨骼、权重、blink/aa 顶点形态键，再 export_character_avatar。缺少表情或真实摆动链时明确阻塞，不制造空形态键充数。作者与使用条件只取 avatar_meta。",
        }[stage]
        instruction += f" 所选工具：{TOOLS[tool]}。工程文件可选；如提供，提交 project_file={{tool,path}}，路径相对于 game 目录。切换工具从已确认 GLB 继续，不沿用其他工具的工程。"
        if tool in EXPORT_NOTES and stage != "avatar":
            instruction += " 导出设置：" + EXPORT_NOTES[tool] + (REPAIR_NOTE if stage in {"proportions", "rigging", "animation"} else "")
    if imported_parts and stage == "materials":
        instruction = ("从 current_edit 的分件 GLB 或对应 Blender 工程副本继续。用清单中的部件 ID 和问题位置找准网格，"
                       "只对反馈指定的部件做位移、旋转、缩放、局部变形或删面。素体及其他部件锁定，禁止生成替换网格。"
                       "保留各部件名称、贴图、UV 和自定义属性 ruojing_part_id、ruojing_part_role、ruojing_part_covers。"
                       "在 Blender 的 GLB 导出中开启 Custom Properties。结合已有参考图，记录处理过的视角与尚需人工确认的问题。")
    targets = attempt.get("target_slots", [])
    slots = [s for s in spec["slots"] if not targets or s["id"] in targets]
    if targets:
        payload["partial_repair"] = {key: attempt[key] for key in ("target_slots", "retained_outputs", "previous_outputs")}
    return (f"角色工作流 · {spec['title']}。本次只执行这一阶段，不能代替用户确认或开始下一阶段。\n"
            f"用户设定与已确认输入（按资产 ID 读取，不猜文件）：\n{json.dumps(payload, ensure_ascii=False)}\n"
            f"本次反馈：{attempt.get('feedback') or '按阶段要求制作'}\n"
            f"具体制作要求：{instruction}\n"
            "已有输入与历史版本必须保留；先复制再编辑，不覆盖以前的 GLB/.blend，不修改游戏玩法或另建网页。"
            "只调用真实可用工具，失败时说明阻塞，不制作占位产物充数。\n"
            f"本次独立工作目录：{game_dir / output_dir}。" + ("需保存 .blend 时使用该目录下 working.blend（compress=False）。" if needs_blend or stage in {"references", "candidates"} else "") + "\n"
            f"所需产物槽位：{json.dumps(slots, ensure_ascii=False)}。"
            + ("本次为局部返工，只制作并登记这些槽位；retained_outputs 由工作台保留，提交时核验文件并自动合并，不覆盖或重新生成其他部位。\n" if targets else "") +
            "候选阶段每个槽位登记 candidate_count 个不同资产，其余每个槽位登记一个。\n"
            "完成后必须调用 submit_character_stage，提交 outputs=[{slot,asset_id}]、summary、limitations、tool；"
            + ("本阶段还要提交 working_file（相对于 game 目录的 .blend 路径，即 character-studio/…/working.blend）；即使复用上一阶段，也要复制工程到本次目录。" if needs_blend else "本阶段不强制工程；如提供则使用 project_file={tool,path}。") +
            "可附 evidence_urls（真实评审报告 URL）。"
            "工具会核对文件与产物，提交成功仍只是等待人工验收。不要用最终聊天文字代替产物登记。")
