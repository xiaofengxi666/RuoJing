"""Unreal Editor Python commandlet: light an imported GLB in an isolated scene."""
import hashlib
import json
import math
from pathlib import Path
import struct
import zlib

import unreal


def png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def capture(component, world, target, path, size):
    component.capture_scene()
    samples = unreal.RenderingLibrary.read_render_target_raw(world, target, normalize=False)
    if len(samples) != size * size:
        raise RuntimeError("Incomplete GPU readback")
    data = bytearray()
    for index, color in enumerate(samples):
        if index % size == 0:
            data.append(0)
        alpha = max(0., min(1., 1. - color.a))
        for linear in (color.r, color.g, color.b):
            linear = max(0., linear) / alpha if alpha else 0.
            srgb = 12.92 * linear if linear <= .0031308 else 1.055 * linear ** (1 / 2.4) - .055
            data.append(round(255 * min(1., srgb)))
        data.append(round(255 * alpha))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", zlib.compress(data)) + png_chunk(b"IEND", b""))


def main():
    folder = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    model = folder / "character.glb"
    task = unreal.AssetImportTask()
    task.filename, task.destination_path, task.automated, task.save = str(model), "/Game/Fixture", True, True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    meshes = [item for item in task.get_objects() if isinstance(item, unreal.SkeletalMesh)]
    if not meshes:
        raise RuntimeError("No skeletal mesh imported from the approved model")
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    subjects = []
    for mesh in meshes:
        actor = actors.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector())
        actor.skeletal_mesh_component.set_skeletal_mesh_asset(mesh)
        subjects.append(actor)
    unreal.AutomationLibrary.finish_loading_before_screenshot()
    boxes = [actor.get_actor_bounds(False) for actor in subjects]
    low = [min(getattr(center, axis) - getattr(extent, axis) for center, extent in boxes) for axis in 'xyz']
    high = [max(getattr(center, axis) + getattr(extent, axis) for center, extent in boxes) for axis in 'xyz']
    center = unreal.Vector(*[(minimum + maximum) / 2 for minimum, maximum in zip(low, high)])
    width = max(maximum - minimum for minimum, maximum in zip(low, high)) * 1.35
    key = actors.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(), unreal.Rotator(pitch=-28, yaw=-60))
    key.light_component.set_mobility(unreal.ComponentMobility.MOVABLE)
    fill = actors.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(), unreal.Rotator(pitch=-15, yaw=-145))
    fill.light_component.set_mobility(unreal.ComponentMobility.MOVABLE)
    fill.light_component.set_intensity(.8)
    capture_actor = actors.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector())
    component = capture_actor.capture_component2d
    component.set_editor_property("capture_every_frame", False)
    component.set_editor_property("capture_on_movement", False)
    component.set_editor_property("projection_type", unreal.CameraProjectionMode.ORTHOGRAPHIC)
    component.set_editor_property("ortho_width", width)
    component.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_SCENE_COLOR_HDR)
    component.set_editor_property("primitive_render_mode", unreal.SceneCapturePrimitiveRenderMode.PRM_USE_SHOW_ONLY_LIST)
    component.set_editor_property("show_only_actors", subjects)
    size = 128
    target = unreal.RenderingLibrary.create_render_target2d(world, size, size, unreal.TextureRenderTargetFormat.RTF_RGBA16F, unreal.LinearColor(0, 0, 0, 1))
    component.set_editor_property("texture_target", target)
    for filename, angle, intensity in [("control.png", 0, 0.), ("turn_0001.png", 0, 3.), ("turn_0002.png", 25, 3.), ("turn_0010.png", 50, 3.)]:
        radians = math.radians(angle)
        location = center + unreal.Vector(-math.sin(radians) * width * 2, math.cos(radians) * width * 2, width * .12)
        capture_actor.set_actor_location_and_rotation(location, unreal.MathLibrary.find_look_at_rotation(location, center), False, False)
        key.light_component.set_intensity(intensity)
        capture(component, world, target, folder / filename, size)
    (folder / "capture.json").write_text(json.dumps(dict(engine=unreal.SystemLibrary.get_engine_version(),
        source_sha256=hashlib.sha256(model.read_bytes()).hexdigest(), meshes=[mesh.get_name() for mesh in meshes],
        size=size, ortho_width_cm=width, camera_angles=[0, 25, 50], key_intensity=[0, 3], fill_intensity=.8)), encoding="utf-8")


main()
