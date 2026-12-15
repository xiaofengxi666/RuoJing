import { useEffect, useRef, useState } from 'react'
import { LayoutTemplate, LoaderCircle, RotateCcw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { fieldBinding, resolveReference, ruleBinding } from '../../canvas-rules'
import { effectPlayerParams, initialComponentParams } from '../../game-components'
import { layoutOf, overriddenCount, paramValue, parseJsonParam } from '../../page-assembly'
import type { Asset, CanvasNode, CanvasNodeData, ComponentParam, ComponentParamValues, InstalledGameComponent } from '../../types'
import { NumberInput } from './CanvasNodes'
import { useMedia, useMediaNode } from './useCanvasMedia'
import './component-node.css'

// ---- installed components, shared by every node of a project ---------------------------------------
const INSTALLED_TTL = 30_000
const installed = new Map<string, { at: number; promise: Promise<InstalledGameComponent[]> }>()

export function loadInstalledComponents(pid: string, fresh = false) {
  const cached = installed.get(pid)
  if (!fresh && cached && Date.now() - cached.at < INSTALLED_TTL) return cached.promise
  const promise = api.projectGameComponents(pid)
  installed.set(pid, { at: Date.now(), promise })
  promise.catch(() => { if (installed.get(pid)?.promise === promise) installed.delete(pid) })
  return promise
}

export function useInstalledComponents(pid: string | null | undefined, fresh = false) {
  const [state, setState] = useState<{ items: InstalledGameComponent[]; error: string; loading: boolean }>({ items: [], error: '', loading: !!pid })
  useEffect(() => {
    if (!pid) return
    let alive = true
    setState(old => ({ ...old, loading: true }))
    loadInstalledComponents(pid, fresh)
      .then(items => { if (alive) setState({ items, error: '', loading: false }) })
      .catch(e => { if (alive) setState({ items: [], error: '组件列表读取失败：' + errMsg(e), loading: false }) })
    return () => { alive = false }
  }, [pid, fresh])
  return state
}

// ---- live previews on the isolated preview origin ------------------------------------------------
const PREVIEW_TTL = 50 * 60_000
const previews = new Map<string, { url: string; at: number }>()

/** Debounced preview grant; identical requests reuse the granted URL while it is still valid. */
export function usePreviewUrl(key: string | null, request: (signal: AbortSignal) => Promise<{ url: string }>, delay = 350) {
  const [state, setState] = useState<{ url: string; error: string; loading: boolean }>({ url: '', error: '', loading: false })
  const latest = useRef(request)
  latest.current = request
  useEffect(() => {
    if (!key) { setState({ url: '', error: '', loading: false }); return }
    const cached = previews.get(key)
    if (cached && Date.now() - cached.at < PREVIEW_TTL) { setState({ url: cached.url, error: '', loading: false }); return }
    const controller = new AbortController()
    setState(old => ({ ...old, error: '', loading: true }))
    const timer = window.setTimeout(() => {
      latest.current(controller.signal).then(result => {
        if (previews.size > 200) previews.delete(previews.keys().next().value!)
        if (controller.signal.aborted) return
        previews.set(key, { url: result.url, at: Date.now() })
        setState({ url: result.url, error: '', loading: false })
      }).catch(e => { if (!controller.signal.aborted) setState(old => ({ ...old, error: errMsg(e), loading: false })) })
    }, delay)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [key, delay])
  return state
}

/** An iframe rendered at the design size and scaled down to fit its container. */
export function ScaledFrame({ url, width, height, maxHeight, title, interactive = false, loading, error }: {
  url: string; width: number; height: number; maxHeight: number; title: string; interactive?: boolean; loading?: boolean; error?: string
}) {
  const box = useRef<HTMLDivElement>(null)
  const [available, setAvailable] = useState(0)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const observer = new ResizeObserver(() => setAvailable(el.clientWidth))
    observer.observe(el)
    setAvailable(el.clientWidth)
    return () => observer.disconnect()
  }, [])
  const scale = available ? Math.min(available / width, maxHeight / height) : 0
  return <div ref={box} className="cp-frame-box">
    <div className="cp-frame" style={{ width: width * scale || '100%', height: height * scale || Math.min(maxHeight, 160) }}>
      {url && scale > 0 && <iframe src={url} title={title} tabIndex={interactive ? 0 : -1}
        sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"
        style={{ width, height, transform: `scale(${scale})`, pointerEvents: interactive ? 'auto' : 'none' }} />}
      {(loading || error || !url) && <div className={'cp-frame-state' + (error ? ' error' : '')} role="status">
        {error ? error : <><LoaderCircle size={14} className="spin" />正在准备预览…</>}</div>}
    </div>
  </div>
}

