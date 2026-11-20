// Editor-only asset creation. Generated C++ uses the saved material in packaged games.
export const UNREAL_MATERIAL_SCRIPT = String.raw`
def material_color(value):
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return unreal.LinearColor(*(int(value[i:i+2], 16) / 255.0 for i in (0, 2, 4)), 1.0)


def build_materials(manifest, inventory, previous, report, tools, library):
    items = manifest.get("materials", [])
    if not items:
        return
    editing = unreal.MaterialEditingLibrary
    properties = unreal.MaterialProperty
    for item in items:
        entry = {"name": item["name"], "object_path": item["object_path"], "status": "failed"}
        report["materials"].append(entry)
        try:
            inputs = {p: inventory[p] for p in item["dependencies"]}
            signature = hashlib.sha256(json.dumps({"graph": 1, "spec": item, "inputs": inputs}, sort_keys=True).encode()).hexdigest()
            entry["signature"] = signature
            path = item["object_path"]
            if not re.fullmatch(r"/Game/RuoJing/Materials/(M_[A-Za-z0-9_]+)\.\1", path):
                raise ValueError("Invalid material destination: " + path)
            material = library.load_asset(path) if library.does_asset_exist(path) else None
            old = previous.get(path, {})
            if material:
                if not isinstance(material, unreal.Material) or old.get("signature") != signature or old.get("object_path") != path:
                    raise ValueError("Material destination already exists; use a fresh export directory: " + path)
            else:
                package, name = path.split(".")[0].rsplit("/", 1)
                material = tools.create_asset(name, package, unreal.Material, unreal.MaterialFactoryNew())
                if not material:
                    raise ValueError("Cannot create material: " + path)
                if item["opacity"] < 1:
                    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
                def node(cls, **values):
                    result = editing.create_material_expression(material, cls)
                    if not result:
                        raise ValueError("Cannot create material expression: " + str(cls))
                    for key, value in values.items():
                        result.set_editor_property(key, value)
                    return result
                def link(source, output, target, pin):
                    if not editing.connect_material_expressions(source, output, target, pin):
                        raise ValueError("Cannot connect material input: " + pin)
                def output(source, pin, prop):
                    if not editing.connect_material_property(source, pin, prop):
                        raise ValueError("Cannot connect material output: " + str(prop))
                color = node(unreal.MaterialExpressionVectorParameter, parameter_name="Color", default_value=material_color(item["color"]))
                emissive = node(unreal.MaterialExpressionVectorParameter, parameter_name="EmissiveColor", default_value=material_color(item["emissive_color"]))
                texture = None
                if item["texture"]:
                    image = library.load_asset(item["texture"])
                    if not isinstance(image, unreal.Texture2D):
                        raise ValueError("Material requires an imported Texture2D: " + item["texture"])
                    texture = node(unreal.MaterialExpressionTextureSampleParameter2D, parameter_name="Texture", texture=image)
                    base = node(unreal.MaterialExpressionMultiply)
                    link(color, "", base, "A")
                    link(texture, "RGB", base, "B")
                    output(base, "", properties.MP_BASE_COLOR)
                    glow = node(unreal.MaterialExpressionMultiply)
                    link(emissive, "", glow, "A")
                    link(texture, "RGB", glow, "B")
                    emissive = glow
                else:
                    output(color, "", properties.MP_BASE_COLOR)
                for key, parameter, prop in [("metallic", "Metallic", properties.MP_METALLIC), ("roughness", "Roughness", properties.MP_ROUGHNESS)]:
                    scalar = node(unreal.MaterialExpressionScalarParameter, parameter_name=parameter, default_value=item[key])
                    output(scalar, "", prop)
                strength = node(unreal.MaterialExpressionScalarParameter, parameter_name="Emission", default_value=item["emission"])
                glow = node(unreal.MaterialExpressionMultiply)
                link(emissive, "", glow, "A")
                link(strength, "", glow, "B")
                output(glow, "", properties.MP_EMISSIVE_COLOR)
                opacity = node(unreal.MaterialExpressionScalarParameter, parameter_name="Opacity", default_value=item["opacity"])
                if texture:
                    alpha = node(unreal.MaterialExpressionMultiply)
                    link(opacity, "", alpha, "A")
                    link(texture, "A", alpha, "B")
                    opacity = alpha
                output(opacity, "", properties.MP_OPACITY)
                errors = editing.recompile_material(material)
                if errors:
                    raise ValueError("Material compilation failed: " + str(errors))
                if not library.save_loaded_asset(material):
                    raise ValueError("Cannot save material: " + path)
            for key, parameter in [("metallic", "Metallic"), ("roughness", "Roughness"), ("emission", "Emission"), ("opacity", "Opacity")]:
                if abs(editing.get_material_default_scalar_parameter_value(material, parameter) - item[key]) > 0.00001:
                    raise ValueError("Material parameter mismatch: " + parameter)
            if item["texture"]:
                image = editing.get_material_default_texture_parameter_value(material, "Texture")
                if not image or image.get_path_name() != item["texture"]:
                    raise ValueError("Material texture binding mismatch")
            entry["status"] = "unchanged" if old.get("signature") == signature else "created"
        except Exception as error:
            entry["error"] = str(error)
            report["errors"].append(item["name"] + ": " + str(error))

`;
