import { lazy, memo, Suspense, useEffect, useRef, useState } from 'react'
import CanvasRuleEditor from './CanvasRuleEditor'
import { recipeText } from '../../canvas-design'
import type { ReactNode } from 'react'
import { Box, Boxes, ChevronDown, ChevronRight, Clapperboard, ClipboardCheck, Flag, Gamepad2, Image, Keyboard, LayoutTemplate, Link2, LoaderCircle, Map as MapIcon, Music, Plus, Puzzle, ScrollText, Settings2, SlidersHorizontal, Sparkles, StickyNote, Trash2, Type, Users, Video, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { bindingText, NODE_SPECS, nodePorts, hasPorts, hasItems, isGenerationNode, newItem } from '../../canvas'
import type { CanvasEditSource } from '../../canvas'
import { applyInferredSemantics, inferItemSemantics } from '../../canvas-blueprint'
import GenerationNodeContent from './CanvasGenerationNodes'
import { generationBusy, GENERATION_STATUS } from '../../canvas-generation'
import { useMediaNode } from './useCanvasMedia'
import { errMsg } from '../../api'
import type { CanvasEdge, CanvasItem, CanvasNode, CanvasNodeData, CanvasNodeType, CanvasTilemap } from '../../types'
import { drawTilemap, TILE_PX } from './tilemap-render'
import { InputNode } from './CanvasInputNode'
const AnimationNode = lazy(() => import('./CanvasAnimationNode'))

const EffectNodeContent = lazy(() => import('./CanvasEffectNode'))
const ComponentNodeContent = lazy(() => import('./ComponentNode').then(m => ({ default: m.ComponentNodeContent })))
const PageNodeContent = lazy(() => import('./ComponentNode').then(m => ({ default: m.PageNodeContent })))

export const NODE_ICONS: Record<CanvasNodeType, LucideIcon> = {
  game: Gamepad2, params: SlidersHorizontal, entity: Users, level: MapIcon, rule: ScrollText, note: StickyNote,
  image: Image, text: Type, video: Video, model3d: Box, effect: Sparkles, blockout: Boxes, component: Puzzle, page: LayoutTemplate,
  audio: Music, playtest: ClipboardCheck, input: Keyboard, animation: Clapperboard,
}
export const NODE_GROUPS: { label: string; types: CanvasNodeType[] }[] = [
  { label: '创作', types: ['image', 'text', 'video', 'model3d', 'audio', 'animation', 'effect', 'blockout'] },
  { label: '数值', types: ['params', 'entity', 'level'] },
  { label: '玩法', types: ['input', 'rule', 'game', 'playtest'] },
  { label: '界面', types: ['component', 'page'] },
  { label: '其他', types: ['note'] },
]

/** 文本承载的数字输入：输入到一半的 "-"、"0." 保持可编辑，直到能解析为止。 */
export function NumberInput({ value, onChange, step = 1, min, max, label }: { value: number; onChange: (v: number) => void; step?: number; min?: number | null; max?: number | null; label: string }) {
  const [text, setText] = useState(String(value))
  const [focused, setFocused] = useState(false)
  useEffect(() => { if (!focused) setText(String(value)) }, [value, focused])
  const clamp = (v: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, v))
  return (
    <input className="cv-num" inputMode="decimal" aria-label={label} value={text} onFocus={() => setFocused(true)}
      onBlur={() => { setFocused(false); setText(String(value)) }}
      onChange={e => { setText(e.target.value); const v = Number(e.target.value); if (e.target.value.trim() !== '' && Number.isFinite(v)) onChange(clamp(v)) }}
      onKeyDown={e => {
        if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
        e.preventDefault()
        const next = clamp(Math.round((value + (e.key === 'ArrowUp' ? 1 : -1) * step * (e.shiftKey ? 10 : 1)) * 1e6) / 1e6)
        setText(String(next)); onChange(next)
      }} />
  )
}

const optional = (text: string) => text.trim() === '' || !Number.isFinite(Number(text)) ? null : Number(text)

