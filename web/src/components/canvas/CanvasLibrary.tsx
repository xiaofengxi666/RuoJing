import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { applyTemplateParameters, canvasStatus, parameterKey, templateParameters, type TemplateParameter, type CanvasFilter, type CanvasTemplate } from '../../canvas-workbench'
import { hasItems, newId } from '../../canvas'
import { dialogueTemplate, dialogueTemplateName } from '../../canvas-dialogue'
import { resolveReference } from '../../canvas-rules'
import { availablePluginTemplates, pluginTemplateDoc } from '../../canvas-plugin-templates'
import { componentReferenceNode, hasComponentReference } from '../../game-components'
import { useMedia } from './useCanvasMedia'
import type { CanvasDoc, CanvasNode, InstalledGameComponent, Plugin, Skill } from '../../types'
import Modal from '../shared/Modal'

const KEY = 'ruojing.canvasTemplates.v1'
const SEARCH_PAGE_SIZE = 60
function readTemplates(): CanvasTemplate[] {
  try { const data = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(data) ? data.filter(t => typeof t.id === 'string' && typeof t.name === 'string' && t.doc?.version === 1).slice(0, 20) : [] } catch { return [] }
}
export function useCanvasTemplates() {
  const [templates, setTemplates] = useState(readTemplates)
  useEffect(() => {
    const reload = (e: StorageEvent) => { if (!e.key || e.key === KEY) setTemplates(readTemplates()) }
    window.addEventListener('storage', reload)
    return () => window.removeEventListener('storage', reload)
  }, [])
  function write(next: CanvasTemplate[]) {
    localStorage.setItem(KEY, JSON.stringify(next))
    setTemplates(next)
  }
  return { templates, write }
}
export function downloadCanvas(doc: CanvasDoc, name: string, kind = 'canvas', parameters?: TemplateParameter[]) {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ format: 'ruojing-canvas', version: 1, name, kind, doc, parameters }, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a'); link.href = url; link.download = `${name.replace(/[<>:"/\\|?*]/g, '_')}.json`; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
type Props = { pid: string; doc: CanvasDoc; selection: Set<string>; query: string; filter: CanvasFilter; matches: CanvasNode[]; runs: Record<string, string>
  templateStore: ReturnType<typeof useCanvasTemplates>
  setQuery: (s: string) => void; setFilter: (s: CanvasFilter) => void; locate: (id: string) => void
  group: (name: string) => void; enter: (name: string) => void; collapse: (name: string, collapsed: boolean) => void; insert: (doc: CanvasDoc) => void }
