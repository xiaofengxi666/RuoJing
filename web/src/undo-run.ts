import type { ProjectVersion } from './types.ts'

/** Only undo the latest completed source change, never discard later external edits. */
export function undoRunCandidate(versions: ProjectVersion[], currentRevision: string): ProjectVersion | null {
  if (!versions.length) return null
  const newest = versions.reduce((time, version) => version.created_at > time ? version.created_at : time, '')
  const parents = new Set(versions.map(version => version.parent_id))
  const head = versions.find(version => version.created_at === newest && !parents.has(version.id))
  if (!head || head.kind !== 'run_end' || !head.run_id || head.revision !== currentRevision) return null
  const byId = new Map(versions.map(version => [version.id, version]))
  const seen = new Set<string>()
  let cursor = head.parent_id
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor)
    const version = byId.get(cursor)
    if (!version) return null
    if (version.kind === 'run_start' && (version.run_id === null || version.run_id === head.run_id)) {
      return version.revision !== currentRevision ? version : null
    }
    if (version.kind === 'restore' || version.kind === 'run_end') return null
    cursor = version.parent_id
  }
  return null
}
