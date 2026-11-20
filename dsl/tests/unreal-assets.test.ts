import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compileProject } from "../src/api.ts";
import { unrealAssetName } from "../src/gen/unreal-asset-names.ts";

const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
function project(run: (root: string) => void) {
  const prefix = join(tmpdir(), "rj-ue-delivery-");
  const root = mkdtempSync(prefix);
  try { run(root); } finally {
    assert.ok(resolve(root).startsWith(resolve(prefix)));
    rmSync(root, { recursive: true, force: true });
  }
}
function command(root: string, action = "build", flags: string[] = []) {
  const result = spawnSync(process.execPath, [cli, action, root, "--target", "unreal", ...flags], { encoding: "utf8", windowsHide: true });
  assert.equal(result.error, undefined);
  return { status: result.status, data: JSON.parse(result.stdout) };
}

test("UE delivery includes complete relative dependencies and matching runtime names", () => project(root => {
  const source = `game Delivery 3d
material Rock { color #fff texture "assets/texture.png" metallic 0.3 roughness 0.6 emission 0.2 opacity 0.5 }
entity Hero { mesh model { path "assets/models/hero-v2.gltf" } }
audio Hit "assets/hit.wav"
spawn Hero at (0,0,0)`;
  writeFileSync(join(root, "main.rj"), source);
  mkdirSync(join(root, "assets/models"), { recursive: true });
  const model = JSON.stringify({ asset: { version: "2.0" }, buffers: [{ uri: "geometry.bin" }], images: [{ uri: "../texture.png" }] });
  writeFileSync(join(root, "assets/models/hero-v2.gltf"), model);
  writeFileSync(join(root, "assets/models/geometry.bin"), Buffer.from([0, 128, 255]));
  writeFileSync(join(root, "assets/texture.png"), "texture");
  writeFileSync(join(root, "assets/hit.wav"), "sound");
  const built = command(root);
  assert.equal(built.status, 0, JSON.stringify(built.data));
  const out = join(root, "export/unreal");
  const manifest = JSON.parse(readFileSync(join(out, "Tools/asset-manifest.json"), "utf8"));
  assert.equal(manifest.files.length, 4);
  for (const item of manifest.files) {
    assert.equal(item.sha256, createHash("sha256").update(readFileSync(join(out, item.path))).digest("hex"));
    assert.equal(item.path.includes(root), false);
  }
  const asset = manifest.assets.find((a: { kind: string }) => a.kind === "model");
  assert.deepEqual(asset.dependencies, ["Content/Imported/models/geometry.bin", "Content/Imported/texture.png"]);
  const generated = compileProject([{ path: "main.rj", source }], "unreal");
  assert.ok(generated.files.some(f => f.content.includes(`T.Mesh.Path = TEXT("${asset.name}")`)));
  assert.equal(asset.object_path, `/Game/Imported/${asset.name}.${asset.name}`);
  const material = manifest.materials[0];
  assert.equal(material.texture, "/Game/Imported/texture.texture");
  assert.deepEqual(material.dependencies, ["Content/Imported/texture.png"]);
  assert.equal(material.metallic, 0.3);
  assert.equal(material.opacity, 0.5);
  assert.ok(generated.files.some(f => f.content.includes(`M.Asset = TEXT("${material.object_path}")`)));
  assert.notEqual(unrealAssetName("assets/other/hero-v2.gltf"), asset.name);
  assert.ok(readFileSync(join(out, "Tools/import_assets.py"), "utf8").includes("manifest_sha256"));
  assert.ok(readFileSync(join(out, "README.md"), "utf8").includes("Tools/import_assets.py"));
  const projectFile = JSON.parse(readFileSync(join(out, "Delivery.uproject"), "utf8"));
  assert.ok(projectFile.Plugins.some((p: { Name: string; Enabled: boolean }) => p.Name === "PythonScriptPlugin" && p.Enabled));
}));

test("missing model or glTF dependencies fail before replacing the last export", () => project(root => {
  writeFileSync(join(root, "main.rj"), 'game Delivery 3d\nentity Hero { mesh model { path "assets/hero.gltf" } }');
  mkdirSync(join(root, "assets"));
  writeFileSync(join(root, "assets/hero.gltf"), JSON.stringify({ asset: { version: "2.0" } }));
  assert.equal(command(root).status, 0);
  const manifest = readFileSync(join(root, "export/unreal/Tools/asset-manifest.json"), "utf8");
  writeFileSync(join(root, "assets/hero.gltf"), JSON.stringify({ buffers: [{ uri: "missing.bin" }] }));
  for (const action of ["check", "build"]) {
    const failed = command(root, action);
    assert.equal(failed.status, 1);
    assert.ok(failed.data.diagnostics.some((d: { code: string; message: string }) => d.code === "RJD4005" && d.message.includes("missing.bin")));
  }
  assert.equal(readFileSync(join(root, "export/unreal/Tools/asset-manifest.json"), "utf8"), manifest);
  unlinkSync(join(root, "assets/hero.gltf"));
  assert.equal(command(root).status, 1);
}));

