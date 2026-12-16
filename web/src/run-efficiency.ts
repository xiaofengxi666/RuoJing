import type { Run, RunContext } from './types.ts'

export function canvasDeliveries(graph: RunContext['canvas_graph'], calls: Run['session_model_calls']) {
  if (!graph) return []
  const nodes = new Map(graph.nodes.map(node => [node.id, node]))
  const label = (ref: string) => {
    const [id, field] = ref.split('/')
    const node = nodes.get(id)
    if (!node) return ref
    if (!field) return node.name
    const items = node.data?.items ?? node.data?.actions ?? []
    return `${node.name} / ${items.find(item => item.id === field)?.label ?? field}`
  }
  return Object.entries(calls ?? {}).flatMap(([session, records]) => {
    const delivered = records.find(call => call.status === 'completed' && call.canvas_input?.revision === graph.revision)
    const input = delivered?.canvas_input
    if (!delivered || !input) return []
    const impact = input.impact
    return [{ session, role: delivered.role, taskId: input.task_id, mode: input.mode, chars: input.chars,
      primary: input.node_ids.map(label), related: input.related_ids.map(label),
      ...(impact && { impact: {
        links: impact.links.map(link => ({ source: label(link.source), target: label(link.target), reason: link.reason })),
        checks: impact.checks.map(row => ({ ...row, target: label(row.target) })),
        truncated: impact.truncated,
      } }) }]
  })
}

export type PhaseUsage = { phase: string; requests: number; tokens: number; unknown: number; elapsedMs: number }

type Ledger = Pick<Run, 'session_model_calls'>
type Entry = NonNullable<Run['session_model_calls']>[string][number]
const metered = (c: Entry) => c.prompt_tokens != null && c.completion_tokens != null
const denied = (c: Entry) => c.status === 'failed' && c.error_code === 'build_budget'
const receiptRank = (c: Entry) => (metered(c) ? 2 : 0) + (c.budget_replay ? 0 : 1)

/** A resumed session can repeat a request. Keep the most complete receipt, never merge anonymous rows. */
function ledger(run: Ledger) {
  const rows: { session: string; call: Entry }[] = []
  const ids = new Map<string, number>()
  let replayed = 0
  for (const [session, calls] of Object.entries(run.session_model_calls ?? {})) {
    for (const call of calls) {
      const id = call.request_id
      const index = id ? ids.get(id) : undefined
      if (index !== undefined) {
        replayed++
        if (receiptRank(call) > receiptRank(rows[index]!.call)) rows[index] = { session, call }
        continue
      }
      if (id) ids.set(id, rows.length)
      rows.push({ session, call })
    }
  }
  return { rows, replayed }
}

/** Only explicitly marked maker requests. Review and tool calls stay in the full ledger. */
export function mindUsage(run: Pick<Run, 'session_model_calls'>) {
  const calls = ledger(run).rows.map(row => row.call).filter(c => c.mind_turn)
  if (!calls.length) return null
  const rows: PhaseUsage[] = ['自主起稿', '交稿后 · 首次写入前只读', '交稿后 · 后续只读', '交稿后 · 其他'].map(phase =>
    ({ phase, requests: 0, tokens: 0, unknown: 0, elapsedMs: 0 }))
  let indexed = 0, maxFiles = 0, reads = 0, projects = 0, failed = 0
  for (const c of calls) {
    const turn = c.mind_turn!
    const row = rows[turn.phase === 'draft' ? 0 : !turn.read_only ? 3 : turn.before_first_edit ? 1 : 2]!
    row.requests++
    row.tokens += (c.prompt_tokens ?? 0) + (c.completion_tokens ?? 0)
    row.elapsedMs += Math.max(0, c.elapsed_ms || 0)
    if (!metered(c)) row.unknown++
    if (c.status !== 'completed') failed++
    if (turn.index) {
      indexed++
      maxFiles = Math.max(maxFiles, turn.index.files)
    }
    if (turn.phase === 'delivery' && turn.before_first_edit) {
      reads += turn.file_reads ?? 0
      projects += turn.project_reads ?? 0
    }
  }
  const total = rows.slice(1).reduce((n, row) => n + row.tokens, 0)
  const percent = total > 0 && rows.slice(1).every(row => !row.unknown)
    ? ((rows[1]!.tokens + rows[2]!.tokens) * 100 / total).toFixed(1) + '%' : null
  return { rows: rows.filter(row => row.requests > 0), indexed, maxFiles, reads, projects, failed, percent }
}

export function phaseUsage(run: Ledger, role?: string): PhaseUsage[] {
  const phases = new Map(['规划', '制作', '修复', '试玩与验收', '视觉评审', '目标验收', '交付总结'].map(phase => [phase, { phase, requests: 0, tokens: 0, unknown: 0, elapsedMs: 0 }]))
  for (const { session, call } of ledger(run).rows) {
    if (role && call.role !== role) continue
    const name = call.purpose === 'review_playtest' ? '视觉评审'
      : call.purpose === 'goal_review' ? '目标验收'
      : session.startsWith('summary') || call.purpose === 'summary' ? '交付总结'
      : call.budget_phase === 'repair' ? '修复'
      : call.purpose === 'player_observer' || ['qa', 'playtester'].includes(call.role) || call.budget_phase === 'verify' ? '试玩与验收'
      : call.role === 'producer' ? '规划' : '制作'
    const row = phases.get(name)!
    row.requests++
    row.elapsedMs += Math.max(0, call.elapsed_ms || 0)
    row.tokens += (call.prompt_tokens ?? 0) + (call.completion_tokens ?? 0)
    if (!metered(call)) row.unknown++
  }
  return [...phases.values()].filter(phase => phase.requests > 0)
}

