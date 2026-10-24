import type { PlaytestEvidence, VisualIssue, VisualFrame, PixelComparison } from './types'

export function matchingPixelComparison(evidence: PlaytestEvidence, frame?: VisualFrame, previous?: PlaytestEvidence): PixelComparison | undefined {
  const before = previousVisualFrame(frame, previous)
  if (!frame?.sha256 || !before?.sha256) return undefined
  return evidence.visual_review?.pixel_comparisons?.find(item => item.available && item.heatmap
    && item.frame === frame.file && item.before_evidence_id === previous?.id && item.before_revision === previous?.revision
    && item.before_frame === before.file && item.current_sha256 === frame.sha256 && item.before_sha256 === before.sha256)
}

export function previousVisualFrame(current: VisualFrame | undefined, previous?: PlaytestEvidence): VisualFrame | undefined {
  if (!current) return undefined
  const candidates = previous?.screenshots.filter(item => item.label === current.label) ?? []
  if (current.step_index != null) return candidates.find(item => item.step_index === current.step_index)
  return candidates.length === 1 ? candidates[0] : undefined
}

export function visualIssues(evidence: PlaytestEvidence): VisualIssue[] {
  return (evidence.visual_review?.issues ?? []).map((issue, index) => typeof issue === 'string'
    ? { id: `legacy_${index}`, severity: 'major', owner: 'web_engineer', detail: issue, status: 'open' }
    : issue)
}

export function previousVisualEvidence(current: PlaytestEvidence, earlier: PlaytestEvidence[]): PlaytestEvidence | undefined {
  if (!current.scenario) return undefined
  const canonical = (value: unknown): unknown => Array.isArray(value) ? value.map(canonical)
    : value !== null && typeof value === 'object' ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, canonical(item)])) : value
  const key = (entry: PlaytestEvidence) => JSON.stringify(canonical({
    device: entry.device, name: entry.scenario?.name, steps: entry.scenario?.steps,
    seed: entry.scenario?.seed ?? null, width: entry.scenario?.width ?? null, height: entry.scenario?.height ?? null,
    visual_setup: entry.scenario?.visual_setup ?? null,
  }))
  return [...earlier].reverse().find(entry => entry.id !== current.id && entry.revision !== current.revision && key(entry) === key(current))
}
