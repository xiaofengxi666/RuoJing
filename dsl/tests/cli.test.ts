import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

test("CLI builds TS projects with assets and native modules, and rejects output drift", () => {
  const prefix = join(tmpdir(), "rj-cli-");
  const root = mkdtempSync(prefix);
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  const run = (command: string) => {
    const result = spawnSync(process.execPath, [cli, command, root], { encoding: "utf8", windowsHide: true });
    assert.equal(result.error, undefined);
    return { status: result.status, data: JSON.parse(result.stdout) };
  };
  try {
    writeFileSync(join(root, "main.rj.ts"), `game("CLI", "2d");
declare function shake(amount: number): void;
class Player { start() { shake(1); } }
spawn(Player, vec2(0, 0));`);
    mkdirSync(join(root, "assets"));
    const asset = Buffer.from([0, 1, 128, 255]);
    writeFileSync(join(root, "assets", "sample.bin"), asset);
    mkdirSync(join(root, "native", "web"), { recursive: true });
    const native = "export function shake(amount) { return amount; }\n";
    writeFileSync(join(root, "native", "web", "shake.mjs"), native);
    assert.equal(run("check").status, 0);
    assert.match(run("outline").data.text, /extern fn shake/);
    assert.equal(run("build").data.ok, true);
    const out = join(root, "export", "web");
    assert.deepEqual(readFileSync(join(out, "assets", "sample.bin")), asset);
    assert.equal(readFileSync(join(out, "src", "native", "shake.js"), "utf8"), native);
    const original = readFileSync(join(out, "index.html"), "utf8");
    appendFileSync(join(out, "src", "main.js"), "\n// hand edited\n");
    writeFileSync(join(root, "main.rj.ts"), 'game("New title", "2d");');
    const refused = run("build");
    assert.equal(refused.status, 1);
    assert.match(refused.data.error, /RJD4002/);
    assert.equal(refused.data.diagnostics[0].code, "RJD4002");
    assert.equal(refused.data.diagnostics[0].severity, "error");
    assert.equal(refused.data.diagnostics[0].file, "src/main.js");
    assert.ok(refused.data.diagnostics[0].hint);
    assert.equal(readFileSync(join(out, "index.html"), "utf8"), original);
  } finally {
    assert.ok(resolve(root).startsWith(resolve(prefix)), "cleanup stays in the allocated temporary directory");
    rmSync(root, { recursive: true, force: true });
  }
});

test("CLI explains registered diagnostic contracts without a project and rejects unknown codes", () => {
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  for (const code of ["RJD4002", "RJD3013"]) {
    const result = spawnSync(process.execPath, [cli, "explain", code], { encoding: "utf8", windowsHide: true });
    assert.equal(result.status, 0, result.stderr);
    const { diagnostic } = JSON.parse(result.stdout);
    assert.equal(diagnostic.code, code);
    assert.ok(diagnostic.title && diagnostic.cause && diagnostic.fix);
    assert.deepEqual(diagnostic.severities, code === "RJD3013" ? ["error", "warning"] : ["error"]);
    assert.equal(diagnostic.corpusExempt, undefined, "test policy is not part of the authoring response");
  }
  for (const code of ["RJD9999", "constructor"]) {
    const result = spawnSync(process.execPath, [cli, "explain", code], { encoding: "utf8", windowsHide: true });
    assert.equal(result.status, 1);
    assert.equal(JSON.parse(result.stdout).ok, false);
  }
});

test("CLI copies shared assets into each native engine's loading directory", () => {
  const prefix = join(tmpdir(), "rj-native-assets-");
  const root = mkdtempSync(prefix);
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  try {
    writeFileSync(join(root, "main.rj"), "game NativeAssets 2d\n");
    mkdirSync(join(root, "assets", "nested"), { recursive: true });
    const asset = Buffer.from([0, 1, 128, 255]);
    writeFileSync(join(root, "assets", "nested", "sample.bin"), asset);
    for (const [target, directory] of [["cocos", "assets/resources"], ["unreal", "Content/Imported"]]) {
      const result = spawnSync(process.execPath, [cli, "build", root, "--target", target!],
        { encoding: "utf8", windowsHide: true });
      assert.equal(result.status, 0, result.stdout + result.stderr);
      const out = join(root, "export", target!);
      assert.deepEqual(readFileSync(join(out, directory!, "nested", "sample.bin")), asset);
    }
  } finally {
    assert.ok(resolve(root).startsWith(resolve(prefix)), "cleanup stays in the allocated temporary directory");
    rmSync(root, { recursive: true, force: true });
  }
});
