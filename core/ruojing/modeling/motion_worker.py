"""Transfer sampled VRM poses to a separate Blender project and reopen every delivery.

Executed inside Blender. The sampler and browser share three-vrm; bone rest matrices
calibrate Blender bone roll instead of assigning glTF quaternions to Blender bones.
"""
import json
import hashlib
import math
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def matrix(values):
    return Matrix(tuple(tuple(values[c * 4 + r] for c in range(4)) for r in range(4)))


def open_source(path):
    if Path(path).suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if Path(path).suffix.lower() == '.fbx':
            bpy.ops.import_scene.fbx(filepath=str(path), use_custom_props=True, anim_offset=0)
        else:
            bpy.ops.import_scene.gltf(filepath=str(path))


def frame(time):
    scene = bpy.context.scene
    value = time * scene.render.fps / scene.render.fps_base
    scene.frame_set(math.floor(value), subframe=value - math.floor(value))
    return value


def owners():
    for ob in bpy.context.scene.objects:
        yield ob
        if ob.type == 'MESH' and ob.data.shape_keys:
            yield ob.data.shape_keys


def rest_scene():
    for owner in owners():
        if owner.animation_data:
            if owner.animation_data.action:
                owner.animation_data.action.use_fake_user = True
            owner.animation_data.action = None
            owner.animation_data.use_nla = False
    for ob in bpy.context.scene.objects:
        if ob.type == 'ARMATURE':
            for bone in ob.pose.bones:
                bone.matrix_basis = Matrix.Identity(4)
        if ob.type == 'MESH' and ob.data.shape_keys:
            for key in ob.data.shape_keys.key_blocks:
                key.value = 0
    bpy.context.view_layer.update()


def bindings(samples, *, check_rest=False):
    required = set(samples['humanoid'].values())
    rigs = [ob for ob in bpy.context.scene.objects if ob.type == 'ARMATURE' and required <= set(ob.data.bones.keys())]
    if len(rigs) != 1:
        raise ValueError('需要唯一且与 VRM 人形骨骼名称对应的骨架；可选择从 VRM 建立独立工程')
    rig = rigs[0]
    result, worst = [], 0.
    for item in samples['nodes']:
        bone = rig.pose.bones.get(item['name'])
        ob = None if bone else bpy.context.scene.objects.get(item['name'])
        if not bone and not ob:
            raise ValueError('工程缺少采样骨骼或配饰节点：' + item['name'])
        base = rig.matrix_world @ bone.bone.matrix_local if bone else ob.matrix_world.copy()
        gltf = C @ matrix(item['rest'])
        distance = (base.translation - gltf.translation).length
        worst = max(worst, distance)
        if check_rest and distance > .005:
            raise ValueError(f"工程与 VRM 的静止骨架不匹配：{item['name']} 相差 {distance:.4f} m；请选用对应工程或从 VRM 建立独立工程")
        result.append(dict(item=item, bone=bone, object=ob, offset=gltf.inverted() @ base))
    def depth(entry):
        owner, count = entry['bone'] or entry['object'], 0
        while owner.parent:
            count += 1
            owner = owner.parent
        return count
    result.sort(key=depth)
    return rig, result, worst


def morph_bindings(samples):
    result = []
    for item in samples['morphs']:
        matches = [ob for ob in bpy.context.scene.objects if ob.type == 'MESH' and ob.data.shape_keys and
                   (ob.name == item['name'] or ob.data.name == item['name'] or ob.data.name == item.get('mesh_name') or
                    ob.get('ruojing_motion_mesh') == item['name'] or ob.data.get('ruojing_motion_mesh') == item['name'] or
                    (ob.parent and ob.parent.name == item['name'])) and
                   set(item['targets']) <= set(ob.data.shape_keys.key_blocks.keys())]
        if len(matches) != 1:
            raise ValueError('工程的形态键与 VRM 不匹配：' + str(item['name']))
        result.append((item, matches[0].data.shape_keys))
    return result


def attach(owner, action):
    data = owner.animation_data_create()
    data.use_nla = False
    slot = action.slots.new(id_type=owner.id_type, name=owner.name)
    data.action = action
    data.action_slot = slot
    return slot


