import { createHash } from "node:crypto";
import { posix } from "node:path";
import type { Ir } from "./ir.ts";
import type { Diagnostic, Pos } from "./diag.ts";
import { diag } from "./diag.ts";
import { unrealAssetName, unrealMaterialPath } from "./gen/unreal-asset-names.ts";
import { UNREAL_IMPORT_SCRIPT } from "./unreal-import.ts";

type Asset = { source: string; kind: "model" | "audio" | "texture"; name: string; object_path: string; clips: string[]; dependencies: string[] };

/** Check dependency closure before writing any generated output. All paths stay relative. */
export function unrealAssets(ir: Ir, files: Map<string, Uint8Array>): {
  diagnostics: Diagnostic[]; files: Map<string, string>;
} {
  const diagnostics: Diagnostic[] = [];
  const assets = new Map<string, Asset>();
  const names = new Map<string, string>();
  const fail = (message: string, pos: Pos = {}) => diagnostics.push(diag("RJD4005", message, pos,
    "将依赖保存到工程 assets/ 内，修正源码中的路径后重新导出"));
  function document(path: string, data: Uint8Array): { animations?: { name?: string }[]; buffers?: { uri?: string }[]; images?: { uri?: string }[] } {
    const bytes = Buffer.from(data);
    if (path.toLowerCase().endsWith(".glb")) {
      if (bytes.length < 20 || bytes.toString("ascii", 0, 4) !== "glTF" || bytes.readUInt32LE(4) !== 2
        || bytes.readUInt32LE(8) !== bytes.length || bytes.readUInt32LE(16) !== 0x4e4f534a
        || bytes.readUInt32LE(12) > bytes.length - 20) throw Error("无效的 GLB 2 文件");
      return JSON.parse(bytes.toString("utf8", 20, 20 + bytes.readUInt32LE(12)).replace(/\0+$/, ""));
    }
    return JSON.parse(bytes.toString("utf8"));
  }
  function model(path: string, data: Uint8Array): { clips: string[]; dependencies: string[] } {
    try {
      const doc = document(path, data);
      const dependencies = new Set<string>();
      for (const item of [...(doc.buffers ?? []), ...(doc.images ?? [])]) {
        if (!item.uri || item.uri.startsWith("data:")) continue;
        const uri = decodeURIComponent(item.uri).replaceAll("\\", "/");
        const dependency = posix.normalize(posix.join(posix.dirname(path), uri));
        if (/^[a-z]+:|^\//i.test(uri) || !dependency.startsWith("assets/") || !files.has(dependency)) {
          fail(`模型 ${path} 缺少本地依赖 ${item.uri}`);
        } else {
          dependencies.add("Content/Imported/" + dependency.slice(7));
        }
      }
      return { clips: (doc.animations ?? []).map(a => a.name ?? "").filter(Boolean), dependencies: [...dependencies].sort() };
    } catch (error) {
      fail(`模型 ${path} 无法读取：${(error as Error).message}`);
      return { clips: [], dependencies: [] };
    }
  }
  function add(path: string, kind: Asset["kind"], pos: Pos = {}) {
    const normalized = path.replaceAll("\\", "/");
    if (!normalized.startsWith("assets/") || normalized !== posix.normalize(normalized) || !files.has(normalized)) {
      fail(`找不到 ${kind} 资产 ${path}`, pos);
      return;
    }
    if (assets.has(normalized)) return;
    const name = unrealAssetName(normalized);
    const previous = names.get(name.toLowerCase());
    if (previous && previous !== normalized) fail(`UE 资产名称冲突：${previous} 与 ${normalized}`, pos);
    names.set(name.toLowerCase(), normalized);
    const data = files.get(normalized)!;
    const modelData = kind === "model" && /\.(glb|gltf)$/i.test(normalized) ? model(normalized, data) : { clips: [], dependencies: [] };
    assets.set(normalized, { source: "Content/Imported/" + normalized.slice(7), kind, name,
      object_path: `/Game/Imported/${name}.${name}`, ...modelData });
  }
  for (const e of ir.entityTypes) {
    if (e.mesh?.shape.shape === "model") add(String(e.mesh.shape.p["path"]), "model", e.pos);
    if (e.audio) add(e.audio.path, "audio", e.pos);
  }
  for (const a of ir.audios) add(a.path, "audio");
  for (const m of ir.materials) if (m.texture) add(m.texture, "texture");
  const materials = ir.materials.map(m => ({
    name: m.name, object_path: unrealMaterialPath(m), color: m.color, metallic: m.metallic,
    roughness: m.roughness, emission: m.emission, opacity: m.opacity, emissive_color: m.emissiveColor ?? m.color,
    texture: m.texture ? assets.get(m.texture.replaceAll("\\", "/"))?.object_path : null,
    dependencies: m.texture ? ["Content/Imported/" + m.texture.replaceAll("\\", "/").slice(7)] : [],
  }));
  const inventory = [...files.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([path, data]) => ({
    path: "Content/Imported/" + path.slice(7), size: data.byteLength,
    sha256: createHash("sha256").update(data).digest("hex"),
  }));
  return { diagnostics, files: new Map([
    ["Tools/asset-manifest.json", JSON.stringify({ schema: 1, target: "unreal", files: inventory,
      assets: [...assets.values()].sort((a, b) => a.source.localeCompare(b.source)), materials }, null, 2) + "\n"],
    ["Tools/import_assets.py", UNREAL_IMPORT_SCRIPT],
  ]) };
}