test("changing material settings exports a new asset reference and preserves the previous asset", () => project(root => {
  const source = 'game Revisions 3d\nmaterial Ground { color #fff roughness 0.4 }\nentity Floor { mesh plane { width 4 height 4 material Ground } }';
  writeFileSync(join(root, "main.rj"), source);
  assert.equal(command(root).status, 0);
  const out = join(root, "export/unreal");
  const first = JSON.parse(readFileSync(join(out, "Tools/asset-manifest.json"), "utf8")).materials[0];
  const oldFile = join(out, "Content", first.object_path.split(".")[0].slice("/Game/".length) + ".uasset");
  mkdirSync(join(out, "Content/RuoJing/Materials"), { recursive: true });
  writeFileSync(oldFile, "existing UE material");
  writeFileSync(join(root, "main.rj"), source.replace("#fff", "#f00"));
  assert.equal(command(root).status, 0);
  const second = JSON.parse(readFileSync(join(out, "Tools/asset-manifest.json"), "utf8")).materials[0];
  assert.notEqual(second.object_path, first.object_path);
  assert.equal(readFileSync(oldFile, "utf8"), "existing UE material");
  writeFileSync(join(root, "main.rj"), source);
  assert.equal(command(root).status, 0);
  const restored = JSON.parse(readFileSync(join(out, "Tools/asset-manifest.json"), "utf8")).materials[0];
  assert.equal(restored.object_path, first.object_path);
}));

test("UE assets cannot depend on paths outside the delivered asset directory", () => project(root => {
  writeFileSync(join(root, "main.rj"), 'game Delivery 3d\nentity Hero { mesh model { path "assets/hero.gltf" } }');
  mkdirSync(join(root, "assets"));
  for (const uri of ["../../outside.bin", "https://example.invalid/model.bin", "%2foutside.bin"]) {
    writeFileSync(join(root, "assets/hero.gltf"), JSON.stringify({ buffers: [{ uri }] }));
    const failed = command(root);
    assert.equal(failed.status, 1, uri);
    assert.ok(failed.data.diagnostics.some((d: { code: string }) => d.code === "RJD4005"));
    assert.equal(existsSync(join(root, "export/unreal")), false);
  }
}));

test("optional DreamShader materials use the imported texture and a separate runtime asset; drift is protected", () => project(root => {
  writeFileSync(join(root, "main.rj"), `game Paint 3d
material Solid { color #f00 roughness 0.85 }
material Glass { color #0f0 emissiveColor #00f metallic 0.3 roughness 0.2 emission 2 opacity 0.4 texture "assets/sub/stone-wall.png" }`);
  mkdirSync(join(root, "assets/sub"), { recursive: true });
  writeFileSync(join(root, "assets/sub/stone-wall.png"), "texture");
  const out = join(root, "export/unreal");
  const outputs = (flags: string[] = []) => {
    const result = command(root, "build", flags);
    assert.equal(result.status, 0, JSON.stringify(result.data));
    return (result.data.outputs as string[]).filter(name => name.endsWith(".dss"));
  };
  assert.deepEqual(outputs(), []);
  const paths = outputs(["--ue-materials", "dreamshader"]);
  assert.equal(paths.length, 2);
  const glass = paths.find(name => name.includes("M_Glass_"))!;
  const solid = paths.find(name => name.includes("M_Solid_"))!;
  const content = readFileSync(join(out, glass), "utf8");
  const texture = unrealAssetName("assets/sub/stone-wall.png");
  assert.ok(content.includes(`/// @default /Game/Imported/${texture}\n`));
  for (const part of ["BlendMode = Translucent", "float3(0, 1, 0)", "float3(0, 0, 1)", "Metallic = 0.3", "Roughness = 0.2",
    "Emission = 2", "Opacity = 0.4", "m.BaseColor = Color * texel.rgb", "m.Opacity = Opacity * texel.a"]) assert.ok(content.includes(part), part);
  const opaque = readFileSync(join(out, solid), "utf8");
  assert.match(opaque, /BlendMode = Opaque/);
  assert.doesNotMatch(opaque, /m\.Opacity|Texture2D/);
  const name = glass.split("/").at(-1)!.slice(0, -4);
  const cpp = readFileSync(join(out, "Source/Paint/RjGameData.cpp"), "utf8");
  assert.ok(cpp.includes(`/Game/RuoJing/DreamShader/${name}.${name}`));
  assert.ok(cpp.includes(`/Game/RuoJing/Materials/${name}.${name}`));

  const descriptor = join(out, "Paint.uproject");
  const projectData = JSON.parse(readFileSync(descriptor, "utf8"));
  projectData.Plugins.push({ Name: "DreamShader", Enabled: true });
  writeFileSync(descriptor, JSON.stringify(projectData));
  assert.deepEqual(outputs(), paths);
  assert.deepEqual(outputs(["--ue-materials", "native"]), []);
  assert.ok(paths.every(path => !existsSync(join(out, path))));
  assert.deepEqual(outputs(), paths);
  writeFileSync(join(out, glass), content + "\n");
  const drift = command(root, "build", ["--ue-materials", "native"]);
  assert.equal(drift.status, 1);
  assert.ok(drift.data.diagnostics.some((item: { code: string }) => item.code === "RJD4002"));
  assert.equal(readFileSync(join(out, glass), "utf8"), content + "\n");
}));