/** Render initial field values directly from the open document, including unsaved edits. */
export function previewParams(params: ComponentParamValues, nodes: CanvasNode[]) {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => !ruleBinding(v)).map(([key, v]) => {
    const ref = fieldBinding(v)
    return [key, ref ? resolveReference(nodes, ref)?.item?.value ?? v : v]
  }))
}
export function previewLayout(data: CanvasNodeData['page'], nodes: CanvasNode[]) {
  return { ...layoutOf(data), slots: data.slots.map(slot => ({ ...slot, params: previewParams(slot.params, nodes) })) }
}

export function ComponentPreview({ pid, component, params, width, height, maxHeight, interactive }: {
  pid: string; component: InstalledGameComponent; params: ComponentParamValues; width?: number; height?: number; maxHeight: number; interactive?: boolean
}) {
  const w = Math.round(width ?? component.preview?.width ?? 375), h = Math.round(height ?? component.preview?.height ?? 667)
  params = previewParams(params, useMedia()?.doc.nodes ?? [])
  const key = `c:${pid}:${component.id}@${component.version}:${w}x${h}:${JSON.stringify(params)}`
  const sized = width !== undefined || height !== undefined
  const state = usePreviewUrl(key, signal => api.previewGameComponent(pid, component.id, params, signal, sized ? { width: w, height: h } : undefined))
  return <ScaledFrame {...state} width={w} height={h} maxHeight={maxHeight} title={`${component.name} 预览`} interactive={interactive} />
}

// ---- parameter editor ----------------------------------------------------------------------------
function JsonParam({ param, value, set }: { param: ComponentParam; value: unknown; set: (value: unknown) => void }) {
  const shown = value === null || value === undefined ? '' : JSON.stringify(value, null, 1)
  const [text, setText] = useState(shown), [error, setError] = useState('')
  const [focused, setFocused] = useState(false)
  useEffect(() => { if (!focused) { setText(shown); setError('') } }, [shown, focused])
  return <>
    <textarea aria-label={param.label} rows={Math.min(6, Math.max(2, shown.split('\n').length))} value={text} spellCheck={false}
      className="cp-json" onFocus={() => setFocused(true)} onChange={e => setText(e.target.value)}
      onBlur={() => {
        setFocused(false)
        const parsed = parseJsonParam(text)
        if ('error' in parsed) { setError(parsed.error); return }
        if (JSON.stringify(parsed.value) !== JSON.stringify(value ?? null)) set(parsed.value)
      }} />
    {error && <small className="cp-param-error" role="alert">{error}</small>}
  </>
}

