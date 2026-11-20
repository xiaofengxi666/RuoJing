import type { IrMaterial } from "../ir.ts";
import { hexRgb } from "../ir.ts";
import { unrealAssetName, unrealMaterialName } from "./unreal-asset-names.ts";

export function dreamShaderMaterial(material: IrMaterial) {
  const name = unrealMaterialName(material);
  const rgb = (hex: string) => `float3(${hexRgb(hex).map(channel => channel / 255).join(", ")})`;
  const texture = material.texture ? `/Game/Imported/${unrealAssetName(material.texture)}` : null;
  const translucent = material.opacity < 1;
  const lines = [
    `#pragma material(Domain = Surface, ShadingModel = DefaultLit, BlendMode = ${translucent ? "Translucent" : "Opaque"})`,
    "", `uniform float3 Color = ${rgb(material.color)};`,
    `uniform float3 EmissiveColor = ${rgb(material.emissiveColor ?? material.color)};`,
    `uniform float Metallic = ${material.metallic};`, `uniform float Roughness = ${material.roughness};`,
    `uniform float Emission = ${material.emission};`,
  ];
  if (translucent) lines.push(`uniform float Opacity = ${material.opacity};`);
  if (texture) lines.push(`/// @default ${texture}`, "uniform Texture2D Texture;");
  lines.push("", `export void ${name}(inout material m)`, "{");
  if (texture) lines.push("    float4 texel = Texture.Sample(UE.TexCoord(CoordinateIndex = 0));");
  lines.push(`    m.BaseColor = Color${texture ? " * texel.rgb" : ""};`,
    "    m.Metallic = Metallic;", "    m.Roughness = Roughness;",
    `    m.EmissiveColor = EmissiveColor * Emission${texture ? " * texel.rgb" : ""};`);
  if (translucent) lines.push(`    m.Opacity = Opacity${texture ? " * texel.a" : ""};`);
  return { path: `DShader/RuoJing/DreamShader/${name}.dss`, objectPath: `/Game/RuoJing/DreamShader/${name}.${name}`,
    content: [...lines, "}", ""].join("\n") };
}
