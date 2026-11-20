// 注册表保存人工解释；源码提供严重级别、消息表达式和触发位置。
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { DIAGNOSTICS, diagnosticHelp } from "../src/diagnostics.ts";
import type { Severity } from "../src/diagnostics.ts";

const root = fileURLToPath(new URL("../../", import.meta.url));
const source = join(root, "dsl", "src");
const sites = new Map<string, { severity: Severity; location: string; message: string }[]>();
for (const name of readdirSync(source, { recursive: true }).map(String).sort()) {
  if (!name.endsWith(".ts") || name === "diag.ts" || name === "diagnostics.ts") continue;
  const file = join(source, name);
  const parsed = ts.createSourceFile(name, readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
  function visit(node: ts.Node): void {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && ["diag", "warn"].includes(node.expression.text)) {
      const first = node.arguments[0];
      if (!first || !ts.isStringLiteral(first)) throw Error(`${name}: diagnostic codes must be literal registered codes`);
      const help = diagnosticHelp(first.text);
      const severity: Severity = node.expression.text === "warn" ? "warning" : "error";
      if (!help || !help.severities.includes(severity)) throw Error(`${name}: unregistered code/severity ${first.text}/${severity}`);
      const line = parsed.getLineAndCharacterOfPosition(node.getStart(parsed)).line + 1;
      const location = `${relative(root, file).replaceAll("\\", "/")}:${line}`;
      const entry = { severity, location, message: node.arguments[1]?.getText(parsed).replace(/\s+/g, " ") ?? "" };
      sites.set(first.text, [...(sites.get(first.text) ?? []), entry]);
    }
    if (ts.isPropertyAssignment(node) && node.name.getText(parsed) === "code" && ts.isStringLiteral(node.initializer)
      && /^RJD\d{4}$/.test(node.initializer.text)) {
      throw Error(`${name}: construct ${node.initializer.text} through diag()/warn() so its contract is checked`);
    }
    ts.forEachChild(node, visit);
  }
  visit(parsed);
}

const lines = [
  "# RJD 诊断参考", "",
  "此文件由 `dsl/scripts/generate-diagnostics.ts` 生成。人工维护的标题、成因和修法位于 `dsl/src/diagnostics.ts`；消息表达式与位置取自源码。", "",
  "编码及其含义是契约，消息措辞可以调整。已发布编码不回收、不挪作他用；新增诊断使用新编码。RJD3001、RJD3013 是保留兼容的历史聚合码，其严重级别由具体场景决定。", "",
  "CLI 使用 `rjc explain RJDnnnn`，Agent 使用 `dsl_explain(code=\"RJDnnnn\")` 按需查询；常见修法也作为诊断的默认 hint 返回。源码诊断附行列；工程级错误和生成物冲突可能没有源码行列。", "",
  "修改注册表或触发位置后运行 `npm --prefix dsl run diagnostics:generate`；`diagnostics:check` 检查文档漂移、未注册编码及严重级别。声明式语料测试验证实际输出，不断言消息措辞；内部不变量的覆盖例外必须在注册表说明。", "",
  "| 编码 | 严重级别 | 含义 |", "| --- | --- | --- |",
];
for (const [code, definition] of Object.entries(DIAGNOSTICS)) {
  if (!/^RJD\d{4}$/.test(code) || !definition.title || !definition.cause || !definition.fix) throw Error(`Incomplete diagnostic definition: ${code}`);
  const raised = sites.get(code) ?? [];
  for (const severity of definition.severities) {
    if (!raised.some(s => s.severity === severity)) throw Error(`No raise site for ${code}/${severity}`);
  }
  lines.push(`| [${code}](#${code.toLowerCase()}) | ${definition.severities.join(" / ")} | ${definition.title} |`);
}
for (const [code, definition] of Object.entries(DIAGNOSTICS)) {
  lines.push("", `## ${code}`, "", `**含义：** ${definition.title}`, "",
    `**严重级别：** ${definition.severities.join(" / ")}`, "",
    `**成因：** ${definition.cause}`, "", `**修法：** ${definition.fix}`, "");
  if (definition.corpusExempt) lines.push(`**语料例外：** ${definition.corpusExempt}`, "");
  lines.push("**源码触发位置与消息表达式：**", "");
  for (const site of sites.get(code) ?? []) {
    lines.push(`- ${site.severity} · \`${site.location}\``, "", "  ```typescript", `  ${site.message}`, "  ```", "");
  }
}
const output = join(root, "docs", "diagnostics.md");
const text = lines.join("\n").trimEnd() + "\n";
if (process.argv.includes("--check")) {
  let existing = "";
  try { existing = readFileSync(output, "utf8").replaceAll("\r\n", "\n"); } catch { /* first generation */ }
  if (existing !== text) {
    process.stderr.write("Diagnostic documentation is stale. Run npm --prefix dsl run diagnostics:generate.\n");
    process.exitCode = 1;
  }
} else {
  writeFileSync(output, text, "utf8");
  process.stdout.write(`Generated diagnostics.md (${Object.keys(DIAGNOSTICS).length} codes).\n`);
}