function ItemRow({ item, before, source, set, remove }: { item: CanvasItem; before?: CanvasItem; source?: CanvasEditSource; set: (patch: Partial<CanvasItem>) => void; remove: () => void }) {
  const [open, setOpen] = useState(false)
  const dirty = !before || before.value !== item.value
  const ranged = item.kind === 'number' && item.min != null && item.max != null && item.max > item.min
  const visibleSource = dirty ? source ?? 'user' : undefined
  const semantic = !item.binding ? inferItemSemantics(item.label) : null
  return (
    <div className={'cv-item' + (dirty ? ' dirty' : '') + (visibleSource ? ` ${visibleSource}` : '')} data-item={item.id} data-edit-source={visibleSource}>
      <div className="cv-item-row">
        <i className="cv-item-mark" title={!before ? '新数值，尚未进入游戏' : dirty ? `已修改（原值 ${String(before.value)}），待同步` : '与游戏一致'} />
        <input className="cv-item-label" aria-label="数值名称" value={item.label} maxLength={60} onChange={e => {
          const { item: next } = applyInferredSemantics(item, e.target.value)
          set(next)
        }} />
        {semantic && <small className="cv-semantic-badge" title={`已根据字段名自动识别为「${semantic.badge}」`}>{semantic.badge}</small>}
        {visibleSource && <small className={'cv-edit-badge ' + visibleSource}>{visibleSource === 'ai' ? 'AI' : '你'}</small>}
        {item.kind === 'number' ? (
          <NumberInput label={item.label} value={item.value as number} step={item.step ?? 1} min={item.min} max={item.max} onChange={value => set({ value })} />
        ) : item.kind === 'boolean' ? (
          <button type="button" role="switch" aria-checked={item.value === true} aria-label={item.label} className={'cv-switch' + (item.value ? ' on' : '')}
            onClick={() => set({ value: !item.value })}><i /></button>
        ) : (
          <input className="cv-text" aria-label={item.label} value={String(item.value)} maxLength={500} onChange={e => set({ value: e.target.value })} />
        )}
        {item.unit && <em className="cv-unit">{item.unit}</em>}
        {item.binding
          ? <span className="cv-bound" title={`直接写入 ${item.binding.file}：${bindingText(item.binding)}`}><Link2 size={12} /></span>
          : <span className="cv-bound none" title="未关联源码，同步时交给专家修改" />}
        <button type="button" className="cv-item-btn" aria-label="数值设置" aria-expanded={open} onClick={() => setOpen(!open)}><Settings2 size={12} /></button>
      </div>
      {ranged && <input type="range" className="cv-range" aria-label={`${item.label}滑块`} min={item.min!} max={item.max!} step={item.step ?? (item.max! - item.min!) / 100}
        value={item.value as number} onChange={e => set({ value: Number(e.target.value) })} />}
      {open && (
        <div className="cv-item-more">
          <label>类型<select value={item.kind} disabled={!!item.binding} onChange={e => {
            const kind = e.target.value as CanvasItem['kind']
            set({ kind, value: kind === 'number' ? Number(item.value) || 0 : kind === 'boolean' ? !!item.value : String(item.value) })
          }}><option value="number">数字</option><option value="boolean">开关</option><option value="text">文字</option></select></label>
          <label>单位<input value={item.unit ?? ''} maxLength={12} onChange={e => set({ unit: e.target.value })} /></label>
          <label>属性用途<select aria-label="属性用途" value={item.runtime == null ? 'auto' : String(item.runtime)} onChange={e => set({
            runtime: e.target.value === 'auto' ? undefined : e.target.value === 'true', persist: e.target.value === 'true' && item.persist || undefined,
          })}><option value="auto">自动（沿用规则）</option><option value="false">静态配置</option><option value="true">局内状态</option></select></label>
          {item.runtime && <label>写入存档<input type="checkbox" checked={!!item.persist} onChange={e => set({ persist: e.target.checked || undefined })} /></label>}
          {item.kind === 'number' && <>
            <label>最小<input inputMode="decimal" defaultValue={item.min ?? ''} onBlur={e => set({ min: optional(e.target.value) })} /></label>
            <label>最大<input inputMode="decimal" defaultValue={item.max ?? ''} onBlur={e => set({ max: optional(e.target.value) })} /></label>
            <label>步长<input inputMode="decimal" defaultValue={item.step ?? ''} onBlur={e => { const v = optional(e.target.value); set({ step: v && v > 0 ? v : null }) }} /></label>
          </>}
          <label className="wide">说明<input value={item.hint ?? ''} maxLength={200} placeholder="给 AI 的提示，例如：越大越难" onChange={e => set({ hint: e.target.value })} /></label>
          {item.binding && <p className="cv-hint">源码位置：{item.binding.file} · <code>{bindingText(item.binding)}</code>
            <button type="button" onClick={() => set({ binding: null })}>解除关联</button></p>}
          <button type="button" className="cv-item-remove" onClick={remove}><Trash2 size={12} />删除这一项</button>
        </div>
      )}
    </div>
  )
}

