import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, ArrowUpRight, Boxes, Braces, Clapperboard, ClipboardCheck, Columns3, Compass, FlaskConical, Gamepad2, History, MapPin, Orbit, RefreshCw, Search, SlidersHorizontal, UsersRound, Workflow } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { Adopted } from '../../parallel-play'
import type { GameTuning, IterationDraft, Project, WorldLink, WorldModel, WorldNode } from '../../types'
import TuningImpactDialog from './TuningImpactDialog'
import { initialWorldNode, worldContext, worldContrast, worldDraft, worldImpact, worldKinds, worldMatches, worldRelations, worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceLink } from '../shared/Resource'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import WorldSourceDialog, { type SourceView } from './WorldSourceDialog'
import PlayLabDialog from './PlayLabDialog'
import PlayerCohortDialog from './PlayerCohortDialog'
import EvolutionDialog from './EvolutionDialog'
import ParallelStudioDialog from './ParallelStudioDialog'
import FusionDialog from './FusionDialog'
import CreativeDirectorDialog from './CreativeDirectorDialog'
import './world-model.css'

export type MindTool = 'world' | 'explore' | 'cohort' | 'evolve' | 'parallel' | 'direct'

type Props = {
  pid: string; revision: string; disabled: boolean; onClose: () => void; onRecord?: () => void
  onRegression?: () => void; onCanvas: (nodeId?: string) => void; onAskFix?: (text: string) => void; onSaved: (name: string) => void
  initialTool?: MindTool; browserReady?: boolean; allowTuning?: boolean
  onOpenSource?: (source: SourceLocation) => void
  onIterationDraft?: (draft: IterationDraft) => void
  tuning?: GameTuning | null; onAdopted: Adopted
  onPrototype: (child: Project) => void
}

const icons = { input: Gamepad2, state: Braces, entity: Boxes, rule: Workflow, level: MapPin, parameter: SlidersHorizontal, baseline: ClipboardCheck }

