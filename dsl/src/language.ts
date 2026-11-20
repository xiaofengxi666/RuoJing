// 编辑器语言数据：纯数据面（无 parse/check），前端 dslLanguage 与 editor.ts 共用，
// 避免把整套编译器拉进入口 chunk。
import { ENTITY_MEMBERS, NAMESPACES, STDLIB } from "./stdlib.ts";
import { ANCHORS, BUILTINS, ENTITY_ITEMS, FLAGS, KEYWORDS, TYPE_NAMES } from "./keywords.ts";

export { KEYWORDS, ANCHORS, ENTITY_ITEMS, FLAGS, TYPE_NAMES, BUILTINS };

export type CompletionItem = { name: string; detail: string; doc?: string };

function sig(name: string, s: { args: { t: string; opt?: boolean }[]; ret: string; doc?: string }): string {
  const args = s.args.map(a => `${a.opt ? "?" : ""}${a.t}`).join(", ");
  return `${name}(${args})${s.ret === "void" ? "" : ` -> ${s.ret}`}`;
}

/** 补全列表：标准库函数（带签名/doc）、实体成员、input.* 方法。 */
export const STDLIB_COMPLETIONS: CompletionItem[] = [
  ...Object.entries(STDLIB).flatMap(([name, sigs]) =>
    sigs.map((s, i) => ({ name, detail: sig(name, s), ...(s.doc || (i === 0 && s.doc) ? { doc: s.doc } : {}) }))),
  ...Object.entries(NAMESPACES.input).flatMap(([name, sigs]) =>
    sigs.map(s => ({ name: `input.${name}`, detail: sig(`input.${name}`, s), ...(s.doc ? { doc: s.doc } : {}) }))),
  ...Object.entries(ENTITY_MEMBERS).map(([name, t]) => ({ name, detail: `${name}: ${t}` })),
];
