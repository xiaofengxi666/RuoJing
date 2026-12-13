import { useCallback, useEffect, useRef, useState } from 'react'
import { GitFork, History, Moon, RefreshCw, RotateCcw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useEvents, type Subscribe } from '../../events'
import type { MemoryDream, MemoryRuleChange, MemoryRulePatch, Project, ProjectBaseline, ProjectMemory, ProjectVersion, VersionDetail } from '../../types'
import { PendingRules, RuleOrigin, TrackRule } from './MemoryRules'
import { BaselineEditor, BaselineResults } from './ProjectBaselines'
import ExperienceDetails from './ExperienceDetails'
import AcceptanceDetails from '../team/AcceptanceDetails'
import { DecisionDetails } from '../team/DecisionTrace'
import IterationPanel from './IterationPanel'
import { ValidationBriefSummary } from '../home/ValidationBriefEditor'
import './history.css'
import './workspace-settings.css'

const kinds: Record<string, string> = { run_start: '运行前', run_end: '本轮产出', before_restore: '恢复前备份', before_undo: '撤销前备份', restore: '恢复记录', example: '示例初始版本', template: '模板初始版本', fork: '试做初始版本', canvas: '画布同步', playtest: '真人试玩版本',
  example_tuning_before: '调参前', example_tuning: '调参版本', example_tuning_undo: '撤销调参',
  game_tuning_before: '调参前', game_tuning: '调参版本', game_tuning_undo: '撤销调参' }
const memoryKinds = { decision: '设计决定', rejected: '否定方案', failure: '历史问题', correction: '用户修正' }
const memoryStates: Record<string, string> = { resolved: ' · 已解决', superseded: ' · 已被取代', merged: ' · 已合并' }