export default function WorldModelDialog({ pid, revision, disabled, onClose, onRecord, onRegression, onCanvas, onAskFix, onSaved, tuning, onAdopted, onPrototype,
  initialTool = 'world', browserReady = true, allowTuning = true, onOpenSource, onIterationDraft }: Props) {
  const [model, setModel] = useState<WorldModel | null>(null)
  const [tool, setTool] = useState<MindTool>(initialTool)
  const [sampleRoute, setSampleRoute] = useState('')
  const [parameters, setParameters] = useState<GameTuning | null>()
  const direct = tool === 'direct'
  const needParameters = (tool === 'evolve' || tool === 'parallel') && tuning === undefined
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [selected, setSelected] = useState('')
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const [trail, setTrail] = useState<{ id: string; search: string; kind: string }[]>([])
  const list = useRef<HTMLElement>(null)
  const [intent, setIntent] = useState('')
  const [source, setSource] = useState<SourceView>()
  const [preview, setPreview] = useState<string>()
  useEffect(() => {
    if (direct) return
    const request = new AbortController()
    setModel(null); setError(''); setTrail([])
    void Promise.all([api.worldModel(pid, request.signal), needParameters ? api.gameTuning(pid) : undefined]).then(([result, values]) => {
      if (request.signal.aborted) return
      setParameters(values)
      setModel(result)
      setSelected(previous => result.nodes.some(node => node.id === previous) ? previous : initialWorldNode(result))
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, revision, refresh, direct, needParameters])

  const nodes = model?.nodes ?? []
  const links = model?.links ?? []
  const names = new Map(nodes.map(node => [node.id, node.name]))
  const routes = new Map(model?.routes.map(route => [route.id, route]))
  const visible = worldMatches(nodes, kind, search)
  const focus = visible.find(node => node.id === selected) ?? visible[0]
  const canCompare = browserReady && allowTuning && nodes.some(node => node.id.startsWith('tuning:'))
  const decision = model?.decision
  const stale = disabled || (!!model && model.revision !== revision)
  const related = links.filter(link => link.source === focus?.id || link.target === focus?.id)
  const measured = related.filter(link => link.kind === 'observed').map(link => ({ link, contrast: worldContrast(link).length > 0 }))
    .sort((left, right) => Number(right.contrast) - Number(left.contrast))
  const impact = model && focus ? worldImpact(model, focus.id) : []
  const previous = trail.at(-1)
  async function trace(view: SourceView) {
    setSource(view)
    try {
      const result = await api.worldSource(pid, view.request)
      setSource(current => current === view ? { ...view, result } : current)
    } catch (e) {
      setSource(current => current === view ? { ...view, error: errMsg(e) } : current)
    }
  }
  function choose(id: string, keepFilters = false) {
    if (focus && id !== focus.id) setTrail(items => [...items.slice(-19), { id: focus.id, search, kind }])
    setSelected(id)
    if (!keepFilters) { setSearch(''); setKind('') }
  }
  function undoChoice() {
    if (!previous) return
    setTrail(items => items.slice(0, -1))
    setSelected(previous.id); setSearch(previous.search); setKind(previous.kind)
  }
  useEffect(() => {
    // Reveal the selected node inside the list without scrolling the entire dialog.
    const nav = list.current
    const item = nav?.querySelector('[aria-pressed=true]')
    if (!nav || !item) return
    const reveal = () => {
      const bounds = nav.getBoundingClientRect(), box = item.getBoundingClientRect()
      if (box.left < bounds.left || box.right > bounds.right) nav.scrollLeft += box.left - bounds.left
      if (box.top < bounds.top || box.bottom > bounds.bottom) nav.scrollTop += box.top - bounds.top
    }
    const observer = new ResizeObserver(reveal)
    observer.observe(nav)
    reveal()
    return () => observer.disconnect()
  }, [tool, focus?.id, search, kind, source, preview])
  const label = (node: WorldNode) => {
    const Icon = icons[node.kind]
    return <><Icon size={15}/><span>{node.name}</span><small>{worldKinds[node.kind]}</small></>
  }
  const column = (title: string, edges: WorldLink[], direction: 'source' | 'target') => <div className="world-side">
    <strong>{title} · {edges.length}</strong>
    {!edges.length && <small>尚无关联</small>}
    {edges.map(link => <button type="button" key={`${link[direction]}:${link.kind}:${link.label}`} data-kind={link.kind}
      onClick={() => choose(link[direction])}>
      <span>{names.get(link[direction])}</span><small>{worldRelations[link.kind]} · {link.label}{link.count ? ` × ${link.count}` : ''}</small>
    </button>)}
  </div>

  const back = () => { setTool('world'); setSampleRoute('') }
  if (preview && model) return <TuningImpactDialog pid={pid} revision={model.revision} canvasRevision={model.canvas_revision}
    initialParameter={preview} disabled={stale} goal={intent} onClose={onClose} onBack={() => setPreview(undefined)}
    onOpenSource={onOpenSource} onDraft={onIterationDraft}/>
  if (source && onOpenSource) return <WorldSourceDialog view={source} intent={intent}
    disabled={stale || source.request.expected_revision !== revision} onBack={() => setSource(undefined)}
    onClose={onClose} onOpenSource={onOpenSource} onAskFix={onAskFix}
    onRetry={() => trace({ request: source.request, route: source.route })}/>
  if (tool === 'cohort' && model) return <PlayerCohortDialog pid={pid} model={model} disabled={stale}
    onClose={onClose} onBack={back} onRecord={onRecord} onAskFix={onAskFix}/>
  if (direct) return <CreativeDirectorDialog pid={pid} revision={revision} disabled={stale}
    onClose={onClose} onBack={back} onRecord={onRecord} onAskFix={onAskFix} onPrototype={onPrototype}/>
  if (tool === 'parallel' && model && (!needParameters || parameters !== undefined)) {
    const values = tuning ?? parameters ?? null
    if (sampleRoute && values) return <FusionDialog pid={pid} model={model} tuning={values} initial={{ routeId: sampleRoute }}
      disabled={stale} onClose={onClose} onBack={back} onAdopted={onAdopted} onAskFix={onAskFix}/>
    return <ParallelStudioDialog key={model.revision} pid={pid} model={model} tuning={values} disabled={stale} focusId={focus?.id}
      onClose={onClose} onBack={() => { back(); setRefresh(value => value + 1) }} onRecord={onRecord}
      onSaved={onSaved} onAdopted={onAdopted} onAskFix={onAskFix}/>
  }
  if (tool === 'evolve' && model && (!needParameters || parameters !== undefined)) return <EvolutionDialog pid={pid} model={model} tuning={tuning ?? parameters ?? null} disabled={stale}
    onClose={onClose} onBack={back} onRecord={onRecord} onAdopted={onAdopted} onAskFix={onAskFix}/>
  if (tool === 'explore' && model) return <PlayLabDialog pid={pid} model={model} disabled={stale} onClose={onClose}
    onBack={() => { back(); setModel(null); setRefresh(value => value + 1) }} onAskFix={onAskFix}
    onSaved={onSaved} onRegression={onRegression} onRecord={onRecord}/>

  return <Modal wide className="world-model" onClose={onClose} title={<><Orbit size={20}/> 游戏世界模型</>}
    headerActions={<button type="button" className="text-button" disabled={!model && !error} onClick={() => setRefresh(value => value + 1)}>
      <RefreshCw size={14}/> 刷新</button>}
    footer={<>
      <button type="button" className="secondary" onClick={onClose}>关闭</button>
      {onRecord && <button type="button" className="secondary" onClick={onRecord} disabled={stale}><History size={14}/> 去时光机</button>}
      {onRegression && nodes.some(node => node.kind === 'baseline') && <button type="button" className="secondary" disabled={stale} onClick={onRegression}>查看回归</button>}
      {onAskFix && <button type="button" className="primary" disabled={!model || !focus || stale}
        onClick={() => { if (model && focus) onAskFix(worldDraft(model, focus, intent)) }}>生成分析草稿</button>}
    </>}>
    {error && <p role="alert">{error} {tool !== 'world' && <button type="button" className="text-button" onClick={back}>返回世界模型</button>}</p>}
    {!model && !error && <p role="status">正在核对工程、画布和试玩原件…</p>}
    {stale && <p role="alert">工程已更新或正在制作，请重新加载稳定版本后查看。</p>}
    {model && <>
      <div className="world-meta">
        <strong>{nodes.length} 个节点 · {links.length} 条关系{(browserReady || routes.size > 0) && ` · ${routes.size} 份试玩报告`}</strong>
        <span title={model.revision}>工程 {model.revision.slice(0, 10)}</span>
        {model.canvas_revision && <span title={model.canvas_revision}>画布 {model.canvas_revision.slice(0, 8)}</span>}
        <span>{browserReady ? '操作后的变化不能证明因果，预演不计入验收。' : '画布记录设计意图，实际效果需试玩验证。'}</span>
      </div>
      <nav className="world-tools" aria-label="玩法实验">
        {browserReady && <button type="button" className="secondary small world-lab-open" onClick={() => setTool('explore')} disabled={stale}>
          <Compass size={14}/> 自主探索{model.lab?.status === 'confirmed' && ' · 已复现'}</button>}
        {browserReady && <button type="button" className="secondary small world-cohort-open" onClick={() => setTool('cohort')} disabled={stale}>
          <UsersRound size={14}/> 虚拟玩家</button>}
        {browserReady && allowTuning && <button type="button" className="secondary small world-evolve-open" onClick={() => setTool('evolve')} disabled={stale}>
          <FlaskConical size={14}/> 自进化</button>}
        {browserReady && allowTuning && <button type="button" className="secondary small world-parallel-open" onClick={() => setTool('parallel')} disabled={stale}>
          <Columns3 size={14}/> 平行宇宙</button>}
        <button type="button" className="secondary small world-direct-open" onClick={() => setTool('direct')} disabled={stale}>
          <Clapperboard size={14}/> 创意导演</button>
      </nav>
      {model.warnings.map(warning => <p className="world-note" key={warning} role="status">{warning}</p>)}
      {decision && <section className="world-decision" aria-label="最近一次时光机对照">
        <div><strong><History size={15}/> 时光机预演</strong><span>第 {decision.fork_step} 步</span>
          <button type="button" onClick={() => choose(decision.original)}>{names.get(decision.original)}</button>换成
          <button type="button" onClick={() => choose(decision.alternate)}>{names.get(decision.alternate)}</button>
          <span>{decision.first_difference ? `第 ${decision.first_difference} 步首次出现差异` : '所测内容未见差异'}</span></div>
        {!!decision.outcomes.length && <div>结尾对照{decision.outcomes.map(diff => <button type="button" key={diff.path}
          aria-pressed={focus?.id === `state:${diff.path}`} onClick={() => choose(`state:${diff.path}`)}>
          {diff.path}：{JSON.stringify(diff.original)} → {JSON.stringify(diff.alternate)}</button>)}</div>}
      </section>}
      {!nodes.length ? <div className="world-empty"><Orbit size={34}/><h3>还没有可追踪的玩法关系</h3>
        <p>在画布上定义角色、关卡和规则并连线，即可查看设计关系。{browserReady && '也可以用时光机记录操作对照。'}</p>
        <button type="button" className="secondary" onClick={() => onCanvas()}>打开画布</button></div>
        : <>
          <div className="world-filters">
            {previous && <button className="world-back" type="button" title={`返回 ${names.get(previous.id)}`}
              onClick={undoChoice}><ArrowLeft size={14}/> 上一节点</button>}
            <label><Search size={15}/><input value={search} type="search" aria-label="查找世界节点"
            placeholder="查名称、字段或节点 ID" onChange={event => setSearch(event.target.value)}/></label>
            <button type="button" aria-pressed={!kind} onClick={() => setKind('')}>全部 {nodes.length}</button>
            {Object.entries(worldKinds).map(([key, title]) => {
              const count = nodes.filter(node => node.kind === key).length
              return count ? <button type="button" key={key} aria-pressed={kind === key} onClick={() => setKind(key)}>{title} {count}</button> : null
            })}
          </div>
          {!focus ? <div className="world-empty" role="status">没有匹配的节点。<button type="button" className="text-button"
            onClick={() => choose(selected)}>清除筛选</button></div> : <div className="world-body">
            <nav aria-label="世界节点" ref={list} className="world-list">{visible.map(node => <button type="button" key={node.id}
              title={node.id} aria-pressed={node.id === focus.id} onClick={() => choose(node.id, true)}>{label(node)}</button>)}</nav>
            <div className="world-node-detail" key={focus.id}>
              <div className="world-map">
                {column('上游', related.filter(link => link.target === focus.id), 'source')}
                <ArrowRight size={16}/>
                <section className="world-focus" aria-label="当前节点"><strong aria-live="polite">{label(focus)}</strong><p>{focus.detail}</p>
                  {focus.canvas_id && <button type="button" className="text-button" disabled={stale} onClick={() => onCanvas(focus.canvas_id!)}>定位画布 <ArrowUpRight size={13}/></button>}
                  {allowTuning && focus.id.startsWith('tuning:') && <button type="button" className="text-button world-preview-parameter" disabled={stale}
                    onClick={() => setPreview(focus.id.slice('tuning:'.length))}><SlidersHorizontal size={14}/> 预查此参数</button>}
                  {canCompare && focus.id.startsWith('tuning:') && <button type="button" className="text-button world-try-parameter" disabled={stale}
                    onClick={() => setTool('parallel')}><Columns3 size={14}/> 平行试玩此参数</button>}
                </section><ArrowRight size={16}/>
                {column('下游', related.filter(link => link.source === focus.id), 'target')}
              </div>
              {!!measured.length && <section className="world-samples"><h4>实际变化 <small>步号含等待，每条关系最多展示 4 个样本。</small></h4>
                {measured.map(({ link, contrast }, index) => <details key={`${link.source}:${link.target}`} open={contrast || index === 0}>
                  <summary>{names.get(link.source)} → {names.get(link.target)} · {link.count} 次{contrast && <strong>同一操作，不同结果</strong>}</summary>
                  {link.samples.map(sample => {
                    const route = routes.get(sample.route)!
                    const context = worldContext(sample)
                    return <div key={`${sample.route}:${sample.step}`}><span><em>{worldSources[route.source]}</em> {route.name} · 第 {sample.step} 步</span>
                      <b>{JSON.stringify(sample.before)} → {JSON.stringify(sample.after)}</b>
                      <ResourceLink href={route.report_url} target="_blank" title={`${route.device} · 种子 ${route.seed ?? '未指定'}`}>报告 <ArrowUpRight size={12}/></ResourceLink>
                      {browserReady && onOpenSource && <button type="button" className="text-button world-source-open" disabled={stale}
                        title="在两个临时页面分别执行操作和等待，比较运行过的函数"
                        onClick={() => trace({ route, request: { expected_revision: model.revision,
                          route_id: sample.route, step: sample.step, field: link.target.slice('state:'.length) } })}>
                        <Braces size={13}/> 定位源码</button>}
                      {canCompare && <button type="button" className="text-button world-fusion-open" value={route.id} disabled={stale}
                        onClick={() => { setSampleRoute(route.id); setTool('parallel') }}>用此路线做四组对照</button>}
                      {contrast && <small>输入 {sample.duration_ms}ms{context && ` · 操作前 ${context}`}</small>}</div>
                  })}
                </details>)}
              </section>}
              {focus.kind !== 'baseline' && (browserReady || impact.length > 0) && <section className="world-impact"><h4>改动后建议复验 <small>最多追踪 5 层下游关系</small></h4>
                {impact.length ? impact.map(path => <button type="button" key={path.at(-1)!.target} onClick={() => choose(path.at(-1)!.target)}>
                  <ClipboardCheck size={14}/><span>{[focus.name, ...path.map(link => names.get(link.target))].join(' → ')}</span></button>)
                  : <small>未追踪到对应的回归基线，不代表改动没有影响。</small>}
              </section>}
            </div>
          </div>}
          {onAskFix && <label className="world-intent">改动设想<input value={intent} maxLength={500} placeholder="可选，例如：让第一次失误后仍有一次补救机会"
            onChange={event => setIntent(event.target.value)}/><small>草稿可编辑，不自动发送。</small></label>}
        </>}
    </>}
  </Modal>
}