export function Items({ items, before, sources = {}, defaultSource, set }: { items: CanvasItem[]; before?: CanvasItem[]; sources?: Record<string, CanvasEditSource>; defaultSource?: CanvasEditSource; set: (items: CanvasItem[]) => void }) {
  const old = new Map((before ?? []).map(i => [i.id, i]))
  return (
    <div className="cv-items">
      {items.map(item => <ItemRow key={item.id} item={item} before={old.get(item.id)} source={sources[`item:${item.id}`] ?? defaultSource}
        set={patch => set(items.map(i => i.id === item.id ? { ...i, ...patch } : i))} remove={() => set(items.filter(i => i.id !== item.id))} />)}
      {!items.length && <p className="cv-hint">还没有数值。点击下方添加，或用「从游戏读取」自动整理。</p>}
      {items.length < 60 && <button type="button" className="cv-add-item" onClick={() => set([...items, newItem()])}><Plus size={13} />添加数值</button>}
    </div>
  )
}

function Field({ label, children, source }: { label: string; children: ReactNode; source?: CanvasEditSource }) {
  return <label className={'cv-field' + (source ? ' cv-field-dirty' : '')} data-edit-source={source}>
    <span>{label}{source && <small className={'cv-edit-badge ' + source}>{source === 'ai' ? 'AI' : '你'}</small>}</span>{children}
  </label>
}

export type CanvasNodeActions = {
  set: (id: string, data: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) => void
  rename: (id: string, name: string) => void
  remove: (id: string) => void
  toggle: (id: string) => void
  inspect: (id: string) => void
  openMap: (id: string) => void
  retry: (id: string) => void
  makeGame: (id: string, download?: boolean) => Promise<void>
  openPlaytest: (gameId: string) => void
}
type Props = {
  node: CanvasNode
  related?: boolean
  nodes?: CanvasNode[]
  suggestion?: CanvasNode
  execution?: string
  verification?: 'passed' | 'failed' | 'stale' | 'unverified'
  selected: boolean
  dirty: number
  inputLinked: boolean
  outputLinked: boolean
  connection: 'idle' | 'valid' | 'invalid'
  connectionReason?: string
  edgeKind: CanvasEdge['kind']
  detail: 'overview' | 'summary' | 'full'
  proposed: boolean
  editSources?: Record<string, CanvasEditSource>
  /** 画布工作流中该节点的运行状态；普通运行不传。 */
  runState?: string
  productionBusy?: boolean
  actions: CanvasNodeActions
  measure: (el: HTMLElement | null) => void
}

