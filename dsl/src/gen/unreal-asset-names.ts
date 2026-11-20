// Stable names used by both emitted C++ references and the asset import manifest.
import type { IrMaterial } from "../ir.ts";

function shortHash(value: string): string {
  let hash = 2166136261;
  for (const char of value) hash = Math.imul(hash ^ char.codePointAt(0)!, 16777619) >>> 0;
  return hash.toString(16).padStart(8, "0");
}

export function unrealAssetName(path: string): string {
  const relative = path.replaceAll("\\", "/").replace(/^assets\//, "");
  const basename = relative.split("/").at(-1)!.replace(/\.[^.]*$/, "");
  const safe = basename.replace(/[^A-Za-z0-9_]/g, "_") || "Asset";
  if (basename === safe && !relative.includes("/")) return safe;
  return safe + "_" + shortHash(relative);
}

export function unrealMaterialName(material: IrMaterial): string {
  const m = material;
  const revision = shortHash(JSON.stringify([m.color, m.metallic, m.roughness, m.emission, m.opacity,
    m.emissiveColor ?? m.color, m.texture?.replaceAll("\\", "/") ?? null]));
  return "M_" + unrealAssetName(`assets/materials/${m.name}.rjmat`) + "_" + revision;
}

export function unrealMaterialPath(material: IrMaterial): string {
  const asset = unrealMaterialName(material);
  return `/Game/RuoJing/Materials/${asset}.${asset}`;
}
