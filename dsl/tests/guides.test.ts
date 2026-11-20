import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compileProject } from "../src/api.ts";
import { parseSource } from "../src/parse.ts";
import { parseTypeScript } from "../src/typescript.ts";

for (const [guide, extension, parse] of [
  ["dsl.md", "rj", parseSource],
  ["dsl-ts.md", "rj.ts", parseTypeScript],
] as const) {
  test(`the complete authoring example in ${guide} compiles`, () => {
    const text = readFileSync(new URL(`../../core/ruojing/engines/guides/${guide}`, import.meta.url), "utf8");
    const source = text.match(/```[^\n]*\n([\s\S]*?)```/)?.[1];
    assert.ok(source, "the guide must include a complete example");
    const result = compileProject([{ path: `example.${extension}`, source }], "web", new Set(), parse);
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
  });
}

// 指南在系统提示里，模型只按它写：编译器认的内置函数都要写进去，指南里提到的诊断码都要已登记。
test("the .rj guide names every builtin function and only registered diagnostic codes", async () => {
  const { STDLIB, NAMESPACES } = await import("../src/stdlib.ts");
  const { DIAGNOSTICS } = await import("../src/diagnostics.ts");
  const text = readFileSync(new URL("../../core/ruojing/engines/guides/dsl.md", import.meta.url), "utf8");
  const mentioned = (name: string) => new RegExp(`(^|[^A-Za-z0-9_])${name}([^A-Za-z0-9_]|$)`).test(text);
  const undocumented = [...Object.keys(STDLIB), ...Object.keys(NAMESPACES.input)].filter(name => !mentioned(name));
  assert.deepEqual(undocumented, [], "builtins missing from dsl.md");
  const unknown = [...text.matchAll(/RJD\d{4}/g)].map(m => m[0]).filter(code => !Object.hasOwn(DIAGNOSTICS, code));
  assert.deepEqual(unknown, [], "dsl.md cites unregistered codes");
});