def control_objects(samples, *, create=False):
    result = []
    for item in samples['controls']:
        ob = bpy.context.scene.objects.get(item['name'])
        key = 'ruojing_vrma_expression' if item['kind'] == 'expression' else 'ruojing_vrma_look_at'
        value = item.get('expression', True)
        if ob is not None and ob.get(key) != value:
            raise ValueError('工程有同名但用途不同的控制对象：' + item['name'])
        if ob is None and create:
            ob = bpy.data.objects.new(item['name'], None)
            bpy.context.scene.collection.objects.link(ob)
            ob[key] = value
            if item['kind'] == 'expression':
                ob['ruojing_vrma_expression_group'] = item['group']
        if ob is None:
            raise ValueError('交付文件缺少表情或视线控制对象：' + item['name'])
        if create:
            ob.rotation_mode = 'QUATERNION'
        result.append((item, ob))
    return result


def controls_value(item, index):
    if item['kind'] == 'expression':
        return Vector((item['values'][index], 0, 0))
    x, y, z, w = item['values'][index * 4:index * 4 + 4]
    return (C.to_quaternion() @ Quaternion((w, x, y, z)) @ C.to_quaternion().inverted()).normalized()


def action_curves(action):
    if hasattr(action, 'fcurves'):
        return list(action.fcurves)
    return [curve for layer in action.layers for strip in layer.strips for bag in strip.channelbags for curve in bag.fcurves]


def select_animation(action_name):
    """glTF/FBX import may rename actions; select the imported slot for each owner."""
    found = False
    for owner in owners():
        data = owner.animation_data
        if not data:
            continue
        choices = []
        for track in data.nla_tracks:
            for strip in track.strips:
                if strip.action and (track.name == action_name or strip.action.name == action_name or
                                     strip.action.name.startswith(action_name + '_') or action_name in strip.action.name.split('|')):
                    choices.append((strip.action, getattr(strip, 'action_slot', None)))
        if data.action and (data.action.name == action_name or action_name in data.action.name.split('|')):
            choices.insert(0, (data.action, getattr(data, 'action_slot', None)))
        if choices:
            data.action = choices[0][0]
            if choices[0][1]:
                data.action_slot = choices[0][1]
            data.use_nla = False
            found = True
    if not found:
        raise ValueError('重新打开后找不到烘焙动作：' + action_name)


def verify_file(path, samples):
    open_source(path)
    # Keep imported action/slot choices while inspecting the bind pose.
    saved = [(owner, owner.animation_data.action, getattr(owner.animation_data, 'action_slot', None), owner.animation_data.use_nla)
             for owner in owners() if owner.animation_data]
    rest_scene()
    rig, bound, _ = bindings(samples, check_rest=True)
    morphs = morph_bindings(samples)
    controls = control_objects(samples)
    for owner, action, slot, nla in saved:
        owner.animation_data.action = action
        if slot:
            owner.animation_data.action_slot = slot
        owner.animation_data.use_nla = nla
    select_animation(samples['action_name'])
    count = len(samples['times'])
    indices = sorted({0, count - 1, *[round(i * (count - 1) / min(120, count - 1)) for i in range(min(120, count - 1) + 1)]})
    position, rotation, morph_error, control_error = 0., 0., 0., 0.
    for index in indices:
        frame(samples['times'][index])
        for entry in bound:
            desired = C @ matrix(entry['item']['matrices'][index]) @ entry['offset']
            actual = rig.matrix_world @ entry['bone'].matrix if entry['bone'] else entry['object'].matrix_world
            position = max(position, (actual.translation - desired.translation).length)
            angle = abs(actual.to_quaternion().rotation_difference(desired.to_quaternion()).angle)
            rotation = max(rotation, min(angle, 2 * math.pi - angle))
        for item, keys in morphs:
            for target, name in enumerate(item['targets']):
                morph_error = max(morph_error, abs(keys.key_blocks[name].value - item['values'][index * len(item['targets']) + target]))
        for item, ob in controls:
            wanted = controls_value(item, index)
            if item['kind'] == 'expression':
                control_error = max(control_error, abs(ob.location.x - wanted.x))
            else:
                angle = abs(ob.matrix_local.to_quaternion().rotation_difference(wanted).angle)
                control_error = max(control_error, min(angle, 2 * math.pi - angle))
    # Exporters resample constraints/quaternions; the limits describe the actual sampled comparison.
    passed = position <= .002 and rotation <= math.radians(.5) and morph_error <= .015 and control_error <= .015
    return dict(status='passed' if passed else 'failed', samples=len(indices), max_position_error_m=position,
                max_rotation_error_deg=math.degrees(rotation), max_morph_error=morph_error, max_control_error=control_error,
                tolerance=dict(position_m=.002, rotation_deg=.5, morph=.015, control=.015))