/** 节点可编辑字段：画布卡片与试玩工程台的检查器共用。 */
export function NodeFields({ node, nodes, set, editSources = {} }: { node: CanvasNode; nodes?: CanvasNode[]; set: (data: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) => void; editSources?: Record<string, CanvasEditSource> }) {
  const source = (field: string) => editSources[`field:${field}`] ?? (!node.synced ? editSources['@node'] ?? 'user' : undefined)
  switch (node.type) {
    case 'image': case 'text': case 'video': case 'model3d': case 'audio': return <GenerationNodeContent node={node} />
    case 'playtest': return <PlaytestButton node={node} />
    case 'input': return <InputNode data={node.data} set={actions => set({ actions }, 'actions')} />
    case 'animation': return <Suspense fallback={<p className="cv-hint">正在加载动画…</p>}><AnimationNode node={node} set={set} /></Suspense>
    case 'effect': return <Suspense fallback={<p className="cv-hint">正在加载特效…</p>}><EffectNodeContent node={node} /></Suspense>
    case 'game': return <>
      <Field label="存档时机"><select value={node.data.save_on ?? ''} onChange={e => set({ save_on: (e.target.value || undefined) as CanvasNodeData['game']['save_on'] }, 'save_on')}>
        <option value="">沿用游戏（默认手动）</option><option value="manual">游戏主动保存</option><option value="change">存档属性变化时</option><option value="checkpoint">到达检查点时</option>
      </select></Field>
      <Field label="核心玩法" source={source('summary')}><textarea aria-label="游戏玩法" rows={3} maxLength={2000} value={node.data.summary} placeholder="例如：左右移动飞船，躲避越来越密的流星" onChange={e => set({ summary: e.target.value }, 'summary')} /></Field>
      <Field label="胜负条件" source={source('goal')}><textarea aria-label="胜负条件" rows={2} maxLength={1000} value={node.data.goal} placeholder="例如：被流星击中即失败，坚持越久分数越高" onChange={e => set({ goal: e.target.value }, 'goal')} /></Field>
    </>
    case 'rule': return <>
      <Field label="规则结构" source={source('structure')}><CanvasRuleEditor data={node.data} nodes={nodes} set={patch => set(patch, 'structure')} /></Field>
      {!node.data.structure && <>
      <Field label="当" source={source('when')}><textarea aria-label="触发条件" rows={2} maxLength={600} value={node.data.when} placeholder="触发条件，例如：玩家连续躲过 10 颗流星" onChange={e => set({ when: e.target.value }, 'when')} /></Field>
      <Field label="则" source={source('then')}><textarea aria-label="规则结果" rows={3} maxLength={1200} value={node.data.then} placeholder="结果，例如：进入 5 秒双倍得分" onChange={e => set({ then: e.target.value }, 'then')} /></Field>
      </>}
      <label className={'cv-check' + (source('enabled') ? ' cv-field-dirty' : '')} data-edit-source={source('enabled')}><input type="checkbox" checked={node.data.enabled} onChange={e => set({ enabled: e.target.checked })} />启用这条规则{source('enabled') && <small className={'cv-edit-badge ' + source('enabled')}>{source('enabled') === 'ai' ? 'AI' : '你'}</small>}</label>
    </>
    case 'blockout': return <BlockoutNodeContent node={node} set={set} />
    case 'component': return <Suspense fallback={<p className="cv-hint">正在加载组件…</p>}><ComponentNodeContent node={node} set={set} /></Suspense>
    case 'page': return <Suspense fallback={<p className="cv-hint">正在加载页面…</p>}><PageNodeContent node={node} /></Suspense>
    case 'note': return <textarea className="cv-note-text" rows={4} maxLength={3000} value={node.data.text} placeholder="写点什么…" onChange={e => set({ text: e.target.value }, 'text')} />
    case 'params': return <Items items={node.data.items} before={node.synced?.items} sources={editSources} defaultSource={!node.synced ? editSources['@node'] ?? 'user' : undefined} set={items => set({ items }, 'items')} />
    default: return <>
      <Field label="说明" source={source('description')}><textarea rows={2} maxLength={1500} value={node.data.description} onChange={e => set({ description: e.target.value }, 'description')} /></Field>
      <Items items={node.data.items} before={node.synced?.items} sources={editSources} defaultSource={!node.synced ? editSources['@node'] ?? 'user' : undefined} set={items => set({ items }, 'items')} />
    </>
  }
}

function BlockoutNodeContent({ node, set }: { node: Extract<CanvasNode, { type: 'blockout' }>; set: (data: Partial<CanvasNodeData['blockout']>, key?: string) => void }) {
  const media = useMediaNode(node.id)
  const slots = node.data.scene?.slots ?? []
  const replaced = slots.filter(s => s.replacedWith).length
  return <>
    <Field label="场景描述"><textarea aria-label="白膜场景描述" rows={3} maxLength={2000} value={node.data.prompt} placeholder="描述想要的场景，例如：一间客厅，中间一张餐桌和四把椅子，墙边一个柜子" onChange={e => set({ prompt: e.target.value }, 'prompt')} /></Field>
    {slots.length > 0 && <p className="cv-summary-meta">{slots.length} 个灰盒 · 已替换 {replaced}</p>}
    <button className="cv-open-workbench" onClick={() => media?.openWorkbench(node.id)}><Boxes size={15} /><span>{slots.length ? '打开白膜工作台' : '生成白膜'}</span></button>
  </>
}

const RUN_LABELS: Record<string, string> = {
  queued: '排队中', pending: '等待前置任务', planning: '规划中', awaiting_approval: '待确认', running: '执行中', completed: '已生效', failed: '失败', incomplete: '失败·未完成', cancelled: '已取消', skipped: '已跳过', interrupted: '执行暂停',
}

function MapThumbnail({ map }: { map: CanvasTilemap }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current?.getContext('2d')
    if (ctx) drawTilemap(ctx, map, false)
  }, [map])
  return <canvas className="cv-map-thumbnail" ref={ref} width={map.cols * TILE_PX} height={map.rows * TILE_PX} aria-label="地图缩略图" role="img" />
}