export default function CanvasLibrary(p: Props) {
  const { templates, write } = p.templateStore
  const media = useMedia()
  const [name, setName] = useState(''), [groupName, setGroupName] = useState('')
  const [error, setError] = useState(''), [incoming, setIncoming] = useState<{ name: string; doc: CanvasDoc; parameters: TemplateParameter[] } | null>(null), [busy, setBusy] = useState(false)
  const [exposed, setExposed] = useState<Set<string>>(new Set()), [values, setValues] = useState<Record<string, string>>({})
  const [searchLimit, setSearchLimit] = useState(SEARCH_PAGE_SIZE)
  const [plugins, setPlugins] = useState<Plugin[]>([]), [loadingPlugins, setLoadingPlugins] = useState(false)
  const [gameComponents, setGameComponents] = useState<InstalledGameComponent[]>([]), [componentError, setComponentError] = useState('')
  const [skills, setSkills] = useState<Skill[]>([])
  const [pluginError, setPluginError] = useState('')
  const loadPlugins = useCallback(async () => {
    setLoadingPlugins(true); setPluginError('')
    try { const [items, library] = await Promise.all([api.plugins(), api.skills(p.pid)]); setPlugins(items); setSkills(library) }
    catch (failure) { setPluginError(errMsg(failure)) } finally { setLoadingPlugins(false) }
  }, [p.pid])
  useEffect(() => { void loadPlugins() }, [loadPlugins])
  useEffect(() => {
    let live = true
    api.projectGameComponents(p.pid).then(items => { if (live) setGameComponents(items) })
      .catch(failure => { if (live) setComponentError(errMsg(failure)) })
    return () => { live = false }
  }, [p.pid])
  const pluginTemplates = availablePluginTemplates(plugins, skills)
  const file = useRef<HTMLInputElement>(null)
  const chosen: CanvasDoc = { version: 1, nodes: p.doc.nodes.filter(n => p.selection.has(n.id)), edges: p.doc.edges.filter(e => p.selection.has(e.from) && p.selection.has(e.to)), removed: [], viewport: null }
  const groups = [...new Set(p.doc.nodes.map(n => n.layout_group).filter((s): s is string => !!s))]
  const candidates = chosen.nodes.flatMap(n => hasItems(n) ? n.data.items.map(i => ({ label: `${n.name} / ${i.label}`.slice(0,100), ref: { node_id: n.id, item_id: i.id } })) : [])
  const parameters = candidates.filter(p => exposed.has(parameterKey(p)))
  function persist(next: CanvasTemplate[]) {
    try { write(next); setError('') } catch { setError('本机模板空间不足，请导出模板文件备份') }
  }
  async function prepare(raw: unknown, label: string, parameters?: unknown) {
    setBusy(true); setError('')
    try { const result = await api.validateCanvas(p.pid, raw); setValues({}); setIncoming({ name: label, doc: result.doc, parameters: templateParameters(result.doc, parameters) }) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <div className="cv-workbench cv-library">
    <section><h3>搜索与筛选</h3><input aria-label="搜索画布节点" placeholder="节点名称、内容、分组…" value={p.query} onChange={e => { setSearchLimit(SEARCH_PAGE_SIZE); p.setQuery(e.target.value) }} />
      <select aria-label="节点状态筛选" value={p.filter} onChange={e => { setSearchLimit(SEARCH_PAGE_SIZE); p.setFilter(e.target.value as CanvasFilter) }}>{Object.entries({all:'全部状态',pending:'待同步',running:'执行中 / 暂停',failed:'执行失败',applied:'已生效'}).map(([key,value]) => <option value={key} key={key}>{value}</option>)}</select>
      <p className="cv-hint">{p.matches.length} / {p.doc.nodes.length} 个节点 · 筛选只改变显示。{p.matches.length > searchLimit ? ` 已列出 ${searchLimit} 个。` : ''}</p>
      <div className="cv-search-results">{p.matches.slice(0, searchLimit).map(n => <button key={n.id} onClick={() => p.locate(n.id)}><strong>{n.name}</strong><small>{{pending:'待同步',running:'执行中',failed:'失败',applied:'已生效'}[canvasStatus(n,p.runs[n.id])]}</small></button>)}</div>
      {p.matches.length > searchLimit && <button className="btn" onClick={() => setSearchLimit(limit => limit + SEARCH_PAGE_SIZE)}>加载更多结果 · {Math.min(SEARCH_PAGE_SIZE, p.matches.length - searchLimit)}</button>}
    </section>
    <section><h3>分组与折叠</h3><input aria-label="新画布分组" maxLength={60} placeholder="分组名称" value={groupName} onChange={e => setGroupName(e.target.value)} />
      <button className="btn" disabled={!p.selection.size || !groupName.trim()} onClick={() => p.group(groupName.trim())}>将选中 {p.selection.size} 个节点归组</button>
      <button className="btn" disabled={!p.selection.size} onClick={() => p.group('')}>移出分组</button>
      {groups.map(group => { const members = p.doc.nodes.filter(n => n.layout_group === group), collapsed = members.every(n => n.group_collapsed); return <details className="cv-group-tree" key={group}><summary>{group} · {members.length} 节点</summary><div className="cv-workbench-actions"><button onClick={() => p.enter(group)}>进入子图</button><button onClick={() => p.collapse(group, !collapsed)}>{collapsed ? '展开分组' : '折叠分组'}</button></div><ul>{members.map(n => <li key={n.id}><button onClick={() => p.locate(n.id)}>{n.name}</button></li>)}</ul></details> })}
    </section>
    <section><h3>子图模板</h3>
      <div className="cv-library-row"><span>{dialogueTemplateName}</span><button disabled={busy} onClick={() => void prepare(dialogueTemplate(), dialogueTemplateName)}>使用对话模板</button></div>
      <input aria-label="模板名称" maxLength={60} placeholder="模板名称" value={name} onChange={e => setName(e.target.value)} />
      {!!candidates.length && <details className="cv-template-interface"><summary>参数接口 · 已选 {parameters.length} / 20</summary>{candidates.map(param => <label className="cv-check" key={parameterKey(param)}><input type="checkbox" checked={exposed.has(parameterKey(param))} disabled={!exposed.has(parameterKey(param)) && parameters.length >= 20} onChange={e => setExposed(old => { const next = new Set(old); if (e.target.checked) next.add(parameterKey(param)); else next.delete(parameterKey(param)); return next })} />{param.label}</label>)}</details>}
      <div className="cv-workbench-actions"><button className="btn" disabled={!chosen.nodes.length || !name.trim() || templates.length >= 20} onClick={() => persist([...templates, { id: newId('tpl'), name: name.trim(), doc: structuredClone(chosen), parameters }])}>保存选中子图</button>
        <button className="btn" disabled={!chosen.nodes.length} onClick={() => downloadCanvas(chosen, name || '画布子图', 'template', parameters)}>导出选中子图</button></div>
      <p className="cv-hint">可公开最多 20 个参数，插入时填写各副本的值。模板为独立副本；内部引用随新 ID 重映射，外部引用需重新选择。</p>
      {templates.map(t => <div key={t.id} className="cv-library-row"><span>{t.name}</span><button disabled={busy} onClick={() => void prepare(t.doc,t.name,t.parameters)}>插入</button><button aria-label={`删除模板${t.name}`} onClick={() => persist(templates.filter(v => v.id !== t.id))}>删除</button></div>)}
    </section>
    <section className="cv-plugin-templates"><h3>插件模板</h3><p className="cv-hint">来自已启用插件，预览后插入为独立节点，保留绑定的 Skill 和专家。</p>
      <button className="btn" disabled={loadingPlugins} onClick={() => void loadPlugins()}>{loadingPlugins ? '读取中…' : '刷新插件模板'}</button>
      {pluginTemplates.map(({ id, plugin, preset, ready }) => <div className="cv-library-row" key={id}><span title={preset.description}>{preset.name}<small className="muted"> · {plugin.name}{!ready ? '（所需 Skill 已停用或已删除）' : ''}</small></span><button disabled={busy || !ready} onClick={() => void prepare(pluginTemplateDoc(plugin, preset), preset.name)}>预览插入</button></div>)}
      {!loadingPlugins && !pluginTemplates.length && !pluginError && <p className="cv-hint">暂无插件模板。可在「生态开发」创建技能插件包并安装。</p>}
      {pluginError && <p className="cv-workbench-error" role="alert">{pluginError}</p>}
    </section>
    <section className="cv-plugin-templates"><h3>已安装游戏组件</h3>
      <p className="cv-hint">UI 组件插入为组件节点，可实时预览和调参，连到「页面拼装」节点后在编辑器里摆放；其他组件插入为引用便签，带上接口、源码位置和关联特效。</p>
      {gameComponents.map(component => {
        // A UI component may appear several times with different parameters; a reference note only once.
        const exists = !component.preview && hasComponentReference(p.doc, component)
        return <div className="cv-library-row" key={`${component.id}@${component.version}`}>
          <span>{component.name}<small className="muted"> · {component.id}@{component.version}</small></span>
          <button className="btn" disabled={exists || p.doc.nodes.length >= 400}
            onClick={() => p.insert({ version: 1, nodes: [componentReferenceNode(component, media?.assets ?? [])], edges: [], removed: [], viewport: null })}>
            {exists ? '画布已有引用' : component.preview ? '插入组件节点' : '插入引用'}
          </button>
        </div>
      })}
      {!gameComponents.length && !componentError && <p className="cv-hint">当前项目还没有安装组件。</p>}
      {componentError && <p className="cv-workbench-error" role="alert">{componentError}</p>}
    </section>
    <section><h3>画布导入 / 导出</h3><div className="cv-workbench-actions"><button className="btn" onClick={() => downloadCanvas(p.doc,'规则画布')}>导出完整画布</button><button className="btn" disabled={busy} onClick={() => file.current?.click()}>导入 JSON</button></div>
      <input ref={file} hidden type="file" accept=".json,application/json" onChange={e => { const selected = e.target.files?.[0]; e.target.value = ''; if (!selected) return; if (selected.size > 1_000_000) { setError('文件不能超过 1 MB'); return } void selected.text().then(text => { const raw = JSON.parse(text); return prepare(raw.doc ?? raw, selected.name, raw.parameters) }).catch(e => setError(errMsg(e))) }} />
      <p className="cv-hint">导入前校验格式与节点上限；确认后追加到当前画布，可撤销。节点、连线类型、布局和执行配置会保留，源码关联需在当前项目重新确认。</p>
    </section>
    {error && <p role="alert" className="cv-workbench-error">{error}</p>}
    {incoming && <Modal title={`导入预览：${incoming.name}`} onClose={() => setIncoming(null)} footer={<><button className="btn" onClick={() => setIncoming(null)}>取消</button><button className="btn primary" disabled={p.doc.nodes.length + incoming.doc.nodes.length > 400 || p.doc.edges.length + incoming.doc.edges.length > 1200} onClick={() => { try { const configured = applyTemplateParameters(incoming.doc, incoming.parameters, values); p.insert({ ...configured, nodes: configured.nodes.map(n => ({ ...n, layout_group: n.layout_group || incoming.name.slice(0,60) })) }); setIncoming(null) } catch(e) { setError(errMsg(e)) } }}>追加到画布</button></>}>
      {incoming.parameters.length > 0 && <fieldset><legend>子图参数</legend>{incoming.parameters.map(param => { const item = resolveReference(incoming.doc.nodes, param.ref)!.item!, key = parameterKey(param); return <label className="cv-field" key={key}><span>{param.label}{item.unit ? `（${item.unit}）` : ''}</span>{item.kind === 'boolean' ? <select aria-label={`子图参数 ${param.label}`} value={values[key] ?? String(item.value)} onChange={e => setValues(old => ({ ...old, [key]:e.target.value }))}><option value="true">开启</option><option value="false">关闭</option></select> : <input aria-label={`子图参数 ${param.label}`} value={values[key] ?? String(item.value)} maxLength={500} inputMode={item.kind === 'number' ? 'decimal' : 'text'} onChange={e => setValues(old => ({ ...old, [key]:e.target.value }))} />}</label> })}</fieldset>}
      {error && <p role="alert" className="cv-workbench-error">{error}</p>}
      <p>新增 {incoming.doc.nodes.length} 个节点、{incoming.doc.edges.length} 条连线。导入后共 {p.doc.nodes.length + incoming.doc.nodes.length} / 400 个节点。</p>
      <ul>{incoming.doc.nodes.slice(0, 30).map(n => <li key={n.id}>{n.name} · {n.type}{n.exec?.group ? ` · 任务组 ${n.exec.group}` : ''}</li>)}</ul>
      {incoming.doc.nodes.length > 30 && <p>其余 {incoming.doc.nodes.length - 30} 个节点也会一并导入。</p>}
    </Modal>}
  </div>
}