def export_fbx(path, samples):
    """Include authored fractional keys in Blender's FBX sampler.

    The operator only exposes a uniform frame step. In particular that would smear
    a blink at a fractional frame. Scope this adapter to the exporter animation call
    in this isolated Blender process; all geometry/skin/material export stays native.
    FBX uses dense LINEAR samples, including 0.5 ms before STEP boundaries.
    """
    from io_scene_fbx import export_fbx_bin as exporter
    original = exporter.fbx_animations_do
    numpy = exporter.np
    extra = [time * samples['fps'] for time in samples['times']]
    extra = [round(value) if abs(value - round(value)) < 1e-5 else value for value in extra]
    used = False

    class SampleGrid:
        def __getattr__(self, name):
            return getattr(numpy, name)

        def arange(self, start, stop=None, *args, **kwargs):
            nonlocal used
            values = numpy.arange(start, stop, *args, **kwargs)
            if stop is not None and kwargs.get('step') == 1 and abs(float(start)) < 1e-8 and stop >= max(extra):
                used = True
                return numpy.unique(numpy.concatenate((values, numpy.array(extra, dtype=float))))
            return values

    def sampled(*args, **kwargs):
        previous = exporter.np
        exporter.np = SampleGrid()
        try:
            return original(*args, **kwargs)
        finally:
            exporter.np = previous

    exporter.fbx_animations_do = sampled
    try:
        bpy.ops.export_scene.fbx(filepath=str(path), use_selection=True, object_types={'MESH', 'ARMATURE', 'EMPTY'},
            add_leaf_bones=False, use_custom_props=True, bake_anim=True, bake_anim_use_all_actions=False,
            bake_anim_use_nla_strips=False, bake_anim_step=1, bake_anim_simplify_factor=0, path_mode='COPY', embed_textures=True)
        if not used:
            raise ValueError('此 Blender 版本的 FBX 导出器不支持所需的分帧采样，请使用 GLB 交付或更新 Blender')
    finally:
        exporter.fbx_animations_do = original