function PlaytestButton({ node }: { node: Extract<CanvasNode, { type: 'playtest' }> }) {
  const media = useMediaNode(node.id)
  return <button type="button" className="cv-open-workbench" onClick={() => media?.openWorkbench(node.id)}>
    <ClipboardCheck size={15} />场景与验收报告
  </button>
}

function NodeSummary({ node }: { node: CanvasNode }) {
  if (node.type === 'input') return <p className="cv-summary-text">{node.data.actions.map(a => a.label).join('、') || '尚未添加输入动作'}</p>
  if (node.type === 'animation') return <p className="cv-summary-text">{node.data.states.map(s => s.name).join('、') || '尚未添加动画状态'} · {node.data.transitions.length} 个转换</p>
  if (node.type === 'playtest') return <PlaytestButton node={node} />
  if (isGenerationNode(node)) return <p className="cv-summary-text">{node.data.prompt || node.data.output_text || '添加提示词，开始创作'}</p>
  if (node.type === 'effect') return <p className="cv-summary-text">{node.data.description || node.data.effect_id}</p>
  if (node.type === 'level' && !node.data.items.length && (node.data.tilemap || node.data.location)) return <>
    {node.data.description && <p className="cv-summary-text">{node.data.description}</p>}
    <p className="cv-summary-meta">{node.data.tilemap
      ? `${node.data.tilemap.cols} × ${node.data.tilemap.rows} 格 · ${node.data.tilemap.stamps.length} 个布景`
      : `地图位置 · ${node.data.location!.x}% / ${node.data.location!.y}%`}</p>
  </>
  if (hasItems(node)) return <>
    {node.type !== 'params' && node.data.description && <p className="cv-summary-text">{node.data.description}</p>}
    {node.data.items.length > 0 && <>
      <dl className="cv-summary-values">{node.data.items.slice(0, 3).map(item => <div key={item.id}><dt>{item.label}</dt><dd>{item.kind === 'boolean' ? item.value ? '开启' : '关闭' : String(item.value)}{item.unit && <small>{item.unit}</small>}</dd></div>)}</dl>
      <p className="cv-summary-meta">{node.data.items.length} 个参数{node.data.items.length > 3 ? ' · 更多参数在详情中编辑' : ''}</p>
    </>}
    {node.type === 'params' && !node.data.items.length && <p className="cv-summary-meta">尚未添加参数</p>}
  </>
  if (node.type === 'rule') return <>{node.data.recipe && <p className="cv-summary-text"><b>配方</b>{recipeText(node.data.recipe)}</p>}<p className="cv-summary-text"><b>当</b>{node.data.when || '待补充触发条件'}</p><p className="cv-summary-text"><b>则</b>{node.data.then || '待补充规则结果'}</p>{!node.data.enabled && <p className="cv-summary-meta">规则已停用</p>}</>
  if (node.type === 'game') return <><p className="cv-summary-text">{node.data.summary || '待补充核心玩法'}</p><p className="cv-summary-text"><b>目标</b>{node.data.goal || '待补充胜负条件'}</p></>
  if (node.type === 'blockout') {
    const slots = node.data.scene?.slots ?? []
    const replaced = slots.filter(s => s.replacedWith).length
    return <>
      <p className="cv-summary-text">{node.data.prompt || '描述场景，AI 搭出白膜后逐个替换'}</p>
      <p className="cv-summary-meta">{slots.length ? `${slots.length} 个灰盒 · 已替换 ${replaced}` : '尚未生成白膜'}</p>
    </>
  }
  if (node.type === 'component') return <Suspense fallback={<p className="cv-hint">正在加载组件…</p>}><ComponentNodeContent node={node} /></Suspense>
  if (node.type === 'page') return <Suspense fallback={<p className="cv-hint">正在加载页面…</p>}><PageNodeContent node={node} /></Suspense>
  return <p className="cv-summary-text">{node.data.text || '记录设计想法'}</p>
}