function ParamInput({ param, value, assets, set }: { param: ComponentParam; value: unknown; assets: Asset[] | null; set: (value: unknown) => void }) {
  switch (param.kind) {
    case 'number': return <NumberInput label={param.label} value={typeof value === 'number' ? value : 0} min={param.min} max={param.max} onChange={set} />
    case 'boolean': return <button type="button" role="switch" aria-checked={value === true} aria-label={param.label}
      className={'cv-switch' + (value === true ? ' on' : '')} onClick={() => set(value !== true)}><i /></button>
    case 'color': return <span className="cp-color">
      <input type="color" aria-label={param.label} value={typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value) ? value : '#000000'} onChange={e => set(e.target.value)} />
      <code>{typeof value === 'string' ? value : '未设置'}</code></span>
    case 'image': {
      const images = (assets ?? []).filter(asset => asset.kind === 'image')
      const id = typeof value === 'string' ? value : ''
      return <select aria-label={param.label} value={id} onChange={e => set(e.target.value || null)}>
        <option value="">不使用图片</option>
        {id && !images.some(asset => asset.id === id) && <option value={id}>{id}</option>}
        {images.map(asset => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
      </select>
    }
    case 'json': return <JsonParam param={param} value={value} set={set} />
    default: return <input aria-label={param.label} value={typeof value === 'string' ? value : ''} maxLength={400} onChange={e => set(e.target.value)} />
  }
}

/** Edit a component's mount parameters; only overridden keys are stored, the rest follow the component's defaults. */
export function ComponentParams({ component, values, set }: { component: InstalledGameComponent; values: ComponentParamValues; set: (values: ComponentParamValues) => void }) {
  const media = useMedia()
  const params = component.preview?.params ?? []
  const nodes = media?.doc.nodes ?? []
  const callbacks = [...new Set([...component.interfaces.flatMap(line => line.match(/\bon[A-Z]\w{0,36}\b/g) ?? []), ...Object.keys(values).filter(k => ruleBinding(values[k]))])]
  const rules = nodes.filter(n => n.type === 'rule' && n.data.structure)
  const change = (key: string, value: unknown) => {
    const next = { ...values }
    if (value == null) delete next[key]
    else next[key] = value
    if (component.id === 'effect-player' && key === 'image') {
      const asset = media?.assets?.find(item => item.id === value)
      delete next.sheet
      Object.assign(next, effectPlayerParams(asset))
    }
    set(next)
  }
  if (!params.length && !callbacks.length) return <p className="cv-hint">此组件没有可配置参数。</p>
  return <div className="cp-params">
    {params.map(param => {
      const overridden = Object.hasOwn(values, param.key)
      const ref = fieldBinding(values[param.key]), chosen = ref ? ref.node_id + '/' + ref.item_id : ''
      const fields = nodes.flatMap(n => 'items' in n.data ? n.data.items.filter(i => i.kind === param.kind).map(i => ({ key: n.id + '/' + i.id, ref: { node_id: n.id, item_id: i.id }, label: n.name + ' / ' + i.label })) : [])
      return <div className={'cp-param' + (param.kind === 'json' ? ' wide' : '') + (overridden ? ' overridden' : '')} key={param.key}>
        <span className="cp-param-label" title={param.hint || param.key}>{param.label}
          {overridden && <button type="button" aria-label={`恢复${param.label}默认值`} title="恢复默认值" onClick={() => change(param.key, null)}><RotateCcw size={11} /></button>}
        </span>
        {['number', 'boolean', 'text'].includes(param.kind) && (fields.length > 0 || ref) && <select aria-label={param.label + ' 数据来源'} value={chosen} onChange={e => {
          const selected = fields.find(f => f.key === e.target.value)
          change(param.key, selected ? { $ref: selected.ref } : null)
        }}><option value="">固定值</option>{ref && !fields.some(f => f.key === chosen) && <option value={chosen}>引用缺失或类型已改变</option>}{fields.map(f => <option key={f.key} value={f.key}>{f.label}</option>)}</select>}
        {!ref && <ParamInput param={param} value={paramValue(param, values)} assets={media?.assets ?? null} set={value => change(param.key, value)} />}
        {param.hint && param.kind === 'json' && <small className="cv-hint">{param.hint}</small>}
      </div>
    })}
    {callbacks.map(key => <label className="cp-param" key={key}>{key}<select aria-label={key + ' 回调规则'} value={ruleBinding(values[key]) ?? ''} onChange={e => change(key, e.target.value ? { $rule: e.target.value } : null)}>
      <option value="">选择回调规则</option>{ruleBinding(values[key]) && !rules.some(n => n.id === ruleBinding(values[key])) && <option value={ruleBinding(values[key])}>规则已移除</option>}{rules.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
    </select></label>)}
  </div>
}

// ---- canvas node bodies --------------------------------------------------------------------------
type ComponentNodeProps = { node: Extract<CanvasNode, { type: 'component' }>; set?: (patch: Partial<CanvasNodeData['component']>, key?: string) => void }

export function ComponentNodeContent({ node, set }: ComponentNodeProps) {
  const media = useMediaNode(node.id)
  const { items, error, loading } = useInstalledComponents(media?.pid)
  const component = items.find(item => item.id === node.data.component_id)
  const choices = items.filter(item => item.preview)
  if (!media) return <p className="cv-hint">组件 {node.data.component_id || '未选择'}</p>
  return <>
    {set && <label className="cv-field"><span>组件</span>
      <select aria-label="选择组件" value={node.data.component_id} onChange={e => {
        const selected = choices.find(item => item.id === e.target.value)
        set({ component_id: e.target.value, params: initialComponentParams(selected, media.store.getSnapshot().assets ?? []) }, 'component_id')
      }}>
        <option value="">选择已安装的 UI 组件</option>
        {node.data.component_id && !component && <option value={node.data.component_id}>{node.data.component_id}（未安装）</option>}
        {choices.map(item => <option key={item.id} value={item.id}>{item.name} · v{item.version}</option>)}
      </select></label>}
    {error && <p className="cv-generation-error" role="alert">{error}</p>}
    {!component ? <p className="cv-hint">{loading ? '正在读取组件…' : node.data.component_id ? '项目中没有安装此组件，请到「游戏组件」页安装。' : choices.length ? '选择一个组件，画布上会显示它的实时预览。' : '项目里还没有带预览的 UI 组件，请到「游戏组件」页安装或更新。'}</p>
      : !component.preview ? <p className="cv-hint">v{component.version} 没有预览定义，请到「游戏组件」页更新到最新版本。</p>
        : <>
          <ComponentPreview pid={media.pid} component={component} params={node.data.params} maxHeight={set ? 340 : 240} />
          {set ? <ComponentParams component={component} values={node.data.params} set={params => set({ params }, 'params')} />
            : <p className="cv-summary-meta">{component.preview.width}×{component.preview.height} · {component.preview.params?.length ?? 0} 个参数{overriddenCount(component, node.data.params) ? ` · 已调整 ${overriddenCount(component, node.data.params)} 项` : ''}</p>}
        </>}
  </>
}

export function PageNodeContent({ node }: { node: Extract<CanvasNode, { type: 'page' }> }) {
  const media = useMedia()
  const { screen, slots } = node.data
  const layout = previewLayout(node.data, media?.doc.nodes ?? [])
  const key = media && slots.length ? `p:${media.pid}:${JSON.stringify(layout)}` : null
  const state = usePreviewUrl(key, signal => api.previewPage(media!.pid, layout, signal), 600)
  return <>
    {slots.length ? <ScaledFrame {...state} width={screen.width} height={screen.height} maxHeight={260} title={`${node.name} 页面预览`} />
      : <div className="cp-page-empty" style={{ aspectRatio: `${screen.width} / ${screen.height}` }}><LayoutTemplate size={18} /><span>还没有摆放组件</span></div>}
    <p className="cv-summary-meta">{screen.width}×{screen.height} · {slots.length} 个组件{node.data.exported ? ` · 已生成 ${node.data.exported.path}` : ' · 尚未生成布局代码'}</p>
    <button className="cv-open-workbench" onPointerDown={e => e.stopPropagation()} onClick={() => media?.openWorkbench(node.id)}><LayoutTemplate size={15} /><span>打开页面拼装编辑器</span></button>
  </>
}
