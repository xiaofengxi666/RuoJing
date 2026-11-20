// 仅 CLI 使用；临时文件和源码同目录，写完并检查并发修改后再替换。
import { randomUUID } from "node:crypto";
import { closeSync, fsyncSync, lstatSync, openSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { diag, DiagnosticError } from "./diag.ts";

export function writeFormattedSource(file: string, expected: string, text: string): void {
  const info = lstatSync(file);
  if (!info.isFile()) throw Error(`Refusing to format a non-regular source file: ${file}`);
  const pending = join(dirname(file), `.${basename(file)}.${randomUUID()}.rjc-tmp`);
  let descriptor: number | undefined;
  try {
    descriptor = openSync(pending, "wx", info.mode);
    writeFileSync(descriptor, text, "utf8");
    fsyncSync(descriptor);
    closeSync(descriptor);
    descriptor = undefined;
    if (!lstatSync(file).isFile() || readFileSync(file, "utf8") !== expected) {
      throw new DiagnosticError(diag("RJD1502", "source changed while formatting", { file }));
    }
    renameSync(pending, file);
  } finally {
    if (descriptor !== undefined) closeSync(descriptor);
    rmSync(pending, { force: true });
  }
}
