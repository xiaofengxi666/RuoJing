"""给首页星灵手办（public/star-spirit.glb）绑骨并制作动作，导出悬浮星灵用的 public/star-spirit-pet.glb。

用法（需要 Blender 4.2+）：
    blender --background --python web/scripts/star-spirit-rig.py [-- --check 输出目录]
--check 会把权重分布图和各动作的极限姿势渲染到指定目录，改了骨骼或种子点后用来检查有没有撕裂。

模型保持原始精度：不减面、不压缩，贴图沿用原图；只增加骨骼、蒙皮权重和动作。
原模型是一整块粘连的网格（头发、身体、月亮、星环焊在一起，手指贴在水晶球上），所以：
  - 权重不能按部件分，而是在各部位表面撒种子点，按沿网格表面的测地距离做软分区，再平滑；
  - 只做小幅动作。双手和水晶球由同一根骨骼带动，手指不能单独张开；脸是画在贴图上的，没有表情。
坐标系是 Blender 的：X 向右、-Y 是正面、Z 向上。换模型时种子点和骨骼位置都要重新标定。

动作（pet-scene.ts 按名字取用）：
  Idle    4 秒循环：悬浮、呼吸、发梢与飘带轻摆、捧着的水晶球微微起伏
  Tilt    1.5 秒：歪头，头发滞后跟随
  Breeze  2 秒：一阵风吹过发梢和飘带
  Lift    2 秒：双手把水晶球向前捧出来晃一晃，略低头看它
后三段在页面里作为叠加动作播放，所以都从静止姿势出发、回到静止姿势。
"""
import heapq
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

WEB = Path(__file__).resolve().parents[1]
SOURCE = WEB / "public" / "star-spirit.glb"
DEST = WEB / "public" / "star-spirit-pet.glb"
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
CHECK = Path(ARGS[ARGS.index("--check") + 1]) if "--check" in ARGS else None

FPS = 30
SIGMA = 0.03      # 软分区的过渡宽度（米）：越大交界越柔和，动作也越"糊"
SMOOTH = 12       # 权重平滑次数

# 名称、头、尾、父骨骼
BONES = [
    ("Root", (0, 0, -0.49), (0, 0, -0.36), None),
    ("Torso", (-0.05, -0.08, -0.10), (-0.05, -0.09, 0.07), "Root"),
    ("Head", (-0.03, -0.07, 0.09), (-0.03, -0.07, 0.36), "Torso"),
    ("Hands", (0.03, -0.12, -0.02), (0.037, -0.225, 0.055), "Torso"),   # 转轴在两肘之间，尾端指向水晶球
    ("HairR1", (0.10, -0.02, 0.14), (0.25, 0.0, 0.05), "Head"),
    ("HairR2", (0.25, 0.0, 0.05), (0.36, 0.05, -0.03), "HairR1"),
    ("HairR3", (0.36, 0.05, -0.03), (0.42, 0.06, -0.17), "HairR2"),
    ("HairL1", (-0.15, -0.08, 0.14), (-0.24, -0.03, 0.0), "Head"),
    ("HairL2", (-0.24, -0.03, 0.0), (-0.34, -0.04, -0.08), "HairL1"),
    ("HairL3", (-0.34, -0.04, -0.08), (-0.40, -0.09, -0.18), "HairL2"),
    ("Legs", (0.09, -0.22, -0.08), (0.085, -0.21, -0.31), "Root"),
    ("RibbonL", (-0.12, -0.10, -0.30), (-0.09, -0.10, -0.45), "Root"),
    ("RibbonR", (0.14, -0.10, -0.30), (0.13, -0.10, -0.46), "Root"),
    ("Planet", (-0.27, 0.01, -0.32), (-0.27, 0.01, -0.24), "Root"),      # 左下角独立的小行星
]

