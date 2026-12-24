import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  ArrowUpRight, BookOpen, Boxes, BrainCircuit, ChevronRight, Clapperboard, Code2, Compass, FileCode2, FlaskConical,
  History, Info, Lightbulb, ListChecks, MessageSquareText, NotebookText, Palette, PenLine, RefreshCw, RotateCcw,
  ScanLine, SlidersHorizontal, StickyNote, UsersRound, Workflow, GitCompareArrows, PackageOpen,
} from 'lucide-react'
import { api, errMsg } from '../../api'
import { mindDraft, mindSections, selectMindPlan } from '../../game-mind'
import type { GameMind, IterationDraft, MindPlan, MindSection, Project } from '../../types'
import { useToast, type Tab } from '../../ui'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import type { PlayAction } from './PlayPanel'
import WorldModelDialog, { type MindTool } from './WorldModelDialog'
import StudioDialog, { studios, type StudioTool } from './StudioDialog'
import CoPlayCheckDialog from './CoPlayCheckDialog'
import MindIllustration from './MindIllustration'
import ExperienceGoalPanel from './ExperienceGoalPanel'
import PlayExploration from './PlayExploration'
import ProjectHubDialog from './ProjectHubDialog'
import TuningImpactDialog from './TuningImpactDialog'
import MindAssetsDialog from './MindAssetsDialog'
import './game-mind.css'

type Props = {
  project: Project; active: boolean; versionSignal: string; onRefresh: () => void
  onOpenTab: (tab: Tab) => void; onCanvas: (nodeId?: string) => void; onOpenSource: (source: SourceLocation) => void
  onKnowledge: () => void
  onAskFix: (text: string) => void; onIterationDraft: (draft: IterationDraft) => void
  onPrototype: (project: Project) => void; onPlay: (action: PlayAction) => void
}

const mainTools = [
  ['world', '世界模型', '关系图谱与规则推演'],
  ['machine', '试玩时光机', '录制与分支回放'],
  ['parallel', '平行宇宙', '多版本同步试玩'],
  ['regression', '体验锁与回归', '复验已锁定结果'],
] as const
const moreTools = [
  ['direct', Clapperboard, '创意导演', '试玩独立的玩法原型'],
  ['explore', Compass, '自主探索', '从已有路线寻找新解法'],
  ['cohort', UsersRound, '虚拟玩家', '对比不同操作习惯的影响'],
  ['evolve', FlaskConical, '参数自进化', '用同一路线对照 Web 参数'],
] as const
const planIcons = { direction: Lightbulb, prototype: Code2, systems: SlidersHorizontal, art: Palette, release: ScanLine,
  iteration: MessageSquareText, rethink: RotateCcw }
const goalExamples: Record<MindPlan['id'], string> = {
  direction: '让玩家只用一个按钮，在一分钟内完成一局。',
  prototype: '先实现第一关，支持失败后立即重试。',
  systems: '增加宠物养成，保留现有的资源收支和存档。',
  art: '统一按钮配色，确保手机上也能看清提示。',
  release: '检查网页首屏加载和触控操作，列出发布前必须修复的问题。',
  iteration: '只改这次反馈提到的问题，保留原有通关路线。',
  rethink: '保留角色和场景，探索两种不同的核心玩法。',
}
const sectionIcons = { design: Workflow, files: FileCode2, assets: Boxes, memory: NotebookText, history: History,
  knowledge: BookOpen, drafts: PenLine, notes: StickyNote }

