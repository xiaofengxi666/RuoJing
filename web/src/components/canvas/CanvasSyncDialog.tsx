import { useEffect, useState } from 'react'
import { LoaderCircle, Send } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { recipientLabel, skillFitsRoster, skillRoster } from '../../skill-inputs'
import { engineerFor } from '../../team-roster'
import { directChanges, pendingCount, type CanvasEditSource, type Diff, type Pending } from '../../canvas'
import { QUALITY_OPTIONS, selectableQuality } from '../../production-quality'
import { isStructuredText, textDiff } from '../../text-diff'
import type { AttachmentRef, CanvasCompile, GameQuality, Project, RunMode, TeamProfile, WorkflowMode, WorkflowStep } from '../../types'
import Modal from '../shared/Modal'
import { useComposerSkills } from '../team/useComposerSkills'
import { NODE_ICONS } from './CanvasNodes'

/** 画布同步时一并传给运行接口的执行设置。 */
export type RunOptions = {
  mode: RunMode
  attachments?: AttachmentRef[]
  teamId?: string
  skillIds?: string[]
  quality?: GameQuality
  workflow?: WorkflowMode
  workflowSteps?: WorkflowStep[]
  knowledgeEnabled?: boolean
  reviewPlan?: boolean
}
export type SyncOptions = RunOptions & { extra: string }

const show = (v: unknown, unit?: string) => typeof v === 'boolean' ? (v ? '开启' : '关闭') : `${String(v)}${unit ? ' ' + unit : ''}`

export function DiffLine({ d, source }: { d: Diff; source?: CanvasEditSource }) {
  if (d.kind === 'value') return <li><span>{d.item.label}</span><del>{show(d.from, d.item.unit)}</del><ins>{show(d.item.value, d.item.unit)}</ins>
    {source ? <small className={'cv-edit-badge ' + source}>{source === 'ai' ? 'AI' : '你'}</small> : d.item.binding && <em title="可直接写入源码">直写</em>}</li>
  if (d.kind === 'item-added') return <li><span>新增 {d.item.label}</span><ins>{show(d.item.value, d.item.unit)}</ins></li>
  if (d.kind === 'item-removed') return <li><span>移除 {d.item.label}</span></li>
  if (!d.from || !d.to || isStructuredText(d.from) || isStructuredText(d.to))
    return <li className="text"><span>{d.label}</span><del>{d.from || '（空）'}</del><ins>{d.to || '（空）'}</ins></li>
  // 原文标出删去的字词、修改后标出新增的字词，两行都保留完整文字便于通读。
  const parts = textDiff(d.from, d.to)
  return <li className="text cv-diff-words">
    <span>{d.label}</span>
    <del>{parts.map((p, i) => p.kind === 'ins' ? null : p.kind === 'del' ? <mark key={i} className="cv-diff-cut">{p.text}</mark> : p.text)}</del>
    <ins>{parts.map((p, i) => p.kind === 'del' ? null : p.kind === 'ins' ? <mark key={i} className="cv-diff-add">{p.text}</mark> : p.text)}</ins>
  </li>
}

export function PendingList({ pending }: { pending: Pending[] }) {
  return (
    <ul className="cv-pending">
      {pending.map(p => {
        if (p.kind === 'removed') return <li key={'r' + p.removed.name}><strong>删除 {p.removed.name}</strong></li>
        const Icon = NODE_ICONS[p.node.type]
        return <li key={p.node.id}>
          <strong><Icon size={13} />{p.node.name}{p.kind === 'added' && <small>新增</small>}</strong>
          {p.kind === 'node' && <ul className="cv-diff">{p.diffs.map((d, i) => <DiffLine key={i} d={d} />)}</ul>}
        </li>
      })}
    </ul>
  )
}