# 种子点：正视图（700 像素见方、正交宽度 1.15）里的像素坐标，从正面打射线取表面上最近的顶点
FRONT_SEEDS = {
    "Root": [
        (200, 190), (165, 240), (100, 360), (105, 450), (200, 500), (270, 525), (330, 545), (565, 430),   # 月亮与左侧水滴
        (545, 215), (480, 200), (450, 85), (520, 130), (530, 260), (460, 170), (500, 230), (566, 160),    # 星环与星空窗
        (120, 280), (110, 250), (520, 625), (190, 200), (500, 240), (550, 235), (590, 225),               # 云、气泡、月尖的星、环绕细丝
        (310, 440), (385, 395), (432, 400),                                                               # 裙摆、膝盖
    ],
    "Torso": [(305, 325), (300, 350), (268, 372), (301, 376), (300, 395), (356, 365)],                    # 领口、胸口、左袖、球下方的衣襟
    "Head": [(335, 255), (338, 268), (320, 190), (310, 130), (405, 152), (290, 230), (380, 230), (300, 100), (338, 290)],
    "Hands": [(372, 317), (372, 300), (385, 318), (360, 312), (338, 328), (332, 322), (342, 336), (406, 338), (410, 346), (402, 330)],  # 水晶球、左手、右手
    "HairR1": [(440, 290), (500, 320)],
    "HairR2": [(560, 330), (520, 440)],
    "HairR3": [(615, 390), (585, 460), (560, 562)],
    "HairL1": [(245, 270), (215, 340)],
    "HairL2": [(150, 375)],
    "HairL3": [(95, 425), (160, 470), (100, 500)],
    "Legs": [(398, 435), (402, 470), (400, 535), (395, 505)],
}
# 从其他方向补的种子：(起点, 方向)
RAY_SEEDS = {
    "Root": [((0.2, 2, 0.25), (0, -1, 0)), ((-0.3, 2, 0.0), (0, -1, 0)), ((0.0, 2, -0.3), (0, -1, 0)), ((0.3, 2, 0.0), (0, -1, 0))],  # 背面
    "Head": [((-2, -0.07, 0.26), (1, 0, 0)), ((-0.03, -0.07, 2), (0, 0, -1))],                                                          # 侧面、头顶
}
PALETTE = {
    "Root": (0.35, 0.35, 0.35), "Torso": (1, 0.85, 0.1), "Head": (1, 0.2, 0.2), "Hands": (1, 1, 1),
    "HairR1": (0.1, 0.9, 0.3), "HairR2": (0.1, 0.6, 1), "HairR3": (0.8, 0.2, 1),
    "HairL1": (0.1, 0.9, 0.3), "HairL2": (0.1, 0.6, 1), "HairL3": (0.8, 0.2, 1),
    "Legs": (1, 0.5, 0), "RibbonL": (0, 1, 1), "RibbonR": (0, 1, 1), "Planet": (1, 0.4, 0.7),
}


def fresh_scene():
    """独立的工作场景：重复运行时清掉上一次的产物，不动别的场景"""
    scene = bpy.data.scenes.get("RuoJingPet") or bpy.data.scenes.new("RuoJingPet")
    if bpy.context.window:
        bpy.context.window.scene = scene
    for obj in list(scene.collection.all_objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for name in ("Idle", "Tilt", "Breeze", "Lift"):
        if name in bpy.data.actions:
            bpy.data.actions.remove(bpy.data.actions[name])
    # 上一次留下的网格、骨架、相机数据，否则新建的会被改名成 .001
    for store, name in ((bpy.data.meshes, "StarSpiritPet"), (bpy.data.armatures, "PetRig"), (bpy.data.cameras, "PetCam")):
        if name in store:
            store.remove(store[name])
    scene.render.fps = FPS
    return scene


def import_figurine(scene):
    """导入手办，把节点变换烘进网格；法线、UV、贴图都保持原样"""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(SOURCE), merge_vertices=True)
    imported = [o for o in bpy.data.objects if o not in before]
    source = next(o for o in imported if o.type == "MESH")
    mesh = source.data
    mesh.transform(source.matrix_world)
    mesh.name = "StarSpiritPet"
    pet = bpy.data.objects.new("StarSpiritPet", mesh)
    scene.collection.objects.link(pet)
    for obj in imported:
        bpy.data.objects.remove(obj, do_unlink=True)
    return pet


