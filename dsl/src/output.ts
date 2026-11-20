// Own only compiler-produced files; check every previous digest before changing any file.
import { createHash } from "node:crypto";
import { existsSync, lstatSync, mkdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, join, relative, resolve } from "node:path";
import { diag, DiagnosticError } from "./diag.ts";

const MANIFEST = ".rj-generated.json";
const hash = (data: string | Uint8Array): string => createHash("sha256").update(data).digest("hex");

function destination(root: string, name: string): string {
  const dest = resolve(root, name);
  const rel = relative(resolve(root), dest);
  if (!rel || isAbsolute(rel) || rel.split(/[\\/]/).includes("..")) throw Error(`Invalid generated path: ${name}`);
  for (let p = dest; p !== resolve(root); p = dirname(p)) {
    if (existsSync(p) && lstatSync(p).isSymbolicLink()) throw Error(`Generated path is a symbolic link: ${name}`);
  }
  return dest;
}

// Seeds are written only when absent and are never recorded in the manifest: the target
// engine's own editor rewrites them (project.godot), which must not count as drift.
export function writeOutputs(root: string, files: Map<string, string | Uint8Array>, seeds: Map<string, string> = new Map()): string[] {
  if (existsSync(root) && lstatSync(root).isSymbolicLink()) throw Error("Output directory is a symbolic link");
  for (const name of seeds.keys()) {
    if (files.has(name)) throw Error(`Seed collides with a generated file: ${name}`);
    destination(root, name);
  }
  const manifest = join(root, MANIFEST);
  const previous: Record<string, string> = existsSync(manifest) ? JSON.parse(readFileSync(manifest, "utf8")).files : {};
  if (!previous || typeof previous !== "object" || Array.isArray(previous)) throw Error("Invalid generated manifest");
  for (const [name, digest] of Object.entries(previous)) {
    const dest = destination(root, name);
    if (!existsSync(dest) || hash(readFileSync(dest)) !== digest) {
      throw new DiagnosticError(diag("RJD4002", `generated file changed: ${name}`, { file: name }));
    }
  }
  for (const [name, content] of files) {
    const dest = destination(root, name);
    if (!(name in previous) && existsSync(dest) && hash(readFileSync(dest)) !== hash(content)) {
      throw new DiagnosticError(diag("RJD4002", `refusing to overwrite unmanaged file: ${name}`, { file: name }));
    }
  }
  const next: Record<string, string> = Object.create(null);
  mkdirSync(root, { recursive: true });
  for (const [name, content] of files) {
    const dest = destination(root, name);
    mkdirSync(dirname(dest), { recursive: true });
    const pending = dest + ".rjc-tmp";
    writeFileSync(pending, content);
    renameSync(pending, dest);
    next[name] = hash(content);
  }
  // A file that used to be generated and is now a seed stays on disk, handed over to the engine.
  for (const name of Object.keys(previous)) if (!files.has(name) && !seeds.has(name)) unlinkSync(destination(root, name));
  const seeded: string[] = [];
  for (const [name, content] of seeds) {
    const dest = destination(root, name);
    if (existsSync(dest)) continue;
    mkdirSync(dirname(dest), { recursive: true });
    writeFileSync(dest, content);
    seeded.push(name);
  }
  writeFileSync(manifest + ".tmp", JSON.stringify({ version: 1, files: next }, null, 2) + "\n");
  renameSync(manifest + ".tmp", manifest);
  return [...files.keys(), ...seeded];
}