def run(args, helpers):
    if bpy.app.version < (4, 4, 0):
        raise ValueError('动作写回需要 Blender 4.4 或更新版本的多槽位动作支持')
    samples = json.loads(Path(args['samples']).read_text('utf-8'))
    source = Path(args['path']).resolve()
    out_blend, out_glb = Path(args['out_blend']).resolve(), Path(args['out_glb']).resolve()
    outputs = [out_blend, out_glb] + ([Path(args['out_fbx']).resolve()] if args.get('out_fbx') else [])
    if len(set(outputs)) != len(outputs) or any(path == source or path.exists() for path in outputs):
        raise ValueError('烘焙必须写入全新的文件，不能覆盖源工程或已有交付')
    open_source(source)
    for owner in owners():
        if owner.animation_data and any(not driver.mute for driver in owner.animation_data.drivers):
            raise ValueError('工程有驱动器；请先在 Blender 烘焙驱动，或选择从 VRM 建立独立工程')
        if any(not constraint.mute and constraint.influence for constraint in getattr(owner, 'constraints', [])):
            raise ValueError('工程有对象约束；请先烘焙约束，或选择从 VRM 建立独立工程')
        if getattr(owner, 'type', '') == 'ARMATURE' and any(not c.mute and c.influence for bone in owner.pose.bones for c in bone.constraints):
            raise ValueError('工程有骨骼约束；请先烘焙约束，或选择从 VRM 建立独立工程')
    if bpy.data.actions.get(samples['action_name']):
        raise ValueError('工程已有同名动作，请使用新的动作名称')
    rest_scene()
    rig, bound, rest_error = bindings(samples, check_rest=True)
    morphs, controls = morph_bindings(samples), control_objects(samples, create=True)
    action = bpy.data.actions.new(samples['action_name'])
    action.use_fake_user = True
    action['ruojing_motion_bake'] = True
    attach(rig, action)
    for item, keys in morphs:
        attach(keys, action)
    for item, ob in controls:
        attach(ob, action)
    for entry in bound:
        owner = entry['bone'] or entry['object']
        # Preserve Euler modes used by original idle/walk actions. Changing a bone's
        # mode globally would make its existing Euler curves stop affecting the rig.
        entry['rotation_property'] = 'rotation_quaternion' if owner.rotation_mode == 'QUATERNION' else 'rotation_axis_angle' if owner.rotation_mode == 'AXIS_ANGLE' else 'rotation_euler'
        if entry['object']:
            attach(entry['object'], action)
    for index, time in enumerate(samples['times']):
        at = frame(time)
        for entry in bound:
            desired = C @ matrix(entry['item']['matrices'][index]) @ entry['offset']
            owner = entry['bone'] or entry['object']
            if entry['bone']:
                owner.matrix = rig.matrix_world.inverted() @ desired
            else:
                owner.matrix_world = desired
            bpy.context.view_layer.update()
            for prop in ('location', entry['rotation_property'], 'scale'):
                owner.keyframe_insert(data_path=prop, frame=at, group=entry['item']['name'])
        for item, keys in morphs:
            for target, name in enumerate(item['targets']):
                key = keys.key_blocks[name]
                key.value = item['values'][index * len(item['targets']) + target]
                key.keyframe_insert(data_path='value', frame=at, group='Expressions')
        for item, ob in controls:
            if item['kind'] == 'expression':
                ob.location = controls_value(item, index)
                ob.keyframe_insert(data_path='location', frame=at, group='Expression')
            else:
                ob.rotation_quaternion = controls_value(item, index)
                ob.keyframe_insert(data_path='rotation_quaternion', frame=at, group='LookAt')
    for curve in action_curves(action):
        for key in curve.keyframe_points:
            key.interpolation = 'LINEAR'
        if any(entry['item'].get('interpolation') == 'STEP' and entry['bone'] and
               curve.data_path == entry['bone'].path_from_id(entry['rotation_property']) for entry in bound):
            for key in curve.keyframe_points:
                key.interpolation = 'CONSTANT'
    # Dedicated discrete controls retain their authored STEP semantics.
    for item, ob in controls:
        if item.get('interpolation') == 'STEP':
            slot = ob.animation_data.action_slot
            for layer in action.layers:
                for strip in layer.strips:
                    bag = strip.channelbag(slot)
                    for curve in bag.fcurves if bag else []:
                        for key in curve.keyframe_points:
                            key.interpolation = 'CONSTANT'
    scene = bpy.context.scene
    scene.name = samples['action_name']
    scene.frame_start = 0
    scene.frame_end = math.ceil(samples['duration'] * scene.render.fps / scene.render.fps_base)
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1
    frame(0)
    bpy.ops.file.pack_all()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=False)
    # Export at the requested sampling rate. Retiming happens only in this temporary
    # process AFTER saving the .blend; all pre-existing action durations are retained.
    ratio = samples['fps'] / (scene.render.fps / scene.render.fps_base)
    for existing in bpy.data.actions:
        for curve in action_curves(existing):
            for key in curve.keyframe_points:
                key.co.x *= ratio
                key.handle_left.x *= ratio
                key.handle_right.x *= ratio
                if abs(key.co.x - round(key.co.x)) < 1e-5:
                    key.co.x = round(key.co.x)
            curve.update()
    scene.render.fps = samples['fps']
    scene.render.fps_base = 1
    scene.frame_end = math.ceil(samples['duration'] * samples['fps'])
    frame(0)
    bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format='GLB', export_extras=True,
        export_animations=True, export_skins=True, export_morph=True, export_materials='EXPORT',
        export_force_sampling=False, export_animation_mode='ACTIONS', export_def_bones=False,
        export_optimize_animation_size=False, export_try_sparse_sk=False)
    if args.get('out_fbx'):
        bpy.ops.object.select_all(action='DESELECT')
        for ob in scene.objects:
            if ob.type in {'MESH', 'ARMATURE', 'EMPTY'}:
                ob.select_set(True)
        export_fbx(outputs[-1], samples)
    results, fingerprints = {}, {}
    for path in outputs:
        try:
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            results[path.suffix[1:]] = verify_file(path, samples)
            if hashlib.sha256(path.read_bytes()).hexdigest() != before:
                raise ValueError('交付文件在重开检查期间已改变，请重新保存')
            fingerprints[path.suffix[1:]] = before
        except Exception as error:
            results[path.suffix[1:]] = dict(status='failed', error=str(error)[:1200])
    checks = [dict(id='motion_' + kind, title=kind.upper() + ' 动作重开比对', status=result['status'],
                   detail=result.get('error') or (f"比对 {result['samples']} 个时刻；位置最大误差 {result['max_position_error_m']:.6f} m，"
                       f"旋转 {result['max_rotation_error_deg']:.4f}°，形态键 {result['max_morph_error']:.6f}，控制曲线 {result['max_control_error']:.6f}"))
              for kind, result in results.items()]
    return dict(blend=str(out_blend), glb=str(out_glb), fbx=str(outputs[-1]) if args.get('out_fbx') else None, fingerprints=fingerprints,
        validation=dict(status='passed' if all(c['status'] == 'passed' for c in checks) else 'failed', checks=checks,
                        comparisons=results, rest_error_m=rest_error, warnings=[],
                        scope='实际重开工程和交付文件，比对最多 121 个时刻的骨骼、配饰、形态键与视线；外观和穿插仍需人工检查'))