def build_armature(scene):
    data = bpy.data.armatures.new("PetRig")
    rig = bpy.data.objects.new("PetRig", data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head, tail, parent in BONES:
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = Vector(head), Vector(tail)
        if parent:
            bone.parent = data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    # 躯干呼吸时的缩放不带到头和手上
    data.bones["Head"].inherit_scale = "NONE"
    data.bones["Hands"].inherit_scale = "NONE"
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
    return rig


def skin(pet, rig):
    """按测地距离生成蒙皮权重，返回每个顶点的 {骨骼: 权重}"""
    mesh = pet.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.ensure_lookup_table()
    bvh = BVHTree.FromBMesh(bm)
    kd = KDTree(len(bm.verts))
    for vert in bm.verts:
        kd.insert(vert.co, vert.index)
    kd.balance()
    scale = 700 / 1.15

    def ray(origin, direction):
        hit = bvh.ray_cast(Vector(origin), Vector(direction))
        return None if hit[0] is None else kd.find(hit[0])[1]

    def front(px, py):
        # 细丝、发梢很窄，射线没打中时在附近几个像素里再找
        for dx, dy in [(0, 0), (3, 0), (-3, 0), (0, 3), (0, -3), (5, 5), (-5, -5), (5, -5), (-5, 5)]:
            found = ray(((px + dx - 350) / scale, -2, (350 - py - dy) / scale), (0, 1, 0))
            if found is not None:
                return found
        return None

    seeds = {name: [front(*p) for p in points] for name, points in FRONT_SEEDS.items()}
    for name, rays in RAY_SEEDS.items():
        seeds[name] += [ray(*r) for r in rays]
    # 垂到最下面的两条飘带：整段末梢都当种子
    seeds["RibbonL"] = [v.index for v in bm.verts if v.co.z < -0.40 and -0.20 < v.co.x < 0.02]
    seeds["RibbonR"] = [v.index for v in bm.verts if v.co.z < -0.40 and 0.02 <= v.co.x < 0.19]
    for name, found in seeds.items():
        seeds[name] = sorted({i for i in found if i is not None})
        if not seeds[name]:
            raise RuntimeError(f"骨骼 {name} 没有找到种子点，模型或标定变了")

    adjacency = [[] for _ in bm.verts]
    for edge in bm.edges:
        a, b = edge.verts[0].index, edge.verts[1].index
        length = edge.calc_length()
        adjacency[a].append((b, length))
        adjacency[b].append((a, length))

    # 不与主体相连的小部件：左下角的小行星整体跟 Planet，其余跟 Root
    component = [-1] * len(bm.verts)
    islands = []
    for vert in bm.verts:
        if component[vert.index] >= 0:
            continue
        stack, members = [vert.index], []
        component[vert.index] = len(islands)
        while stack:
            current = stack.pop()
            members.append(current)
            for neighbour, _ in adjacency[current]:
                if component[neighbour] < 0:
                    component[neighbour] = len(islands)
                    stack.append(neighbour)
        islands.append(members)
    islands.sort(key=len, reverse=True)
    planet = set()
    for members in islands[1:]:
        x = sum(bm.verts[i].co.x for i in members) / len(members)
        z = sum(bm.verts[i].co.z for i in members) / len(members)
        if x < -0.1 and z < -0.2:
            planet.update(members)

    def geodesic(sources):
        distance = [math.inf] * len(bm.verts)
        heap = [(0.0, s) for s in sources]
        for s in sources:
            distance[s] = 0.0
        while heap:
            d, current = heapq.heappop(heap)
            if d > distance[current]:
                continue
            for neighbour, length in adjacency[current]:
                candidate = d + length
                if candidate < distance[neighbour]:
                    distance[neighbour] = candidate
                    heapq.heappush(heap, (candidate, neighbour))
        return distance

    names = list(seeds)
    distances = {name: geodesic(seeds[name]) for name in names}
    weights = []
    for i in range(len(bm.verts)):
        if i in planet:
            weights.append({"Planet": 1.0})
            continue
        nearest = min(distances[name][i] for name in names)
        if nearest == math.inf:
            weights.append({"Root": 1.0})
            continue
        weights.append({name: math.exp(-(distances[name][i] - nearest) / SIGMA) for name in names})
    for _ in range(SMOOTH):
        smoothed = []
        for i, weight in enumerate(weights):
            if i in planet or not adjacency[i]:
                smoothed.append(weight)
                continue
            total = dict(weight)
            for neighbour, _ in adjacency[i]:
                for name, value in weights[neighbour].items():
                    total[name] = total.get(name, 0.0) + value
            count = len(adjacency[i]) + 1
            smoothed.append({name: value / count for name, value in total.items()})
        weights = smoothed
    bm.free()

    # glTF 每个顶点最多 4 根骨骼
    for i, weight in enumerate(weights):
        top = sorted(weight.items(), key=lambda item: -item[1])[:4]
        total = sum(value for _, value in top)
        kept = {name: value / total for name, value in top if value / total > 0.01}
        total = sum(kept.values())
        weights[i] = {name: value / total for name, value in kept.items()}

    groups = {bone[0]: pet.vertex_groups.new(name=bone[0]) for bone in BONES}
    for i, weight in enumerate(weights):
        for name, value in weight.items():
            groups[name].add([i], value, "REPLACE")
    pet.modifiers.new("Armature", "ARMATURE").object = rig
    pet.parent = rig
    return weights


def animate(rig):
    rest = {bone.name: bone.matrix_local.to_3x3() for bone in rig.data.bones}
    pose = rig.pose.bones

    def reset():
        for bone in pose:
            bone.location = (0, 0, 0)
            bone.rotation_quaternion = (1, 0, 0, 0)
            bone.scale = (1, 1, 1)

    def rot(name, x=0.0, y=0.0, z=0.0):
        """按世界轴给角度（度）：X 点头、Y 歪头或左右摆、Z 转头；换算到骨骼自身坐标"""
        turn = Euler((math.radians(x), math.radians(y), math.radians(z)), "XYZ").to_matrix()
        pose[name].rotation_quaternion = (rest[name].inverted() @ turn @ rest[name]).to_quaternion()

    def move(name, x=0.0, y=0.0, z=0.0):
        pose[name].location = rest[name].inverted() @ Vector((x, y, z))

    def key(frame):
        for bone in pose:
            bone.keyframe_insert("rotation_quaternion", frame=frame)
            if bone.name in ("Root", "Planet", "Hands"):
                bone.keyframe_insert("location", frame=frame)
            if bone.name == "Torso":
                bone.keyframe_insert("scale", frame=frame)

    def finish(name):
        action = rig.animation_data.action
        action.name = name
        action.use_fake_user = True
        rig.animation_data.action = None
        reset()
        return action

    def ease(t):
        t = max(0.0, min(1.0, t))
        return t * t * (3 - 2 * t)

    def pulse(t, a, b, c, d):
        """a→b 升起，b→c 保持，c→d 落回"""
        return ease((t - a) / (b - a)) - ease((t - c) / (d - c))

    sin, pi = math.sin, math.pi
    hair = [("HairR1", 2.0, 0.0), ("HairR2", 3.0, 0.5), ("HairR3", 4.5, 1.0), ("HairL1", 2.0, 1.3), ("HairL2", 3.0, 1.8), ("HairL3", 4.5, 2.3)]
    actions = []

    # 动作从第 0 帧开始，首尾姿势相同，循环没有接缝
    reset()
    frames = 4 * FPS
    for f in range(frames + 1):
        p = 2 * pi * f / frames
        move("Root", z=0.012 * sin(p))
        rot("Root", y=0.8 * sin(p + 0.6))
        pose["Torso"].scale = (1 + 0.012 * (0.5 - 0.5 * math.cos(p)),) * 3
        rot("Torso", x=0.6 * sin(p))
        rot("Head", x=0.8 * sin(p + 1.2), y=1.5 * sin(p - 0.8), z=1.5 * sin(p + 2.0))
        move("Hands", z=0.007 * sin(p - 0.5))
        rot("Hands", x=-1.2 * sin(p - 0.5), y=2.5 * sin(p + 1.4))
        for name, amount, lag in hair:
            rot(name, y=amount * sin(p - lag), x=amount * 0.35 * sin(2 * p - lag))
        rot("Legs", x=2.5 * sin(p + 1.0))
        rot("RibbonL", y=5 * sin(p - 1.0), x=3 * sin(2 * p))
        rot("RibbonR", y=5 * sin(p - 1.6), x=3 * sin(2 * p + 0.7))
        move("Planet", z=0.012 * sin(p + 2.5))
        rot("Planet", y=4 * sin(p + 1.0))
        key(f)
    actions.append(finish("Idle"))

    frames = int(1.5 * FPS)
    for f in range(frames + 1):
        t = f / frames
        head = pulse(t, 0.0, 0.28, 0.58, 0.9)
        follow = pulse(t, 0.08, 0.40, 0.66, 1.0)
        rot("Head", y=11 * head, z=-3 * head, x=-1.5 * head)
        rot("Torso", y=-1.5 * head)
        rot("Hands", y=3 * follow)
        for name, amount, lag in hair:
            # 头发被头带着走，回正时多摆一下
            rot(name, y=-amount * 1.1 * follow + amount * 0.5 * sin(pi * 3 * t) * (1 - t) * (t > 0.55))
        rot("Planet", y=3 * follow)
        key(f)
    actions.append(finish("Tilt"))

    frames = 2 * FPS
    for f in range(frames + 1):
        t = f / frames
        gust = sin(pi * t) ** 2
        for name, amount, lag in hair:
            rot(name, y=-amount * 2.0 * gust + amount * 0.45 * gust * sin(6 * pi * t - lag), x=amount * 0.6 * gust * sin(4 * pi * t - lag))
        rot("RibbonL", y=-11 * gust + 3 * gust * sin(6 * pi * t), x=4 * gust * sin(4 * pi * t))
        rot("RibbonR", y=-11 * gust + 3 * gust * sin(6 * pi * t - 0.8), x=4 * gust * sin(4 * pi * t - 0.5))
        rot("Head", z=-2 * gust, y=1.5 * gust)
        rot("Planet", y=-6 * gust)
        move("Planet", x=0.01 * gust)
        key(f)
    actions.append(finish("Breeze"))

    frames = 2 * FPS
    for f in range(frames + 1):
        t = f / frames
        up = pulse(t, 0.0, 0.3, 0.68, 1.0)
        # 捧起来之后左右晃两下
        shake = sin(4 * pi * (t - 0.28) / 0.44) * (0.28 < t < 0.72)
        # 水晶球本来就贴着下巴，直着抬会穿进脸里：向前送出去再抬一点
        move("Hands", x=0.012 * shake * up, y=-0.04 * up, z=0.028 * up)
        rot("Hands", x=4 * up, y=14 * shake * up)
        rot("Head", x=2.5 * up, y=-3 * up)        # 略低头看球
        rot("Torso", x=1.0 * up)
        for name, amount, lag in hair:
            rot(name, x=amount * 0.5 * up, y=amount * 0.4 * shake * up)
        key(f)
    actions.append(finish("Lift"))

    for action in actions:
        track = rig.animation_data.nla_tracks.new()
        track.name = action.name
        track.strips.new(action.name, 0, action)
    return actions


def export(pet, rig):
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in (pet, rig))
    bpy.context.view_layer.objects.active = rig
    bpy.ops.export_scene.gltf(
        filepath=str(DEST), export_format="GLB", use_selection=True,
        export_animations=True, export_animation_mode="NLA_TRACKS", export_frame_range=False,
        export_skins=True, export_morph=False, export_cameras=False, export_lights=False,
        export_image_format="AUTO", export_draco_mesh_compression_enable=False,
    )