export function usageRecords(run: Ledger) {
  const { rows: records, replayed } = ledger(run)
  const rows = records.map(r => r.call)
  return {
    replayed, denied: rows.filter(denied).length,
    incomplete: rows.filter(c => !denied(c) && !metered(c)).length,
    failed: rows.filter(c => c.status === 'failed' && !denied(c)).length,
    roles: [...new Set(rows.map(c => c.role))].sort(),
    observer: rows.filter(c => c.purpose === 'player_observer').length,
  }
}

export function deliveryFindings(run: Run, entries = usageRecords(run)) {
  const issues = (run.quality_results ?? []).filter(row => row.required !== false && row.status !== 'passed'
    && (!run.delivery_revision || row.revision === run.delivery_revision))
  const tasks = run.tasks.filter(t => !t.superseded)
  const waiting = tasks.flatMap(t => t.diagnostics?.review_forecasts ?? []).filter(f => !f.actual)
  const notes: string[] = []
  if (run.pause_reason === 'run_token_budget') notes.push('运行因 Token 预算暂停。')
  if (entries.denied) notes.push(`${entries.denied} 条调用被阶段预算拒绝。请核对该阶段的预留额度。`)
  if (entries.failed) notes.push(`${entries.failed} 条模型调用失败，已知用量仍计入汇总。`)
  if (entries.incomplete) notes.push(`${entries.incomplete} 条调用用量不完整，费用无法据此推算。`)
  if (waiting.length) notes.push(`${waiting.length} 组双端评审尚无可比较的实测用量。`)
  const failed = issues.filter(i => i.status === 'failed')
  const missing = issues.filter(i => i.status === 'unverified')
  const label = (row: typeof issues[number]) => (row.description || row.id)
    + (!run.delivery_revision && row.revision ? '（版本 ' + row.revision.slice(0, 10) + '）' : '')
  if (failed.length) notes.push(`实测未通过 · ${failed.map(label).join('、')}`)
  if (missing.length) notes.push(`缺少验证 · ${missing.map(label).join('、')}`)
  if (['incomplete', 'failed', 'interrupted'].includes(run.status)) {
    if (run.error) notes.push(run.error.slice(0, 350))
    else if (!issues.length) notes.push('缺少可核对的失败原因，请查看运行记录。')
  }
  return { notes, issues }
}

/** Only compare captured fields. Missing metadata is not evidence of equality. */
export function experimentFields(run: Run) {
  const cfg = run.experiment_config
  const fields: Record<string, string> = {}
  for (const [name, value] of Object.entries({ '运行时': run.runtime_sha, '工具定义': run.tool_schema_sha,
    '提示配置': run.harness_sha, 'Web 脚本与资源': run.web_runtime_sha, '启动配置': run.experiment_config_sha })) {
    if (value) fields[name] = value
  }
  if (cfg) {
    for (const [name, values] of Object.entries({ '模型': cfg.model, '执行': cfg.execution, '额度': cfg.limits,
      '功能开关': cfg.switches, '生成策略': cfg.active, '文件': run.web_runtime_files ?? {} })) {
      for (const [key, value] of Object.entries(values ?? {})) {
        if (value != null) fields[name + ' · ' + key] = typeof value === 'boolean' ? (value ? '开' : '关') : String(value)
      }
    }
  }
  const calls = ledger(run).rows.map(r => r.call)
  const actual = [...new Set(calls.filter(c => c.status === 'completed').map(c =>
    [c.model, c.reasoning_effort].filter(Boolean).join(' / ')))].sort()
  if (actual.length) fields['实际模型与推理档位'] = actual.join('、')
  const skills = [...new Set(calls.flatMap(c => (c.skill_inputs ?? []).map(s => s.skill_id + '@' + s.version)))].sort()
  if (skills.length) fields['实际引用技能'] = skills.join('、')
  const tests = run.tasks.flatMap(t => t.playtests ?? [])
  const browsers = [...new Set(tests.map(t => t.performance?.environment?.browser).filter(Boolean))].sort()
  const seeds = [...new Set(tests.map(t => t.capture_environment?.seed).filter(s => s != null))].sort()
  if (browsers.length) fields['实测浏览器'] = browsers.join('、')
  if (seeds.length) fields['试玩种子'] = seeds.join('、')
  return fields
}

export function experimentDiff(current: Run, earlier: Run) {
  const now = experimentFields(current), before = experimentFields(earlier)
  return [...new Set([...Object.keys(now), ...Object.keys(before)])].filter(key => now[key] !== before[key])
    .map(key => ({ key, current: now[key] ?? '未记录', earlier: before[key] ?? '未记录' }))
}
