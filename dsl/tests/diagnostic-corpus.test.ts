import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { compileProject } from "../src/api.ts";
import { DiagnosticError } from "../src/diag.ts";
import type { Diagnostic } from "../src/diag.ts";
import { DIAGNOSTICS, diagnosticHelp } from "../src/diagnostics.ts";
import type { Severity } from "../src/diagnostics.ts";
import { formatSource } from "../src/format.ts";
import { writeOutputs } from "../src/output.ts";
import { writeFormattedSource } from "../src/source-output.ts";
import { parseSource } from "../src/parse.ts";
import { parseTypeScript } from "../src/typescript.ts";
import { unrealAssets } from "../src/unreal-assets.ts";
import { runBots } from "../src/bots.ts";

type Expected = {
  entryPoint?: "compile" | "format" | "output" | "source-write" | "assets" | "bots";
  target?: string;
  ok: boolean;
  diagnostics: { code: string; severity: Severity; file?: string; line?: number; col?: number }[];
};
const directory = fileURLToPath(new URL("../test-data/diagnostics/", import.meta.url));
const covered = new Set<string>();

// 一份源码和同名 JSON 就是一条测试。只匹配列出的结构字段，允许错误恢复产生其他诊断。
for (const name of readdirSync(directory).filter(n => n.endsWith(".rj") || n.endsWith(".rj.ts")).sort()) {
  test(`diagnostic corpus: ${name}`, async () => {
    const source = readFileSync(join(directory, name), "utf8");
    const expected = JSON.parse(readFileSync(join(directory, name.replace(/\.rj(?:\.ts)?$/, ".expected.json")), "utf8")) as Expected;
    assert.equal(typeof expected.ok, "boolean");
    assert.ok(Array.isArray(expected.diagnostics));
    for (const key of Object.keys(expected)) assert.ok(["entryPoint", "target", "ok", "diagnostics"].includes(key), `unknown field ${key}`);
    for (const d of expected.diagnostics) {
      assert.ok(diagnosticHelp(d.code)?.severities.includes(d.severity), `unknown code/severity ${d.code}/${d.severity}`);
      for (const key of Object.keys(d)) assert.ok(["code", "severity", "file", "line", "col"].includes(key), `unknown diagnostic field ${key}`);
    }
    let result: { ok: boolean; diagnostics: Diagnostic[] };
    if (expected.entryPoint === "format") {
      result = formatSource(source, name);
    } else if (expected.entryPoint === "output" || expected.entryPoint === "source-write") {
      const prefix = join(tmpdir(), "rj-corpus-");
      const root = mkdtempSync(prefix);
      try {
        try {
          if (expected.entryPoint === "output") {
            writeOutputs(root, new Map([["main.js", source]]));
            writeFileSync(join(root, "main.js"), "hand edited");
            writeOutputs(root, new Map([["main.js", "next generation"]]));
          } else {
            const file = join(root, name);
            writeFileSync(file, source + "\n// concurrent edit\n");
            writeFormattedSource(file, source, formatSource(source, name).text);
          }
          result = { ok: true, diagnostics: [] };
        } catch (error) {
          if (!(error instanceof DiagnosticError)) throw error;
          result = { ok: false, diagnostics: error.diagnostics.map(d => ({ ...d, ...(d.file ? { file: basename(d.file) } : {}) })) };
        }
      } finally {
        assert.ok(resolve(root).startsWith(resolve(prefix)), "cleanup stays in the allocated temporary directory");
        rmSync(root, { recursive: true, force: true });
      }
    } else {
      assert.ok(!expected.entryPoint || ["compile", "assets", "bots"].includes(expected.entryPoint), "unknown entryPoint");
      const compiled = compileProject([{ path: name, source }], expected.target ?? "web", new Set(),
        name.endsWith(".rj.ts") ? parseTypeScript : parseSource);
      if (expected.entryPoint === "assets") {
        assert.ok(compiled.ok && compiled.ir, "asset fixture must pass the front end");
        const diagnostics = [...compiled.diagnostics, ...unrealAssets(compiled.ir, new Map()).diagnostics];
        result = { ok: !diagnostics.some(d => d.severity === "error"), diagnostics };
      } else if (expected.entryPoint === "bots") {
        assert.ok(compiled.ok && compiled.ir, "bots fixture must compile");
        const report = await runBots(compiled.ir, compiled.files.map(f => [f.path, f.content] as [string, string]), { runs: 1, seconds: 12 });
        result = { ok: report.ok, diagnostics: [...compiled.diagnostics, ...report.diagnostics] };
      } else {
        result = compiled;
      }
    }
    assert.equal(result.ok, expected.ok, JSON.stringify(result.diagnostics));
    for (const actual of result.diagnostics) {
      assert.ok(diagnosticHelp(actual.code)?.severities.includes(actual.severity), `unregistered output ${actual.code}`);
      assert.ok(actual.hint, `missing repair hint for ${actual.code}`);
    }
    for (const wanted of expected.diagnostics) {
      assert.ok(result.diagnostics.some(actual => Object.entries(wanted).every(([key, value]) => actual[key as keyof Diagnostic] === value)),
        `missing ${JSON.stringify(wanted)} in ${JSON.stringify(result.diagnostics)}`);
      covered.add(`${wanted.code}/${wanted.severity}`);
    }
  });
}

test("every public diagnostic and allowed severity has an executed corpus case", () => {
  for (const [code, definition] of Object.entries(DIAGNOSTICS)) {
    if (definition.corpusExempt) continue;
    for (const severity of definition.severities) assert.ok(covered.has(`${code}/${severity}`), `missing corpus case: ${code}/${severity}`);
  }
});
