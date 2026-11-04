"""Run INSIDE Blender: visibly synthetic clothed humanoid for export/runtime verification.

This is calibration geometry, not an AI-generated production character.
"""
import sys
import bpy


def create(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1
    scene.render.fps = 24
    scene.frame_end = 24
    specs = {
        'hips': ((0, 0, .85), (0, 0, 1.02), None),
        'spine': ((0, 0, 1.02), (0, 0, 1.4), 'hips'),
        'head': ((0, 0, 1.4), (0, 0, 1.7), 'spine'),
        'accessoryRoot': ((.19, .06, 1.6), (.19, .06, 1.36), 'head'),
        'accessoryTip': ((.19, .06, 1.36), (.19, .06, 1.2), 'accessoryRoot'),
    }
    for side, sign in [('left', 1), ('right', -1)]:
        for name, start, end, parent in [
            ('UpperArm', (.2, 0, 1.32), (.45, 0, 1.32), 'spine'),
            ('LowerArm', (.45, 0, 1.32), (.68, 0, 1.32), side+'UpperArm'),
            ('Hand', (.68, 0, 1.32), (.8, 0, 1.32), side+'LowerArm'),
            ('UpperLeg', (.12, 0, .85), (.12, 0, .46), 'hips'),
            ('LowerLeg', (.12, 0, .46), (.12, 0, .1), side+'UpperLeg'),
            ('Foot', (.12, 0, .1), (.12, -.16, .1), side+'LowerLeg')]:
            specs[side+name] = ((start[0]*sign, start[1], start[2]), (end[0]*sign, end[1], end[2]), parent)
    armature = bpy.data.armatures.new('SyntheticRigData')
    rig = bpy.data.objects.new('SyntheticRig', armature)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for name, (head, tail, _) in specs.items():
        bone = armature.edit_bones.new(name)
        bone.head, bone.tail = head, tail
    for name, (_, _, parent) in specs.items():
        if parent:
            armature.edit_bones[name].parent = armature.edit_bones[parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    colors = {'cloth': (.12, .4, .7, 1), 'skin': (.8, .55, .35, 1),
              'boots': (.08, .1, .16, 1), 'ribbon': (.9, .6, .1, 1), 'face': (.04, .03, .04, 1)}
    materials = {}
    for name, color in colors.items():
        material = bpy.data.materials.new(name)
        material.diffuse_color = color
        material.use_nodes = True
        material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value = color
        materials[name] = material
    picture = bpy.data.images.new('Synthetic checker texture', width=4, height=4)
    picture.pixels = [value for y in range(4) for x in range(4) for value in ((.1,.35,.65,1) if (x+y)%2 else (.2,.5,.8,1))]
    picture.pack()
    tex = materials['cloth'].node_tree.nodes.new('ShaderNodeTexImage')
    tex.image = picture
    materials['cloth'].node_tree.links.new(tex.outputs['Color'], materials['cloth'].node_tree.nodes.get('Principled BSDF').inputs['Base Color'])

    def box(name, center, size, bone, material):
        bpy.ops.object.select_all(action='DESELECT')
        bpy.ops.mesh.primitive_cube_add(size=1, location=center)
        obj = bpy.context.object
        obj.name = name
        obj.dimensions = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(materials[material])
        obj.vertex_groups.new(name=bone).add(list(range(len(obj.data.vertices))), 1, 'REPLACE')
        obj.modifiers.new('Skin', 'ARMATURE').object = rig
        return obj

    box('Jacket', (0, 0, 1.12), (.4, .22, .45), 'spine', 'cloth')
    box('HipClothing', (0, 0, .85), (.36, .22, .16), 'hips', 'cloth')
    box('HeadMesh', (0, 0, 1.55), (.28, .24, .3), 'head', 'skin')
    for side, sign in [('left', 1), ('right', -1)]:
        for name, center, size, material in [
            ('UpperArm', (.325,0,1.32), (.25,.12,.14), 'cloth'),
            ('LowerArm', (.565,0,1.32), (.23,.11,.12), 'cloth'),
            ('Hand', (.74,0,1.32), (.12,.12,.1), 'skin'),
            ('UpperLeg', (.12,0,.655), (.15,.18,.39), 'cloth'),
            ('LowerLeg', (.12,0,.28), (.14,.16,.36), 'cloth'),
            ('Foot', (.12,-.05,.05), (.16,.27,.1), 'boots')]:
            box(side+name+'Mesh', (center[0]*sign, center[1], center[2]), size, side+name, material)
    box('Ribbon', (.19,.06,1.47), (.06,.04,.26), 'accessoryRoot', 'ribbon')
    box('RibbonEnd', (.19,.06,1.28), (.06,.04,.16), 'accessoryTip', 'ribbon')
    for name, center, size in [('LeftEye',(.065,-.127,1.59),(.04,.015,.035)),
                               ('RightEye',(-.065,-.127,1.59),(.04,.015,.035)),
                               ('Mouth',(0,-.127,1.48),(.065,.015,.018))]:
        obj = box(name, center, size, 'head', 'face')
        obj.shape_key_add(name='Basis')
        key = obj.shape_key_add(name='aa' if name == 'Mouth' else 'blink')
        for point in key.data:
            point.co.z *= 3 if name == 'Mouth' else .05
    # Both clips visibly move real weighted bones; rest pose is frame zero.
    for clip in ['idle', 'walk']:
        if rig.animation_data:
            rig.animation_data.action = None
        for name, amplitude in ([('head', .04)] if clip == 'idle' else [('leftUpperLeg', .22), ('rightUpperLeg', -.22)]):
            pose = rig.pose.bones[name]
            pose.rotation_mode = 'XYZ'
            for frame, angle in [(0, 0), (6, amplitude), (18, -amplitude), (24, 0)]:
                pose.rotation_euler = (angle, 0, 0)
                pose.keyframe_insert(data_path='rotation_euler', frame=frame)
        action = rig.animation_data.action
        action.name = clip
        track = rig.animation_data.nla_tracks.new()
        track.name = clip
        track.strips.new(clip, 0, action)
        rig.animation_data.action = None
    scene.frame_set(0)
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=False)


if __name__ == '__main__':
    create(sys.argv[-1])