def render_checks(scene, pet, rig, weights, actions):
    """权重着色图和各动作的极限姿势，Workbench 渲染"""
    CHECK.mkdir(parents=True, exist_ok=True)
    data = bpy.data.cameras.new("PetCam")
    data.type = "ORTHO"
    data.ortho_scale = 1.15
    camera = bpy.data.objects.new("PetCam", data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = scene.render.resolution_y = 700
    scene.render.image_settings.file_format = "PNG"

    def shot(name, position=(0, -3, 0), focus=(0, 0, 0), width=1.15):
        data.ortho_scale = width
        camera.location = Vector(focus) + Vector(position)
        camera.rotation_euler = (-Vector(position)).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(CHECK / f"{name}.png")
        bpy.ops.render.render(write_still=True, scene=scene.name)

    colours = pet.data.color_attributes.new("W", "FLOAT_COLOR", "POINT")
    for i, weight in enumerate(weights):
        colours.data[i].color = (*[sum(PALETTE[name][c] * value for name, value in weight.items()) for c in range(3)], 1)
    pet.data.color_attributes.active_color = colours
    scene.display.shading.color_type = "VERTEX"
    scene.display.shading.light = "STUDIO"
    shot("weights_front")
    shot("weights_right", (3, 0, 0))
    shot("weights_hands", focus=(0.04, -0.2, 0.03), width=0.42)
    pet.data.color_attributes.remove(colours)   # 检查用的着色不进成品

    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.light = "FLAT"
    by_name = {action.name: action for action in actions}
    for name, action_name, frame in [("pose_tilt", "Tilt", 19), ("pose_breeze", "Breeze", 30), ("pose_lift", "Lift", 24), ("pose_lift_shake", "Lift", 26)]:
        action = by_name[action_name]
        rig.animation_data.action = action
        if hasattr(rig.animation_data, "action_slot") and action.slots:
            rig.animation_data.action_slot = action.slots[0]
        scene.frame_set(frame)
        shot(name)
        if action_name == "Lift":
            shot(name + "_close", focus=(0.04, -0.2, 0.03), width=0.42)
            shot(name + "_side", (3, 0, 0), focus=(0.04, -0.2, 0.03), width=0.42)
    rig.animation_data.action = None
    for bone in rig.pose.bones:
        bone.location, bone.rotation_quaternion, bone.scale = (0, 0, 0), (1, 0, 0, 0), (1, 1, 1)
    scene.frame_set(0)


def main():
    scene = fresh_scene()
    pet = import_figurine(scene)
    rig = build_armature(scene)
    weights = skin(pet, rig)
    actions = animate(rig)
    for track in rig.animation_data.nla_tracks:
        track.mute = True
    if CHECK:
        render_checks(scene, pet, rig, weights, actions)
    for track in rig.animation_data.nla_tracks:
        track.mute = False
    export(pet, rig)
    for track in rig.animation_data.nla_tracks:
        track.mute = True
    print(f"星灵骨骼模型已导出：{DEST}（{DEST.stat().st_size / 1e6:.2f} MB，{len(pet.data.vertices)} 个顶点，{len(BONES)} 根骨骼，{len(actions)} 段动作）")


main()