export default function SyncDialog({ project, pending, busy, onCompile, onClose, onSync }: {
  project: Project
  pending: Pending[]
  busy: boolean
  onCompile: (ids: string[], teamId?: string) => Promise<CanvasCompile>
  onClose: () => void
  onSync: (options: SyncOptions) => void
}) {
  const [mode, setMode] = useState<RunMode>('expert')
  const [extra, setExtra] = useState('')
  const [teamId, setTeamId] = useState('')
  const [skillIds, setSkillIds] = useState<string[]>([])
  const [quality, setQuality] = useState<GameQuality>(selectableQuality(project.quality))
  const [workflow, setWorkflow] = useState<WorkflowMode>('auto')
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>(['viewer'])
  const [knowledge, setKnowledge] = useState(false)
  const [reviewPlan, setReviewPlan] = useState(false)
  const [teams, setTeams] = useState<TeamProfile[]>([])
  const [skillQuery, setSkillQuery] = useState('')
  const { roles } = useMeta()
  const activeTeam = mode === 'team' ? teamId || undefined : undefined
  const catalog = useComposerSkills(project.id, activeTeam)
  const [compile, setCompile] = useState<CanvasCompile | null>(null)
  const [compileError, setCompileError] = useState('')
  const direct = directChanges(pending).length
  const rest = pendingCount(pending) - direct
  const availableTeams = teams.filter(team => team.enabled && team.engine === project.engine)
  const roster = skillRoster(roles, project.engine, { mode, role: engineerFor(project.engine), route: project.production_route ?? 'auto',
    team: availableTeams.find(team => team.id === activeTeam), selected: activeTeam ? undefined : project.expert_roles ?? undefined })
  const availableSkills = (catalog.skills ?? []).filter(skill => skill.enabled && skillFitsRoster(skill, roster)
    && (!skill.engines.length || skill.engines.includes(project.engine)))
  const selectedSkills = skillIds.filter(id => availableSkills.some(skill => skill.id === id))
  const needle = skillQuery.trim().toLowerCase()
  const visibleSkills = availableSkills.filter(skill => `${skill.id} ${skill.name} ${skill.description}`.toLowerCase().includes(needle))
  const toggleSkill = (id: string) => setSkillIds(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const toggleStep = (id: WorkflowStep) => setWorkflowSteps(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const invalid = workflow === 'custom' && !workflowSteps.length || !!skillIds.length && (catalog.loading || !!catalog.error)

  useEffect(() => {
    let live = true
    api.teams().then(items => { if (live) setTeams(items) }).catch(() => undefined)
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    setCompile(null)
    setCompileError('')
    const ids = pending.flatMap(item => item.kind === 'removed' ? [] : [item.node.id]).slice(0, 400)
    onCompile(ids, activeTeam)
      .then(result => { if (live) { setCompile(result); setCompileError('') } })
      .catch(error => { if (live) setCompileError(errMsg(error)) })
    return () => { live = false }
  }, [project.id, pending, onCompile, activeTeam])

  return (
    <Modal title="同步到游戏" onClose={onClose} footer={<>
      <button className="btn" onClick={onClose} disabled={busy}>取消</button>
      <button className="btn primary" disabled={busy || invalid}
        onClick={() => onSync({ mode, extra, teamId: activeTeam, skillIds: selectedSkills, quality,
          workflow, workflowSteps, knowledgeEnabled: knowledge, reviewPlan })}>
        {busy ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}开始同步</button>
    </>}>
      <div className="cv-sync">
        <div className="cv-sync-stats">
          <div><b>{direct}</b><span>个数值直接写入源码<br /><small>立即生效，并记录一个版本</small></span></div>
          <div><b>{rest}</b><span>处改动交给专家<br /><small>规则、描述与未关联源码的数值</small></span></div>
        </div>
        {rest > 0 && <>
          <div className="cv-sync-mode" role="radiogroup" aria-label="由谁修改">
            <label className={mode === 'expert' ? 'active' : ''}><input type="radio" checked={mode === 'expert'} onChange={() => setMode('expert')} />
              <span><strong>工程师快速修改</strong><small>适合调规则、改数值，几分钟完成</small></span></label>
            <label className={mode === 'team' ? 'active' : ''}><input type="radio" checked={mode === 'team'} onChange={() => setMode('team')} />
              <span><strong>专家团完整制作</strong><small>新增较大玩法时使用，含试玩与验收</small></span></label>
          </div>
          <div className="cv-sync-grid">
            {mode === 'team' && <label className="cv-sync-field">
              <span>专家团</span>
              <select value={teamId} onChange={event => setTeamId(event.target.value)}>
                <option value="">默认专家团</option>
                {availableTeams.map(team => <option key={team.id} value={team.id}>{team.name}</option>)}
              </select>
            </label>}
            {project.engine === 'web' && <label className="cv-sync-field">
              <span>制作质量</span>
              <select value={quality} onChange={event => setQuality(event.target.value as GameQuality)}>
                {QUALITY_OPTIONS.map(option => <option key={option.id} value={option.id}>{option.label} · {option.title}</option>)}
              </select>
            </label>}
            <label className="cv-sync-field">
              <span>制作流程</span>
              <select value={workflow} onChange={event => setWorkflow(event.target.value as WorkflowMode)}>
                <option value="auto">自动安排</option>
                <option value="default">默认流程</option>
                <option value="custom">自定义步骤</option>
              </select>
            </label>
          </div>
          {workflow === 'custom' && <div className="cv-sync-steps" role="group" aria-label="自定义制作步骤">
            {([['design', '设计规格'], ['model', project.production_route === 'html' ? '程序化 3D 模型' : '3D 模型'],
              ['viewer', 'HTML 展示'], ['audio', '音频模块']] as const).map(([id, label]) => <label key={id} className="cv-check">
              <input type="checkbox" checked={workflowSteps.includes(id)} onChange={() => toggleStep(id)} />{label}
            </label>)}
          </div>}
          <div className="cv-sync-checks">
            <label className="cv-check"><input type="checkbox" checked={knowledge} onChange={event => setKnowledge(event.target.checked)} />使用知识库与长期记忆</label>
            {mode === 'team' && <label className="cv-check"><input type="checkbox" checked={reviewPlan} onChange={event => setReviewPlan(event.target.checked)} />先确认计划再制作</label>}
          </div>
          <details className="cv-sync-skills">
            <summary>技能（已选 {selectedSkills.length} 个）</summary>
            <input type="search" aria-label="搜索画布同步技能" placeholder="搜索技能名称或编号" value={skillQuery} onChange={event => setSkillQuery(event.target.value)}/>
            {catalog.loading ? <p className="cv-hint">正在读取技能…</p> : catalog.error ? <p className="cv-hint">{catalog.error}
              <button type="button" className="text-button" onClick={() => void catalog.reload()}>重试</button></p>
            : visibleSkills.length ? <div className="cv-sync-skill-list">
              {visibleSkills.map(skill => <label key={skill.id} className="cv-check" title={`${skill.description} ${recipientLabel(skill, roster)}`}>
                <input type="checkbox" checked={skillIds.includes(skill.id)} onChange={() => toggleSkill(skill.id)} />
                <span>{skill.name}{skill.plugin_name ? ` · ${skill.plugin_name}` : ''}</span>
              </label>)}
            </div> : <p className="cv-hint">{needle ? '没有匹配的技能。' : '当前引擎和岗位没有适用的技能。'}</p>}
            {!catalog.loading && selectedSkills.length < skillIds.length && <p className="cv-hint">已排除本次不适用的技能，切回原岗位可恢复选择。</p>}
            <p className="cv-hint">不选则由系统自动匹配；选中的 Skill 会随本次任务冻结。</p>
          </details>
          <div className="cv-sync-plan">
            <div className="cv-sync-plan-head"><strong>工作流预览</strong>
              <span>{compile ? `${compile.tasks.length} 个任务 · ${compile.groups.length} 组` : '编译中…'}</span></div>
            {compileError && <p className="cv-hint">{compileError}</p>}
            {compile?.warnings.map((warning, index) => <p className="cv-hint" key={index}>{warning}</p>)}
            {compile && <details><summary>查看任务与依赖</summary>
              <ul>{compile.tasks.map(task => <li key={task.id}>
                <b>{task.title}</b><small>{task.role}{task.depends_on.length ? ` · 依赖 ${task.depends_on.length} 项` : ' · 无前置任务'}</small>
                <small>合并节点：{task.canvas_node_ids.map(id => pending.find(p => p.kind !== 'removed' && p.node.id === id)).map(p => p && p.kind !== 'removed' ? p.node.name : '其他节点').join('、')}</small>
              </li>)}</ul>
            </details>}
            <p className="cv-hint">{mode === 'team' ? '本次同步会按这份任务图执行。' : '工程师快速模式会合并成一次修改；专家团模式按这份任务图执行。'}</p>
          </div>
          <textarea rows={3} maxLength={1000} value={extra} placeholder="补充要求（可选），例如：新规则要有提示文字" onChange={e => setExtra(e.target.value)} />
        </>}
        <PendingList pending={pending} />
      </div>
    </Modal>
  )
}
