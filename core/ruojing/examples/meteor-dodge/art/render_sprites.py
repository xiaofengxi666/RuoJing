"""Render the original flight sprites with Blender's background renderer."""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def material(name, color, metal=0.0, roughness=0.42, glow=0.0):
    surface = bpy.data.materials.new(name)
    surface.diffuse_color = (*color, 1)
    surface.use_nodes = True
    shader = surface.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Emission Color"].default_value = (*color, 1)
    shader.inputs["Emission Strength"].default_value = glow
    return surface


def finish(obj, name, surface, bevel=0):
    obj.name = name
    obj.data.materials.append(surface)
    if bevel:
        edges = obj.modifiers.new("Machined edges", "BEVEL")
        edges.width = bevel
        edges.segments = 3
        obj.modifiers.new("Face weighted normals", "WEIGHTED_NORMAL")
    return obj


def box(name, position, size, surface, bevel=0.03, angle=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=position, rotation=(0, 0, angle))
    obj = bpy.context.object
    obj.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(obj, name, surface, bevel)


def prism(name, outline, top, bottom, surface):
    # Counter-clockwise footprint, with independently tapered stations along the hull.
    area = sum(x * ny - y * nx for (x, y), (nx, ny) in zip(outline, outline[1:] + outline[:1]))
    if area < 0:
        outline = outline[::-1]
    count = len(outline)
    vertices = [(x, y, z) for z in (bottom, top) for x, y in outline]
    faces = [list(range(count - 1, -1, -1)), list(range(count, 2 * count))]
    faces.extend((i, (i + 1) % count, (i + 1) % count + count, i + count) for i in range(count))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return finish(obj, name, surface, 0.032)


def cylinder(name, position, radius, depth, surface, sides=32, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=sides, radius=radius, depth=depth, location=position, rotation=rotation)
    return finish(bpy.context.object, name, surface, 0.02)


def ring(name, center, radius, tube, surface):
    bpy.ops.mesh.primitive_torus_add(major_segments=72, minor_segments=10, location=center,
                                    major_radius=radius, minor_radius=tube)
    obj = finish(bpy.context.object, name, surface)
    for face in obj.data.polygons:
        face.use_smooth = True


def palette():
    return {
        "ceramic": material("Ceramic enamel", (0.72, 0.75, 0.62), 0.26, 0.31),
        "panel": material("Brushed titanium", (0.31, 0.42, 0.41), 0.63, 0.36),
        "frame": material("Graphite alloy", (0.055, 0.093, 0.12), 0.62, 0.35),
        "rubber": material("Thruster recess", (0.024, 0.043, 0.05), 0.34, 0.67),
        "copper": material("Oxidized copper trim", (0.72, 0.28, 0.066), 0.58, 0.32),
        "brass": material("Warm metal", (0.78, 0.49, 0.24), 0.57, 0.38),
        "glass": material("Jade cockpit", (0.039, 0.23, 0.25), 0.72, 0.14, .14),
        "cyan": material("Cyan electronics", (0.11, 0.85, 0.78), 0.18, 0.29, 2.4),
        "warm": material("Warm indicators", (1.0, 0.42, 0.115), 0.12, 0.31, 1.7),
    }


