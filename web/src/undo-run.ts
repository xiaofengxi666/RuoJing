export type UndoPreview = {
  version_id: string
  label: string
  revision: string
  files: { path: string; conflict: boolean }[]
}
export type UndoDecisions = Record<string, 'keep' | 'restore'>

/** A conflicting file always requires an explicit choice. */
export function canUndo(files: UndoPreview['files'], decisions: UndoDecisions): boolean {
  return files.every(file => !file.conflict || Object.hasOwn(decisions, file.path))
    && files.some(file => !file.conflict || decisions[file.path] === 'restore')
}
