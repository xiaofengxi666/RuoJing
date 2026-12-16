import type { PlayerObserver, PlayerObservation, PlaytestEvidence } from './types.ts'

const resultText: Record<PlayerObservation['status'], string> = {
  match: '这项数值一致',
  different: '操作后的数值不同',
  baseline_mismatch: '起始读数不同，暂不判断后果',
  ambiguous: '两个预测落在同一个按钮内，无法区分',
  unverified: '证据不足，未核对',
  qualitative: '仅记录文字预期，含义待人工核对',
  unplayed: '实测操作与预测没有对应上',
}

export function observationText(row: PlayerObservation) {
  if (row.status === 'unverified') {
    if (row.reason === 'unsettled') return '控件或动作可能还未稳定'
    if (row.reason === 'frame_baseline') return '截图与操作前的读数无法对应'
    if (row.reason === 'state_error') return '读取游戏状态时出错'
    if (row.reason === 'missing_value') return '缺少可核对的同名数值'
  }
  return resultText[row.status]
}

const reasons: Record<string, string> = {
  no_cue: '模型没有从画面中找到足够线索，选择弃答。',
  no_frame: '本次验收没有可用的操作前画面和对应输入。',
  scope: '当前任务没有自动看图的权限。',
  time: '剩余时间不足，已保留交付时间。',
  budget: '剩余模型预算不足。',
  vision: '没有可用的视觉模型。',
  superseded: '工程或任务要求已变化，这份预测不用于新版本。',
  interrupted: '观察请求中断，未重复请求。',
  invalid_prediction: '模型回复格式无效，已放弃本次预测。',
  not_compared: '已记录预测，尚未核对试玩记录。',
  request_skipped: '请求因预算或运行限制跳过。',
  timeout: '等待视觉模型超时。',
  model: '本次视觉请求未完成。',
  evidence: '无法核实原始试玩证据。',
  observer_error: '观察记录遇到意外错误，未用于验收。',
}

export function observerSummary(audit: PlayerObserver) {
  if (audit.status !== 'compared') return { skipped: '已跳过', abstained: '模型弃答', unverified: '未核对' }[audit.status]
  const rows = audit.observations ?? []
  if (rows.some(r => r.status === 'different')) return '预测与实测有差异'
  if (rows.some(r => r.status === 'baseline_mismatch')) return '起始读数有差异'
  const matches = rows.filter(r => r.status === 'match').length
  if (!matches) return '没有可判定的数值'
  return `${matches} 项数值一致` + ((audit.predictions?.length ?? 0) > matches ? '，另 1 项待核对' : '')
}

export function observerNote(audit: PlayerObserver) {
  if (audit.status !== 'compared') return reasons[audit.reason ?? ''] ?? '本次未取得可核对的结果。'
  const rows = audit.observations ?? []
  if (rows.some(o => o.status === 'baseline_mismatch')) return '先检查起始数值是否看得清，以及界面与游戏记录是否使用相同单位。'
  if (rows.some(o => o.status === 'different')) return '先核对计数单位和结算时机，再看差异是否来自刻意保留的风险。'
  if (rows.some(o => o.reason === 'unsettled' || o.reason === 'frame_baseline')) return '请先核对操作前后的采样时刻，等动作完成后再检查读数。'
  if (rows.some(o => o.status === 'unplayed' || o.status === 'ambiguous')) return '请对照画面确认按钮或按键。没有对应的实测操作时，无法判断预测是否正确。'
  return '仅核对操作前后记录的数值。画面依据与文字解释仍需人工判断。'
}

// Only an archived frame of this precise task, route, build and step can be displayed.
export function observerFrame(projectId: string, audit: PlayerObserver, evidence: PlaytestEvidence[]) {
  const s = audit.source
  if (!s || !/^prj_[A-Za-z0-9_]+$/.test(projectId) || !/^pt_[0-9a-f]{32}$/.test(s.evidence_id)
      || !/^[0-9a-f]{64}$/.test(s.sha256) || !/^[0-9a-f]{64}$/.test(s.report_sha)
      || !/^(before-burst|frame-\d{2})\.png$/.test(s.frame) || !Number.isInteger(s.step) || s.step < 0) return
  const test = evidence.find(t => t.ok && t.id === s.evidence_id && t.device === s.device
    && t.revision === audit.revision && t.report_sha === s.report_sha)
  const path = `/files/${projectId}/runtime/playtests/${s.evidence_id}/${s.frame}`
  for (const shot of test?.screenshots ?? []) {
    const frame = s.frame === 'before-burst.png'
      ? (shot.step_index === s.step ? shot.before : undefined)
      : (shot.step_index === s.step - 1 ? shot : undefined)
    if (frame?.url === path && frame.file === s.frame && frame.sha256 === s.sha256) return path
  }
}

export async function verifiedPixels(data: Blob, expected: string) {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', await data.arrayBuffer()))
  return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('') === expected
}

// Never put free-form model text, DOM labels or route instructions into the next conversation.
export function observerQuestion(audit: PlayerObserver) {
  const source = audit.source
  if (audit.status !== 'compared' || !source || !audit.revision || !/^[a-f0-9]{10,64}$/.test(audit.revision)
      || !Number.isSafeInteger(source.step) || source.step < 0 || source.step >= 40) return
  const facts: string[] = []
  for (const row of audit.observations ?? []) {
    if (row.prediction == null || !['match', 'different', 'baseline_mismatch'].includes(row.status)) continue
    const prediction = audit.predictions?.[row.prediction]?.number
    if (!prediction || !row.field || prediction.field !== row.field
        || !/^(score|total|fuel|position|moves|coins|energy|health|lives|progress|remaining)$/.test(row.field)
        || ![prediction.before, prediction.after, row.before, row.after].every(Number.isFinite)) continue
    let control = ''
    if (row.action === 'key' && row.key && /^(Arrow(Left|Right|Up|Down)|Space|Enter|Escape|ShiftLeft|Key[A-Z]|Digit[0-9])$/.test(row.key)) {
      control = row.key
    } else if (['touch', 'click'].includes(row.action) && row.point?.length === 2 && row.point.every(Number.isFinite)) {
      control = (row.action === 'touch' ? '触摸' : '点击') + '（' + row.point.map(Math.round).join(', ') + ' 像素）'
    }
    if (control) facts.push(`${control}，${row.field} 预测 ${prediction.before} → ${prediction.after}，实测 ${row.before} → ${row.after}。`)
  }
  if (!facts.length) return
  return [
    `请只读复核版本 ${audit.revision.slice(0, 10)} 的${source.device === 'mobile' ? '手机' : '桌面'}试玩第 ${source.step + 1} 步。先核对当前版本和操作前画面，版本变化时重新取证。`,
    ...facts,
    '以上预测来自单帧观察模型。请区分看不清代价、结算延迟和刻意保留的未知。换一个要求不同判断的局面检查，保留挑战与风险，证据不足时说明缺什么。请勿修改游戏。',
  ].join('\n')
}