def ship(m):
    prism("Main fuselage", [(0, 2.58), (-.29, 1.45), (-.51, .24), (-.47, -1.24),
                            (-.25, -1.66), (.25, -1.66), (.47, -1.24), (.51, .24), (.29, 1.45)],
          .12, -.25, m["frame"])
    prism("Ivory nose", [(0, 2.60), (-.27, 1.44), (-.40, .38), (-.30, -.09),
                        (.30, -.09), (.40, .38), (.27, 1.44)], .30, .09, m["ceramic"])
    prism("Nose stripe", [(0, 2.52), (-.056, 1.94), (-.076, 1.35), (.075, 1.35), (.056, 1.94)],
          .319, .285, m["copper"])
    prism("Cockpit gasket", [(0, 1.39), (-.31, .74), (-.30, .17), (0, -.18),
                            (.30, .17), (.31, .74)], .37, .17, m["rubber"])
    prism("Armoured canopy", [(0, 1.29), (-.25, .72), (-.23, .22), (0, -.07),
                              (.23, .22), (.25, .72)], .47, .31, m["glass"])
    for side in (-1, 1):
        def wing(points):
            return [(side * x, y) for x, y in points]
        prism("Wing spar", wing([(.29, .75), (1.77, -.23), (1.95, -1.33),
                                (1.42, -1.56), (.87, -1.14), (.35, -.86)]), .04, -.18, m["frame"])
        prism("Wing enamel", wing([(.40, .61), (1.68, -.29), (1.77, -1.20),
                                  (1.43, -1.32), (.74, -.84), (.38, -.58)]), .17, -.02, m["ceramic"])
        prism("Wing recess", wing([(.51, .39), (1.51, -.34), (1.40, -.59), (.72, -.29)]),
              .185, .12, m["panel"])
        prism("Copper wing tip", wing([(1.66, -.27), (1.82, -.37), (1.97, -1.31), (1.78, -1.42),
                                       (1.71, -1.13)]), .15, -.12, m["copper"])
        box("Power cell", (side * .58, -.89, .11), (.30, 1.18, .44), m["panel"], .065)
        for slot in range(4):
            box("Heat sink", (side * .59, -.69 - slot * .13, .35), (.22, .047, .051), m["rubber"], .012)
        axis = (math.pi / 2, 0, 0)
        cylinder("Thruster shroud", (side * .56, -1.49, .05), .22, .42, m["frame"], rotation=axis)
        cylinder("Thruster collar", (side * .56, -1.68, .05), .176, .10, m["brass"], rotation=axis)
        cylinder("Plasma exit", (side * .56, -1.74, .05), .123, .035, m["cyan"], rotation=axis)
        box("Wing marker", (side * 1.70, -1.18, .164), (.092, .135, .038), m["warm"], .025)
        box("Canopy rail", (side * .21, .45, .47), (.037, .35, .041), m["cyan"], .009, side * .14)
        for x, y in [(.37, 1.02), (.93, -.54), (1.44, -.95)]:
            cylinder("Flush fastener", (side * x, y, .183), .031, .033, m["brass"], sides=12)
    box("Dorsal armour panel", (0, -.68, .26), (.43, 1.0, .20), m["ceramic"], .06)
    for offset in range(3):
        box("Reactor status", (0, -.44 - .16 * offset, .372), (.20, .047, .04), m["cyan"], .013)
    box("Keel", (0, -1.34, .05), (.24, .54, .35), m["panel"], .05)


def relay(m):
    cylinder("Hub", (0, 0, 0), 1.03, .55, m["frame"], 12)
    cylinder("Top housing", (0, 0, .35), .75, .25, m["brass"], 12)
    cylinder("Signal well", (0, 0, .49), .55, .13, m["rubber"], 16)
    cylinder("Signal coil", (0, 0, .57), .38, .14, m["glass"], 16)
    ring("Reactor ring", (0, 0, .66), .35, .043, m["cyan"])
    cylinder("Reactor cap", (0, 0, .7), .15, .14, m["cyan"], 10)

    for arm in range(3):
        angle = math.pi / 6 + arm * math.tau / 3
        cos, sin = math.cos(angle), math.sin(angle)

        def point(radius, side=0, z=0):
            return (cos * radius - sin * side, sin * radius + cos * side, z)

        box("Load beam", point(1.48, z=-.03), (1.55, .4, .31), m["frame"], .063, angle)
        box("Outer module", point(2.11, z=.03), (.86, .68, .52), m["panel"], .085, angle)
        box("Heat shield", point(2.23, z=.29), (.56, .56, .11), m["ceramic"], .037, angle)
        box("Docking bay", point(1.76, z=.31), (.30, .44, .19), m["copper"], .044, angle)
        for side in (-1, 1):
            box("Solar array spar", point(1.58, side * .68, .06), (.16, .98, .12), m["brass"], .028, angle)
            for i in range(3):
                box("Solar tile", point(1.35 + .22 * i, side * .87, .13), (.19, .66, .09), m["glass"], .025, angle)
                box("Array contact", point(1.35 + .22 * i, side * 1.17, .195), (.105, .073, .03),
                    m["cyan"], .014, angle)
            box("Hull marker", point(2.46, side * .21, .29), (.14, .09, .055), m["warm"], .018, angle)
        for i in range(3):
            cylinder("Fastener", point(1.04 + i * .16, 0, .16), .055, .07, m["ceramic"], 8)


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def render(output, name, model, camera_position, focus, size):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("Orbital ambient")
    scene.world.color = (.20, .23, .26)
    model(palette())
    bpy.ops.object.camera_add(location=camera_position)
    camera = bpy.context.object
    look_at(camera, focus)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = size
    scene.camera = camera
    for position, power, color, aperture in [
        ((-4, 3, 7), 1050, (0.78, 0.96, 1.0), 5.0),
        ((4, -4, 4), 680, (1.0, .64, .36), 3.5),
        ((1, 4, 1), 540, (.28, .83, 1.0), 2.4),
    ]:
        bpy.ops.object.light_add(type="AREA", location=position)
        lamp = bpy.context.object
        lamp.data.energy = power
        lamp.data.color = color
        lamp.data.shape = "DISK"
        lamp.data.size = aperture
        look_at(lamp, (0, 0, 0))
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 20
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.render.filepath = str(output / f"{name}.png")
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    output = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    render(output, "interceptor", ship, (1.4, -6, 11), (0, .18, 0), 5.6)
    render(output, "relay", relay, (1.5, -7.6, 9), (0, 0, .10), 5.9)
