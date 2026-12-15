import type { ArtAspect, ExperienceReport, PlaytestEvidence, VisualIssue, VisualFrame, VisualReview, PixelComparison, RecheckVerdict, StaticFacts, LpipsResult, RecordingFrame } from './types'

const artLabels: Record<ArtAspect, string> = {
  composition: '构图', materials: '材质', lighting: '光影', depth: '空间层次', finish: '视觉完成度',
}

export function artScores(review?: VisualReview) {
  const scores = review?.art_rubric
  if (!scores) return []
  const gap = review.art_gap
  const aspects = Object.keys(artLabels) as ArtAspect[]
  if (aspects.some(key => !review.frames?.some(frame => frame.file === scores[key]?.frame))) return []
  return aspects.map(key => ({
    key, label: artLabels[key], ...scores[key],
    gap: review.art_reference && gap?.aspect === key && gap.frame === scores[key].frame ? gap : undefined,
  }))
}

export function regressionLabel(receipts: ExperienceReport['regression_receipts'], evidenceId: string): string {
  const receipt = receipts?.[evidenceId]
  switch (receipt?.source) {
    case 'previous_task': return ' · 复用先前任务的记录'
    case 'current_task': return ' · 复用本任务的记录'
    case 'fresh': return ' · 自动重跑' + (receipt.reason ? `（${receipt.reason}）` : '')
    default: return ''
  }
}

export const RECHECK_VERDICT_LABEL: Record<RecheckVerdict['verdict'], string> = {
  fixed: '已确认修复',
  fixed_incidentally: '顺带修复',
  failed: '修复后仍存在',
  not_attempted: '本轮未处理',
  unobserved: '未触达/待复验',
}

export function unreferencedAssets(facts?: StaticFacts): { kind: string; count: number; total: number; samples: string[] }[] {
  if (!facts) return []
  const entries: { kind: string; audit: StaticFacts['images'] }[] = [
    { kind: '图片', audit: facts.images },
    { kind: '音频', audit: facts.audio },
    { kind: '3D 模型', audit: facts.models },
  ]
  return entries
    .filter(item => item.audit && item.audit.unreferenced_count > 0)
    .map(item => ({ kind: item.kind, count: item.audit.unreferenced_count, total: item.audit.total, samples: item.audit.unreferenced }))
}

export function drawingFactsSummary(facts?: StaticFacts): string {
  if (!facts?.drawing) return ''
  const { primitive_calls: prim, authored_calls: auth, authored_ratio: ratio } = facts.drawing
  if (prim + auth === 0) return ''
  const pct = ratio == null ? '' : `（自制素材占比 ${(ratio * 100).toFixed(0)}%）`
  return `绘制调用：自制素材 ${auth} 次 / 几何图元 ${prim} 次${pct}`
}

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

export function lpipsSummary(result?: LpipsResult): string {
  if (!result) return ''
  if (!result.available) return `LPIPS 不可用：${result.reason ?? '未说明原因'}`
  const size = result.input_size?.length === 2 ? ` · 输入 ${result.input_size[0]}×${result.input_size[1]}` : ''
  return `LPIPS 感知距离 ${(result.distance ?? 0).toFixed(4)}（${result.net ?? 'alex'} · ${result.device ?? 'cpu'}${size}；越小越接近，不代表好坏）`
}

export function formatRange(start?: number | null, end?: number | null): string {
  if (start == null) return ''
  const s = (value: number) => (value / 1000).toFixed(2) + ' s'
  return end == null || end === start ? s(start) : `${s(start)}–${s(end)}`
}

export type TemporalFlag = { kind: 'flicker' | 'jump' | 'unchanged_input'; label: string; start_ms: number; end_ms: number; frames: string[] }

/** Objective anomaly candidates from the recording, in time order. */
export function temporalFlags(evidence: PlaytestEvidence): TemporalFlag[] {
  const facts = evidence.recording?.facts
  if (!facts) return []
  return [
    ...facts.flicker.map(item => ({ kind: 'flicker' as const, label: '闪烁（A→B→A）', start_ms: item.start_ms, end_ms: item.end_ms, frames: item.frames })),
    ...facts.jumps.map(item => ({ kind: 'jump' as const, label: `突变（亮度差 ${item.mad?.toFixed(1) ?? '?'}）`, start_ms: item.start_ms, end_ms: item.end_ms, frames: item.frames })),
    ...facts.unchanged_inputs.map(item => ({ kind: 'unchanged_input' as const, label: `操作后画面无变化：${item.label}`, start_ms: item.start_ms, end_ms: item.end_ms, frames: item.frames })),
  ].sort((a, b) => a.start_ms - b.start_ms)
}

/** Frames shown to the temporal reviewer, or a bounded uniform sample before any temporal review. */
export function temporalStrip(evidence: PlaytestEvidence, limit = 12): RecordingFrame[] {
  const frames = evidence.recording?.frames ?? []
  const reviewed = evidence.visual_review?.temporal?.frames
  if (reviewed?.length) return frames.filter(frame => reviewed.includes(frame.file))
  if (frames.length <= limit) return frames
  const step = (frames.length - 1) / (limit - 1)
  return Array.from({ length: limit }, (_, index) => frames[Math.round(index * step)])
}

export function isTemporalIssue(issue: VisualIssue): boolean {
  return issue.start_ms != null
}