export const NodeCard = memo(function NodeCard({ node, related, nodes, suggestion, execution, verification, selected, dirty, inputLinked, outputLinked, connection, connectionReason, edgeKind, detail, proposed, editSources, runState, productionBusy, actions, measure }: Props) {
  const generation = isGenerationNode(node)
  const media = useMediaNode(generation || node.type === 'blockout' || node.type === 'page' ? node.id : null)
  const job = generation ? media?.job : undefined
  const stale = generation && media?.provenance?.stale
  const set = (patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) => actions.set(node.id, patch, key)
  const rename = (name: string) => actions.rename(node.id, name)
  const remove = () => actions.remove(node.id), toggle = () => actions.toggle(node.id), inspect = () => actions.inspect(node.id), retry = () => actions.retry(node.id)
  const spec = NODE_SPECS[node.type]
  const mapAction = node.type === 'level' ? (node.data.tilemap ? '编辑地图' : '编辑地点') : undefined
  const ports = nodePorts(node.type, edgeKind)
  const Icon = NODE_ICONS[node.type]
  const [editing, setEditing] = useState(false)
  const [starting, setStarting] = useState(false), [gameError, setGameError] = useState('')
  const makeGame = async (download = false) => {
    if (starting || productionBusy) return
    setStarting(true); setGameError('')
    try { await actions.makeGame(node.id, download) }
    catch (e) { setGameError(errMsg(e)) }
    finally { setStarting(false) }
  }
  const status = generation ? { cls: generationBusy(job) || media?.workflowId ? 'run-running' : stale ? 'dirty' : node.data.asset_id || node.data.output_text ? 'run-completed' : 'new', text: generationBusy(job) ? GENERATION_STATUS[job!.status] : media?.workflowId ? '等待工作流' : stale ? '结果待更新' : node.data.asset_id || node.data.output_text ? '已有结果' : '待创作' }
    : node.type === 'note' || node.type === 'playtest' ? null : !node.synced ? { cls: 'new', text: '待同步·新增' } : dirty ? { cls: 'dirty', text: `${dirty} 处待同步` } : null
  const run = runState ? { cls: `run-${runState}`, text: RUN_LABELS[runState] ?? runState } : null
  const badge = runState === 'completed' && status ? status
    : run && status ? { cls: run.cls, text: `${run.text} · ${status.text}` }
      : run ?? status ?? (node.type !== 'note' && node.type !== 'playtest' ? { cls: 'run-completed', text: '已生效' } : null)
  const body = node.type === 'effect' && !node.collapsed ? <Suspense fallback={<p className="cv-hint">正在加载特效…</p>}><EffectNodeContent node={node} overview={detail === 'overview'} active={selected} /></Suspense>
    : generation && !node.collapsed ? <GenerationNodeContent node={node} overview={detail === 'overview'} /> : node.collapsed || detail === 'overview'
    ? <p className="cv-collapsed">{hasItems(node) ? `${node.data.items.length} 个数值` : node.collapsed ? '已折叠' : spec.label}</p>
    : detail === 'full' || node.type === 'game' ? <NodeFields node={node} nodes={nodes} set={set} editSources={editSources} /> : <NodeSummary node={node} />
  return (
    <div ref={measure} className={`cv-node cv-${node.type} cv-detail-${detail}${generation ? ' cv-generation-node' : ''}${related ? ' path-related' : ''}${selected ? ' selected' : ''}${proposed ? ' proposed' : ''}${runState === 'running' || generationBusy(job) ? ' executing' : ''}${connection === 'valid' ? ' connection-valid' : connection === 'invalid' ? ' connection-invalid' : ''}`} data-node={node.id}
      title={connection !== 'idle' ? connectionReason || '松开以连接此节点' : undefined}
      style={{ left: node.x, top: node.y, width: spec.width }}>
      <div className="cv-node-head" data-node-drag={node.id} onDoubleClick={() => setEditing(true)}>
        <button type="button" className="cv-node-toggle" aria-label={node.collapsed ? '展开' : '折叠'} onPointerDown={e => e.stopPropagation()} onClick={toggle}>
          {node.collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
        </button>
        <span className="cv-node-icon"><Icon size={14} /></span>
        {editing
          ? <input className="cv-rename" autoFocus defaultValue={node.name} maxLength={40} onPointerDown={e => e.stopPropagation()}
              onBlur={e => { rename(e.target.value.trim() || node.name); setEditing(false) }}
              onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') setEditing(false) }} />
          : <strong title="双击重命名">{node.name}</strong>}
        {badge && <small className={`cv-status ${badge.cls}`}>{badge.text}</small>}
        {!badge && node.type !== 'note' && <small className="cv-type">{spec.label}</small>}
        {(runState === 'failed' || runState === 'incomplete') && (
          <button type="button" className="cv-node-retry" title="只重跑这个节点" onPointerDown={event => event.stopPropagation()} onClick={retry}>重跑</button>
        )}
        <button type="button" className="cv-node-close" aria-label={`删除${node.name}`} onPointerDown={e => e.stopPropagation()} onClick={remove}><X size={13} /></button>
      </div>
      {(hasPorts(node.type) || ports.input || ports.output) && (
        <div className="cv-ports">
          {!ports.input && !ports.output && <span className="cv-port-in">仅用于玩法关系</span>}
          {ports.input && <span className={'cv-port-in' + (connection === 'valid' ? ' can-drop' : '')} data-port-in={node.id}>
            <i className={'cv-dot' + (inputLinked ? ' filled' : '')} />{generation ? '参考输入' : node.type === 'playtest' ? '待验收游戏' : edgeKind === 'dependency' ? '前置任务' : node.type === 'game' ? '素材与规则' : '基于'}</span>}
          {ports.output && <span className="cv-port-out" data-port-out={node.id}>{node.type === 'game' ? '试玩验收' : generation ? '结果输出' : edgeKind === 'dependency' ? '后续任务' : node.type === 'rule' ? '影响' : '用于'}
            <i className={'cv-dot' + (outputLinked ? ' filled' : '')} /></span>}
        </div>
      )}
      <div className="cv-node-body">
        {!node.collapsed && detail !== 'overview' && node.type === 'level' && node.data.tilemap && <MapThumbnail map={node.data.tilemap} />}
        {body}
      </div>
      {suggestion && <div className="cv-proposal-delta"><b>AI 建议 · 未采纳</b>{suggestion.name !== node.name && <strong>{node.name} → {suggestion.name}</strong>}<NodeSummary node={suggestion} /></div>}
      {detail !== 'overview' && execution && <p className="cv-node-execution" title={execution}>{execution}</p>}
      {verification && <button className={`cv-node-verification ${verification}`} onPointerDown={e => e.stopPropagation()} onClick={inspect}>{{ passed:'当前版本试玩通过', failed:'试玩发现问题', stale:'试玩证据已过期', unverified:'当前版本未验证' }[verification]}</button>}
      {(detail !== 'overview' || mapAction) && <div className="cv-node-summary-foot"><span>{node.exec?.group || spec.label}</span>
        {mapAction && <button className="cv-map-edit" type="button" onPointerDown={e => e.stopPropagation()} onClick={() => actions.openMap(node.id)}>{mapAction}</button>}
        {node.type === 'page' && <button className="cv-map-edit" type="button" onPointerDown={e => e.stopPropagation()} onClick={() => media?.openWorkbench(node.id)}>拼装编辑器</button>}
        {node.type === 'blockout' && detail !== 'full' && <button className="cv-map-edit" type="button" onPointerDown={e => e.stopPropagation()} onClick={() => media?.openWorkbench(node.id)}>{node.data.scene?.slots.length ? '打开工作台' : '生成白膜'}</button>}
        {detail !== 'overview' && <button type="button" onPointerDown={e => e.stopPropagation()} onClick={inspect}>编辑详情</button>}</div>}
      {node.type === 'game' && !node.collapsed && detail !== 'overview' && <div className="cv-game-production">
        <p className="cv-node-foot"><Flag size={12} />将素材和规则连入此节点后开始制作</p>
        <button type="button" className="cv-generate-button cv-game-start" aria-label="从此游戏节点开始制作"
          disabled={starting || productionBusy || node.data.summary.trim().length < 2} onPointerDown={e => e.stopPropagation()} onClick={() => void makeGame()}>
          {starting ? <LoaderCircle size={14} className="spin" /> : <Gamepad2 size={14} />}{starting ? '正在提交…' : productionBusy ? '制作任务进行中' : '开始制作'}</button>
        <button type="button" className="btn cv-design-download" disabled={starting || productionBusy || node.data.summary.trim().length < 2} onPointerDown={e=>e.stopPropagation()} onClick={()=>void makeGame(true)}>导出设计包</button>
        <button type="button" className="btn cv-game-playtest" onPointerDown={e => e.stopPropagation()} onClick={() => actions.openPlaytest(node.id)}><ClipboardCheck size={14} />试玩验收</button>
        {gameError && <p className="cv-generation-error" role="alert">{gameError}</p>}
      </div>}
    </div>
  )
})
