/** Compare emitted behavior independently of the original source file and line numbers. */
export function withoutSourceComments(text: string): string {
  return text.replace(/^[\t ]*(?:\/\/|#) Source: .*\n/gm, "");
}

export function behaviorFiles(files: { path: string; content: string }[]): { path: string; content: string }[] {
  return files.filter(f => !f.path.endsWith(".map")).map(f => ({ ...f, content: withoutSourceComments(f.content) }));
}