export default function HistoryPanel({ project, subscribe, onRestored, onForked }: {
  project: Project; subscribe: Subscribe; onRestored: () => void; onForked: (project: Project) => void
}) {
  const [versions, setVersions] = useState<ProjectVersion[]>([])
  const [memories, setMemories] = useState<ProjectMemory[]>([])
  const [proposals, setProposals] = useState<MemoryRuleChange[]>([])
  const [shadow, setShadow] = useState<Awaited<ReturnType<typeof api.projectMemories>>['memory_shadow']>()
  const [memoryEnabled, setMemoryEnabled] = useState(true)
  const [baselines, setBaselines] = useState<{ items: ProjectBaseline[]; limit: number }>({ items: [], limit: 0 })
  const supportsBaselines = project.engine === 'web' || project.engine === 'dsl'
  const [revision, setRevision] = useState('')
  const [sourceRevision, setSourceRevision] = useState('')
  const [detail, setDetail] = useState<VersionDetail | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [editingMemory, setEditingMemory] = useState<{ item: ProjectMemory; text: string } | null>(null)
  const [newMemory, setNewMemory] = useState('')
  const [newKind, setNewKind] = useState<ProjectMemory['kind']>('decision')
  const [dreams, setDreams] = useState<{ auto_dream: boolean; last_scan_at: string | null; batches: MemoryDream[] }>({ auto_dream: true, last_scan_at: null, batches: [] })
  const selection = useRef(0)
  const refreshSequence = useRef(0)
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; selection.current++ } }, [])

  const refresh = useCallback(async () => {
    const sequence = ++refreshSequence.current
    try {
      const [result, memory, dream, baselineList] = await Promise.all([api.versions(project.id), api.projectMemories(project.id), api.memoryDreams(project.id),
        supportsBaselines ? api.playtestBaselines(project.id) : null])
      if (!mounted.current || sequence !== refreshSequence.current) return
      setVersions(result.versions); setRevision(result.current_revision); setError('')
      setSourceRevision(result.current_source_revision ?? result.current_revision)
      setMemories(memory.items); setMemoryEnabled(memory.enabled); setDreams(dream)
      setProposals(memory.pending_rule_changes ?? [])
      setShadow(memory.memory_shadow)
      if (baselineList) setBaselines(baselineList)
    } catch (e) { if (mounted.current && sequence === refreshSequence.current) setError(errMsg(e)) }
  }, [project.id, supportsBaselines])
  useEffect(() => { refresh() }, [refresh])
  useEvents(subscribe, ev => {
    if (ev.type === 'project.baselines') { void refresh(); return }
    if (['project.version', 'project.memory', 'project.restored', 'connection.restored', 'file.updated'].includes(ev.type)) {
      setConfirming(false); refresh()
    }
  })
  const view = async (id: string) => {
    const request = ++selection.current
    setLoading(true); setConfirming(false); setError(''); setDetail(null)
    try {
      const result = await api.version(project.id, id)
      if (request === selection.current) setDetail(result)
    } catch (e) { if (request === selection.current) setError(errMsg(e)) }
    finally { if (request === selection.current) setLoading(false) }
  }
  const fork = async () => {
    if (!detail || busy) return
    setBusy(true); setError('')
    try {
      const child = await api.forkVersion(project.id, detail.id)
      if (mounted.current) onForked(child)
    } catch (e) { if (mounted.current) setError(errMsg(e)) }
    finally { if (mounted.current) setBusy(false) }
  }
  const restore = async () => {
    if (!detail || busy) return
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.restoreVersion(project.id, detail.id, revision)
      setNotice('已恢复工程，原状态已自动备份。可在恢复记录中查看差异。')
      setConfirming(false); await refresh(); await view(result.version.id); onRestored()
    } catch (e) { setError(errMsg(e)); setConfirming(false) }
    finally { setBusy(false) }
  }
  const saveBaseline = async (evidenceId: string, target?: ProjectBaseline) => {
    if (!detail || busy) return
    setBusy(true); setError(''); setNotice('')
    try {
      const item = target ? await api.replaceBaseline(project.id, target, detail.id, evidenceId) : await api.pinBaseline(project.id, detail.id, evidenceId)
      setNotice(`已保留「${item.scenario.name}」修订 ${item.revision}；从下一次提交的运行生效。`)
      await refresh()
    } catch (e) { await refresh(); setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const toggleMemory = async (item: ProjectMemory) => {
    setBusy(true)
    try { await api.toggleProjectMemory(project.id, item.id, !item.enabled); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const confirmMemory = async (item: ProjectMemory) => {
    setBusy(true); setError(''); setNotice('')
    try { await api.confirmProjectMemory(project.id, item.id); setNotice('已确认这条记忆在当前工程版本上仍然有效。'); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const changeMemoryState = async (item: ProjectMemory, state: NonNullable<ProjectMemory['state']> =
    item.state && item.state !== 'active' ? 'active' : item.kind === 'failure' ? 'resolved' : 'superseded') => {
    setBusy(true); setError('')
    try { await api.setProjectMemoryState(project.id, item.id, state); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const dream = async (action: () => Promise<MemoryDream>, done: (batch: MemoryDream) => string) => {
    setBusy(true); setError(''); setNotice('')
    try { const batch = await action(); setNotice(done(batch)); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const saveMemory = async (item: ProjectMemory, change: { text?: string; restore_revision?: number }) => {
    setBusy(true); setError(''); setNotice('')
    try {
      await api.editProjectMemory(project.id, item.id, { ...change, expected_revision: item.revision ?? 1 })
      setEditingMemory(null); setNotice('记忆已保存为新修订，历史运行中的引用保持不变。'); await refresh()
    } catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const saveRule = async (item: ProjectMemory, change: MemoryRulePatch, message: string) => {
    if (busy) return
    setBusy(true); setError(''); setNotice('')
    try {
      await api.editProjectMemory(project.id, item.id, { ...change, expected_revision: item.revision ?? 1 })
      setNotice(message); await refresh()
    } catch (error) { await refresh(); setError(errMsg(error)) }
    finally { setBusy(false) }
  }

  const active = (item: ProjectMemory) => item.enabled && (!item.state || item.state === 'active')
  // 可能复发的历史问题照常参考；已解决的若修复版本被撤回，也重新用于新任务。
  const recurring = (item: ProjectMemory) => item.enabled && !!item.may_recur
  const staleCount = memories.filter(m => active(m) && m.stale).length
  const recurCount = memories.filter(recurring).length

  return <section className="history-panel" aria-label="工程版本历史">
    <div className="panel-toolbar"><History size={18}/><strong>工程版本历史</strong><span className="grow"/>
      <button onClick={refresh} disabled={busy}><RefreshCw size={14}/>刷新版本</button></div>
    <p className="muted">每轮保存运行前后的工程，关联当轮验收与试玩记录。恢复前会自动备份当前状态。</p>
    {project.history_source && <p>试做来源为「{project.history_source.project_name}」的「{project.history_source.label}」版本，
      文件修订 <code>{project.history_source.revision.slice(0, 12)}</code>。本项目单独记录试玩和验收。</p>}
    {project.history_error && <p className="history-error" role="alert">上次恢复尚未完成：{project.history_error}</p>}
    {error && <p className="history-error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {supportsBaselines && <details className="project-baselines"><summary>玩法回归基线 · {baselines.items.length} 条</summary>
      {!baselines.items.length && <p className="muted">暂无保留的玩法场景。</p>}
      {baselines.items.map(item => <div key={item.id} className="version-change"><b>{item.scenario.name}</b> · {item.scenario.device === 'mobile' ? '手机' : '桌面'} · 修订 {item.revision}{' '}
        <button disabled={busy} onClick={() => view(item.version_id)}><History size={14}/>查看来源版本</button>
      </div>)}
    </details>}
    <details className="project-memories"><summary>项目记忆 · {memories.filter(m => active(m) || recurring(m)).length} 条可参考{proposals.length ? ` · ${proposals.length} 条规则变更待审` : ''}{staleCount ? ` · ${staleCount} 条待核对` : ''}{recurCount ? ` · ${recurCount} 条可能复发` : ''}{!memoryEnabled ? ' · 全局记忆已关闭' : ''}</summary>
      <PendingRules items={memories} proposals={proposals} busy={busy} save={saveRule}/>
      {shadow && shadow.samples > 0 && <p className="muted">记忆影子评测 · 最近 {shadow.samples} 次有候选记忆的对照中，
        {shadow.reordered} 次列表不同，其中 {shadow.changed_set} 次入选条目不同。用户修正入选数差值（混合 − 原排序）：
        {shadow.correction_delta >= 0 ? ' +' : ' '}{shadow.correction_delta} 条。差异不代表交付质量提升。</p>}
      <p className="muted">自动保留设计决定、用户修正、否定方案与失败经验。已解决的问题和已被取代的决定不再用于新任务；已开始的运行保留当时引用的记录。工程恢复到更早版本后，被撤回改动中的设计决定标为待核对，只在相关时附注引用；历史问题照常参考，若记录或解决它的版本被撤回，则提示可能复发，已解决的也重新参考。恢复回来或确认后自动解除。</p>
      <div className="memory-dream" aria-label="Dream 记忆整理">
        <div className="workspace-actions">
          <button disabled={busy} onClick={() => dream(() => api.dreamMemories(project.id), batch => batch.changes.length ? `已合并 ${batch.changes.length} 条重复记忆，可在下方整理记录中一键回滚。` : '没有需要合并的重复记忆。')}><Moon size={14}/>立即整理</button>
          <small>Dream 保留手动记录、修订和追踪中的规则。用户修正只合并完全相同的内容。{dreams.auto_dream ? '项目空闲 10 分钟后自动整理。' : '自动整理已在工作空间关闭。'}{dreams.last_scan_at ? ` 上次检查 ${new Date(dreams.last_scan_at).toLocaleString()}` : ''}</small>
        </div>
        {dreams.batches.slice(0, 5).map(batch => <details key={batch.id}>
          <summary>{new Date(batch.at).toLocaleString()} · {batch.trigger === 'idle' ? '空闲整理' : '手动整理'} · 合并 {batch.changes.length} 条{batch.undone_at ? ' · 已回滚' : ''}</summary>
          {batch.changes.map(change => <p key={change.memory_id}><small>「{change.text}」→ 保留「{change.kept_text}」</small></p>)}
          {batch.undone_at
            ? !!batch.skipped.length && <p className="muted">{batch.skipped.length} 条在整理后已被修改，回滚时保留了修改。</p>
            : <button disabled={busy} onClick={() => dream(() => api.undoDream(project.id, batch.id), result => `已回滚这次整理，恢复 ${result.restored.length} 条记忆${result.skipped.length ? `；${result.skipped.length} 条在整理后被修改，保留了修改` : ''}。`)}><RotateCcw size={14}/>回滚这次整理</button>}
        </details>)}
      </div>
      <form className="workspace-form" aria-label="新增项目记忆" onSubmit={async event => {
        event.preventDefault(); setBusy(true); setError('')
        try { await api.addProjectMemory(project.id, newMemory, newKind); setNewMemory(''); await refresh() }
        catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
      }}>
        <label>记忆类别<select value={newKind} onChange={e => setNewKind(e.target.value as ProjectMemory['kind'])}>{Object.entries(memoryKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>项目约定<textarea required maxLength={1200} value={newMemory} onChange={e => setNewMemory(e.target.value)} placeholder="记录本项目需要保留的决定或修正"/></label>
        <div><button type="submit" disabled={busy || !newMemory.trim()}>添加项目记忆</button></div>
      </form>
      {!memories.length && <p className="muted">暂无项目记忆。专家记录决定或遇到问题后，会在本轮结束时沉淀。</p>}
      {[...memories].reverse().map(item => <article key={item.id} className="project-memory">
        <strong>{memoryKinds[item.kind]} · 修订 {item.revision ?? 1}{memoryStates[item.state ?? 'active'] ?? ''}{active(item) && item.stale ? ' · 待核对' : ''}{recurring(item) ? ' · 可能复发' : ''}{!item.enabled ? ' · 已停用' : ''}</strong><p>{item.text}</p>
        <small>{new Date(item.created_at).toLocaleString()} · 来源 {item.source === 'user' ? '手动记录' : item.run_id}{item.task_id ? ` / ${item.task_id}` : ''}</small>
        {item.rule_key && <small className="rule-origin">追踪主题：{item.rule_key}{!item.enabled && ' · 追踪已暂停'}</small>}
        <RuleOrigin origin={item.rule_origin}/>
        {active(item) && item.stale && <small className="memory-stale">待核对：工程已恢复到更早的版本，这条记录产生于被撤回的改动，当前文件可能已不包含它。</small>}
        {recurring(item) && <small className="memory-stale">可能复发：{item.state === 'resolved' ? '标记已解决' : '记录这个问题'}时所在的版本已被撤回，当时的修复可能随之撤回。新任务会照常参考，并提醒专家动手前先检查。</small>}
        {item.state === 'merged' && item.merged_into && <small className="memory-merged">已合并到：{memories.find(other => other.id === item.merged_into)?.text.slice(0, 80) ?? item.merged_into}</small>}
        {editingMemory?.item.id === item.id && <form className="memory-editor" aria-label="修订项目记忆" onSubmit={event => { event.preventDefault(); saveMemory(editingMemory.item, { text: editingMemory.text }) }}>
          <label>修订内容<textarea maxLength={1200} required value={editingMemory.text} onChange={e => setEditingMemory({ ...editingMemory, text: e.target.value })}/></label>
          <button disabled={busy} type="submit">保存修订</button><button disabled={busy} type="button" onClick={() => setEditingMemory(null)}>取消</button>
        </form>}
        <div>{item.version_id && <button className="text-button" disabled={busy} onClick={() => view(item.version_id!)}>查看来源版本</button>}
          {active(item) && item.stale && <button className="text-button" disabled={busy} onClick={() => confirmMemory(item)}>确认仍然有效</button>}
          {recurring(item) && item.state === 'resolved' && <button className="text-button" disabled={busy} onClick={() => changeMemoryState(item, 'resolved')}>确认当前版本已解决</button>}
          <button className="text-button" disabled={busy} onClick={() => setEditingMemory({ item, text: item.text })}>修订内容</button>
          {active(item) && <TrackRule key={item.revision} item={item} busy={busy} save={saveRule}/>}
          <button className="text-button" disabled={busy} onClick={() => changeMemoryState(item)}>{item.state && item.state !== 'active' ? '重新作为参考' : item.kind === 'failure' ? '标记为已解决' : '标记为已被取代'}</button>
          {(!item.state || item.state === 'active') && <button className="text-button" disabled={busy} onClick={() => toggleMemory(item)}>{item.enabled ? '停用这条记忆' : '启用这条记忆'}</button>}</div>
        {!!item.history?.length && <details><summary>修订历史与回滚</summary>{[...item.history].reverse().map(revision => <div key={revision.revision}>
          <small>修订 {revision.revision} · {revision.enabled ? '已启用' : '已停用'}</small><p>{revision.text}</p>
          <RuleOrigin origin={revision.rule_origin}/>
          <button disabled={busy} onClick={() => saveMemory(item, { restore_revision: revision.revision })}>恢复修订 {revision.revision}</button>
        </div>)}</details>}
        {item.kind === 'decision' && !!item.decision_links?.length &&
          <DecisionDetails memory={item} projectId={project.id} summary="决定来源、采用任务与验收项"/>}
        {!!item.used_by?.length && <details><summary>进入运行上下文 · {item.used_by.length} 次</summary>{item.used_by.map(use => <p key={use.run_id}><small>{use.run_id} · 引用修订 {use.revision}</small></p>)}</details>}
      </article>)}
    </details>
    <div className="history-layout">
      <div className="version-list" aria-label="版本列表">
        {!versions.length && <p className="muted">暂无快照。下一轮运行时将自动开始记录。</p>}
        {versions.map(v => <button key={v.id} className={'version-card' + (detail?.id === v.id ? ' selected' : '')}
          disabled={busy} onClick={() => view(v.id)} aria-pressed={detail?.id === v.id}>
          <span><b>{kinds[v.kind] ?? v.kind}</b><small>{v.accepted ? '当时验证通过' : '当时未验证通过'}{v.revision === sourceRevision ? ' · 当前文件内容' : ''}</small></span>
          <strong>{v.label}</strong><small>{new Date(v.created_at).toLocaleString()} · {v.file_count} 个文件</small>
          <span className="version-link">{v.kind === 'run_end' ? '查看本轮改动' : '查看快照差异'}</span>
        </button>)}
      </div>
      <div className="version-detail" aria-live="polite">
        {loading ? <p>正在读取差异…</p> : !detail ? <p className="muted">选择一个版本，查看工程改动与验收证据。</p> : <>
          <h3>{detail.label}</h3>
          <p className="muted">{detail.accepted ? '此快照通过了对应工程版本的验收。' : '此快照未标记为已验收。'} · {detail.changes.length} 个文件改动</p>
          <button className="secondary" disabled={busy || !revision || detail.revision === sourceRevision} onClick={() => setConfirming(true)}>
            <RotateCcw size={14}/>{detail.accepted ? '恢复到已验收版本' : '恢复此快照'}</button>
          <button className="secondary" disabled={busy} onClick={fork}><GitFork size={14}/>从此版试做</button>
          {confirming && <div className="restore-confirm" role="group" aria-label="确认恢复工程">
            <p>将当前工程恢复为「{detail.label}」。原工程会保存为备份；引擎缓存和构建产物需要重新生成。模型外部状态不随文件恢复，恢复后需重新验证。</p>
            <button className="primary" disabled={busy} onClick={restore}>{busy ? '正在恢复…' : '备份并恢复'}</button>
            <button disabled={busy} onClick={() => setConfirming(false)}>取消</button>
          </div>}
          {detail.evidence.error && <p>{detail.evidence.error}</p>}
          {detail.evidence.summary && <details><summary>本轮交付说明</summary><p className="history-text">{detail.evidence.summary}</p></details>}
          <ValidationBriefSummary stage={detail.evidence.creation_stage} brief={detail.evidence.validation_brief} feedbackId={detail.evidence.feedback_id}/>
          <IterationPanel project={project} filterRevision={detail.evidence_revision ?? detail.revision} readOnly/>
          <AcceptanceDetails contract={detail.evidence.acceptance} history={detail.evidence.acceptance_history}
            results={[...detail.evidence.tasks].reverse().find(t => t.qa?.acceptance_results)?.qa?.acceptance_results}/>
          <BaselineResults version={detail}/>
          {supportsBaselines && <BaselineEditor key={detail.id} version={detail} items={baselines.items} limit={baselines.limit} busy={busy} save={saveBaseline}/>}
          {detail.evidence.tasks.map((t, index) => <div key={t.id}>
            {t.qa && <p><b>{t.title} · {t.qa.passed ? 'QA 通过' : 'QA 未通过'}</b>：{t.qa.summary}</p>}
            <ExperienceDetails report={t.experience} attempts={t.playtests} comparisons={t.strategy_comparisons} decisions={detail.evidence.steering}
              earlier={detail.evidence.tasks.slice(0, index).flatMap(item => item.experience?.evidence ?? [])}/>
          </div>)}
          <div className="version-changes">{!detail.changes.length && <p className="muted">工程内容没有变化。</p>}
            {detail.changes.map(change => <details key={change.path} className="version-change">
              <summary><b>{({ added: '新增', deleted: '删除', modified: '修改' })[change.status]}</b> {change.path}</summary>
              <p className="muted">{change.before_size} → {change.after_size} 字节{change.binary ? ' · 二进制文件' : ''}</p>
              {change.diff && <pre tabIndex={0}>{change.diff}</pre>}
              {change.truncated && <p className="muted">差异过长，部分内容已省略；完整文件仍保存在快照中。</p>}
            </details>)}
          </div>
        </>}
      </div>
    </div>
  </section>
}