export default function GameMindPanel({ project, active, versionSignal, onRefresh, onOpenTab, onCanvas, onKnowledge, onOpenSource,
  onAskFix, onIterationDraft, onPrototype, onPlay }: Props) {
  const notify = useToast()
  const [refresh, setRefresh] = useState(0)
  const key = `${project.id}:${project.updated_at}:${versionSignal}:${refresh}`
  const [snapshot, setSnapshot] = useState<{ key: string; mind: GameMind }>()
  const [studio, setStudio] = useState<{ tool: StudioTool; revision: string }>()
  const [check, setCheck] = useState<GameMind>()
  const [impact, setImpact] = useState<GameMind>()
  const [assets, setAssets] = useState<{ pid: string; mind: GameMind }>()
  const [extra, setExtra] = useState<{ view: 'explore' | 'hub'; revision: string }>()
  const [dialog, setDialog] = useState<{ tool: MindTool; mind: GameMind }>()
  const [error, setError] = useState('')
  const [draftError, setDraftError] = useState('')
  const [drafting, setDrafting] = useState(false)
  const [goal, setGoal] = useState('')
  const [selected, setSelected] = useState<MindPlan['id']>()
  const draftRequest = useRef<AbortController | null>(null)
  const mind = snapshot?.mind
  const plan = mind && selectMindPlan(mind.plans, selected, goal)
  const stale = active || snapshot?.key !== key
  const busy = stale || drafting
  const canPlay = !!project.preview_url && !!mind?.browser_ready
  const web = project.engine === 'web'
  const manual = selected === plan?.id && !!selected

  function choosePlan(id?: MindPlan['id']) {
    setSelected(id)
    setDraftError('')
  }

  function requirement(id: MindTool | 'machine' | 'regression') {
    if (id === 'world' || id === 'direct') return ''
    if (!web && (id === 'parallel' || id === 'evolve')) return '仅支持 Web'
    if (!mind?.browser_ready) return web ? '需要网页入口' : project.engine === 'dsl' ? '需先导出网页' : '需要 Web 或 DSL'
    if (!canPlay && (id === 'machine' || id === 'regression')) return '需要可试玩版本'
    return ''
  }

  useEffect(() => {
    setDrafting(false); setDraftError(''); setError('')
    if (active) return
    const request = new AbortController()
    void api.gameMind(project.id, request.signal).then(result => {
      if (!request.signal.aborted) setSnapshot({ key, mind: result })
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => { request.abort(); draftRequest.current?.abort() }
  }, [project.id, key, active])

  function openSection(kind: MindSection['kind'], id?: string) {
    if (kind === 'design' || kind === 'notes') return onCanvas(id)
    if (kind === 'knowledge' || kind === 'drafts') return onKnowledge()
    if (kind === 'files' && id) return onOpenSource({ file: id, line: 1, column: 1, symbol: '' })
    onOpenTab(kind === 'files' ? 'workspace' : kind === 'assets' ? 'assets' : 'history')
  }

  async function createDraft() {
    if (!mind || !plan || busy) return
    if (!plan.feedback_id) return onAskFix(mindDraft(mind, plan, goal))
    const request = new AbortController()
    draftRequest.current = request
    setDrafting(true); setDraftError('')
    try {
      const draft = await api.iterationDraft(project.id, plan.feedback_id, request.signal)
      if (!request.signal.aborted) onIterationDraft({ ...draft, text: mindDraft(mind, plan, goal, draft.text) })
    } catch (reason) {
      if (!request.signal.aborted) setDraftError(errMsg(reason))
    } finally {
      if (!request.signal.aborted) setDrafting(false)
    }
  }

  return <section className="game-mind" aria-label="GameMind 智能中枢">
    <header className="mind-heading">
      <h2><BrainCircuit size={21}/> GameMind <span>智能中枢</span></h2>
      {mind && <span className="mind-stage">{mind.stage}</span>}
      {mind && <small title={mind.revision}>工程 {mind.revision.slice(0, 10)}</small>}
      {web && mind?.browser_ready && <button type="button" className="text-button" aria-label="检查共创接入" title="检查共创接入"
        disabled={busy} onClick={() => setCheck(mind)}><ListChecks size={15}/><span>检查共创接入</span></button>}
      <button type="button" className="text-button" aria-label="刷新概览" title="刷新概览"
        disabled={active || drafting || (stale && !error)} onClick={() => setRefresh(value => value + 1)}>
        <RefreshCw size={14}/> <span>刷新概览</span></button>
    </header>
    {active ? <p role="status">专家团正在制作，结束后将自动更新项目概览。</p>
      : error ? <p role="alert">{error} 请刷新概览后重试。</p> : stale && <p role="status">正在核对工程与项目资料…</p>}
    {mind && plan && <>
      <nav className="mind-tools" aria-label="项目工具">
        <div className="mind-main-tools">
          {mainTools.map(([id, name, detail]) => {
            const reason = requirement(id)
            return <button type="button" key={id} data-tool={id} disabled={busy || !!reason} title={reason || detail}
              onClick={() => id === 'machine' || id === 'regression' ? onPlay(id) : setDialog({ tool: id, mind })}>
              <MindIllustration tool={id}/>
              <span><strong>{name}</strong><small>{reason || detail}</small></span>
              <ArrowUpRight size={15}/>
            </button>
          })}
        </div>
        <div className="mind-extra-tools">
          <button type="button" data-tool="assets" disabled={busy} onClick={() => setAssets({ pid: project.id, mind })}
            title="核对素材依赖、动作标记、性能预算与实拍步骤"><Boxes size={16}/>资产与实测</button>
          {web && <button type="button" data-tool="impact" disabled={busy} onClick={() => setImpact(mind)}
            title="预查改动玩法参数会影响的源码、规则和体验锁"><SlidersHorizontal size={16}/>预查影响</button>}
          {moreTools.map(([id, Icon, name, detail]) => {
            const reason = requirement(id)
            return <button type="button" key={id} data-tool={id} disabled={busy || !!reason}
              title={reason || detail} aria-description={reason || detail} onClick={() => setDialog({ tool: id, mind })}>
              <Icon size={16}/>{name}
            </button>
          })}
          {!mind.browser_note && <small>实验结果不计入正式验收</small>}
        </div>
      </nav>
      <nav className="studio-launch" aria-label="创作实验">
        {web && <>
          <button type="button" data-explore="play" disabled={busy || !canPlay}
            onClick={() => setExtra({ view: 'explore', revision: mind.revision })}><GitCompareArrows size={15}/>探索玩法</button>
          <button type="button" data-explore="hub" disabled={busy}
            onClick={() => setExtra({ view: 'hub', revision: mind.revision })}><PackageOpen size={15}/>导出到 Agentic Hub</button>
        </>}
        {studios.map(([tool, Icon, title]) => <button type="button" key={tool} data-studio={tool} disabled={busy}
          onClick={() => setStudio({ tool, revision: mind.revision })}><Icon size={15}/>{title}</button>)}
      </nav>
      {mind.browser_note && <div className="mind-note">
        <Info size={15}/><span>{mind.browser_note}</span>
        {(web || project.engine === 'dsl') && <button type="button" className="text-button" onClick={() => onOpenTab('workspace')}>打开工程 <ArrowUpRight size={13}/></button>}
      </div>}
      {(web || project.engine === 'dsl') && <ExperienceGoalPanel key={project.id} pid={project.id}
        revision={mind.revision} signalKey={key} disabled={busy} canPlay={canPlay} question={mind.question}
        draft={goal} onUse={setGoal} onRecord={() => onPlay('machine')} onFeedback={() => onOpenTab('play')}/>}
      <div className="mind-body">
        <nav className="mind-plans" aria-label="开发方向">
          <h3>开发方向</h3>
          {mind.plans.map((item, index) => {
            const Icon = planIcons[item.id]
            return <button key={item.id} type="button" data-plan={item.id} disabled={drafting}
              aria-pressed={item.id === plan.id} onClick={() => choosePlan(item.id)}>
              <Icon size={16}/>{item.title}{index === 0 ? <small>推荐</small> : <ChevronRight size={14}/>}
            </button>
          })}
          {mind.plans.length > 1 && <>
            <select aria-label="选择开发方向" value={manual ? plan.id : ''} disabled={drafting}
              onChange={event => choosePlan(mind.plans.find(item => item.id === event.target.value)?.id)}>
              <option value="">自动匹配{!manual && ` · ${plan.title}`}</option>
              {mind.plans.map((item, index) => <option key={item.id} value={item.id}>{item.title}{index === 0 && '（推荐）'}</option>)}
            </select>
            {manual ? <button type="button" className="text-button mind-reset" disabled={drafting} onClick={() => choosePlan()}>
              <RotateCcw size={13}/> 恢复自动匹配</button> : <small>{plan.feedback_id ? '优先采用本版已确认的反馈' : '按项目和目标自动匹配'}</small>}
          </>}
        </nav>
        <article className="mind-plan" aria-label="本轮计划">
          <h3 aria-live="polite">{plan.title}{!manual && plan !== mind.plans[0] && <small>按目标匹配</small>}</h3>
          <p>{plan.basis}</p>
          {mind.question && <p className="mind-question"><strong>本轮验证问题</strong>{mind.question}</p>}
          <label>本轮目标与约束 <small>选填</small>{goal && <small aria-hidden="true">{goal.length} / 1200</small>}
            <textarea maxLength={1200} rows={2} value={goal} disabled={drafting} onChange={event => setGoal(event.target.value)}
              placeholder={`例如，${goalExamples[plan.id]}`}/>
          </label>
          {draftError && <p role="alert">{draftError}</p>}
          <div className="mind-draft-actions"><small>草稿会在「创作」中打开，不会自动发送</small>
            <button type="button" className="primary mind-draft" disabled={busy} onClick={() => void createDraft()}>
              <PenLine size={15}/>{drafting ? '正在核对反馈…' : plan.id === 'rethink' ? '生成提案草稿' : '生成开发草稿'}</button>
          </div>
          <h4>建议分工</h4>
          <ol>{plan.steps.map((step, index) => <li key={step.role}>
            <span>{index + 1}</span><strong>{step.role}</strong><p>{step.task}</p>
          </li>)}</ol>
          <div className="mind-check"><ListChecks size={17}/><div><strong>验收条件</strong><p>{plan.check}</p></div></div>
        </article>
        <aside className="mind-knowledge" aria-label="项目知识">
          <h3>项目知识</h3>
          {mind.sections.map(({ kind, items, count }) => {
            const Icon = sectionIcons[kind]
            return <section key={kind} data-section={kind}>
              <button type="button" className="mind-source" onClick={() => openSection(kind, kind === 'notes' ? items.at(-1)?.id : undefined)}>
                <Icon size={15}/><strong>{mindSections[kind]}</strong><span>{count}</span><ArrowUpRight size={13}/>
              </button>
              {items.map(item => kind === 'files' || kind === 'design' || kind === 'notes'
                ? <button type="button" className="mind-item" key={item.id} title={item.label} onClick={() => openSection(kind, item.id)}>{item.label}</button>
                : <small key={item.id} title={item.label}>{item.label}</small>)}
              {kind === 'drafts' && <small>发布后才能用于检索</small>}
            </section>
          })}
          {mind.warnings.map(warning => <small key={warning} role="status">{warning}</small>)}
        </aside>
      </div>
    </>}
    {assets?.pid === project.id && <MindAssetsDialog pid={project.id} revision={assets.mind.revision}
      canvasRevision={assets.mind.canvas_revision}
      disabled={busy || assets.mind.revision !== mind?.revision || assets.mind.canvas_revision !== mind?.canvas_revision}
      onClose={() => setAssets(undefined)} onCanvas={onCanvas} onOpenSource={onOpenSource}
      onRefresh={() => { setAssets(undefined); setRefresh(n => n + 1) }}
      onPlay={canPlay ? action => { setAssets(undefined); onPlay(action) } : undefined}/>}
    {impact && <TuningImpactDialog pid={project.id} revision={impact.revision} canvasRevision={impact.canvas_revision}
      disabled={busy || impact.revision !== mind?.revision || impact.canvas_revision !== mind?.canvas_revision}
      goal={goal} onClose={() => setImpact(undefined)} onOpenSource={onOpenSource} onDraft={onIterationDraft}/>}
    {extra?.view === 'explore' && <PlayExploration pid={project.id} revision={extra.revision}
      disabled={busy || extra.revision !== mind?.revision} onClose={() => setExtra(undefined)}
      onRecord={() => { setExtra(undefined); onPlay('machine') }}
      onAdopted={() => {
        setExtra(undefined); onRefresh(); setRefresh(n => n + 1); notify('参数已采用，可在玩法参数中撤销。'); onPlay('tuning')
      }}/>}
    {extra?.view === 'hub' && <ProjectHubDialog pid={project.id} name={project.name} revision={extra.revision}
      disabled={busy || extra.revision !== mind?.revision} onClose={() => setExtra(undefined)}/>}
    {check && <CoPlayCheckDialog pid={project.id} revision={check.revision} disabled={busy || check.revision !== mind?.revision}
      onClose={() => setCheck(undefined)} onAskFix={text => { setCheck(undefined); onAskFix(text) }}
      onRecord={canPlay ? () => { setCheck(undefined); onPlay('machine') } : undefined}
      onParallel={() => { setCheck(undefined); setDialog({ tool: 'parallel', mind: check }) }}/>}
    {studio && <StudioDialog initial={studio.tool} project={project} revision={studio.revision} goal={goal}
      disabled={busy || studio.revision !== mind?.revision} onClose={() => setStudio(undefined)}
      onChanged={message => { setStudio(undefined); onRefresh(); setRefresh(n => n + 1); notify(message) }}
      onRecord={() => { setStudio(undefined); onPlay('machine') }}
      onAskFix={text => { setStudio(undefined); onAskFix(text) }} onPrototype={child => { setStudio(undefined); onPrototype(child) }}
      onAdopted={() => { setStudio(undefined); onRefresh(); setRefresh(n => n + 1); onPlay('tuning') }}/>}
    {dialog && createPortal(<WorldModelDialog pid={project.id} initialTool={dialog.tool} revision={dialog.mind.revision}
      disabled={stale || dialog.mind.revision !== mind?.revision || dialog.mind.canvas_revision !== mind?.canvas_revision}
      browserReady={dialog.mind.browser_ready} allowTuning={web} onClose={() => setDialog(undefined)}
      onIterationDraft={onIterationDraft}
      onCanvas={onCanvas} onPrototype={onPrototype} onAskFix={onAskFix}
      onOpenSource={web || project.engine === 'dsl' ? onOpenSource : undefined}
      onSaved={name => { notify(`已复验并锁定：${name}`); setRefresh(value => value + 1) }}
      onAdopted={(_, lock) => {
        setDialog(undefined); onRefresh(); setRefresh(value => value + 1)
        notify('参数已保存，原版保留在版本历史。')
        if (canPlay) onPlay(lock ? { lock } : 'tuning')
      }}
      onRecord={canPlay ? () => onPlay('machine') : undefined} onRegression={canPlay ? () => onPlay('regression') : undefined}/>, document.body)}
  </section>
}
