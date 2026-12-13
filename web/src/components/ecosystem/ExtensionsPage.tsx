import { useConfirm } from '../shared/ConfirmDialog'
import type { CapabilityView, ExtensionSection } from '../../workspace-routes'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowUpRight, Box, Check, Code2, Download, FlaskConical, Globe, Package, Pencil, Play, Plug, Plus, Sparkles, Terminal, Trash2, Upload } from 'lucide-react'
import { api, coreUrl, errMsg } from '../../api'
import { useMeta } from '../../meta'
import type { BlenderRTExtension, CatalogPlugin, MCPDiscovery, MCPFields, MCPServer, Plugin, PluginManifest, Skill } from '../../types'
import Modal from '../shared/Modal'
import { Failure, Field, Loading, Toggle, useUnsaved } from '../settings/controls'
import { PIXELFX_PLUGIN } from '../../pixel-effects-plugin'
import minutePanel from './first-minute.html?raw'
import { engineMcpDraft } from '../../engine-mcp'
import ExtensionCatalog from './ExtensionCatalog'
import { InstalledNavigation } from './ExtensionNavigation'
import './extensions.css'

const blank = (): MCPFields => ({ name: '', description: '', enabled: false, trusted: false, transport: 'http', url: '', command: '', args: [], env: {}, headers: {}, roles: [] })
const fields = (item: MCPFields): MCPFields => ({ name: item.name, description: item.description, enabled: item.enabled, trusted: item.trusted ?? false, transport: item.transport, url: item.url, command: item.command, args: [...item.args], env: { ...item.env }, headers: { ...item.headers }, roles: [...item.roles] })
type Form = { values: MCPFields; argsText: string; envText: string; headersText: string }
const formFor = (item: MCPFields): Form => ({ values: fields(item), argsText: item.args.join('\n'), envText: JSON.stringify(item.env, null, 2), headersText: JSON.stringify(item.headers, null, 2) })
type Editor = { item?: MCPServer; form: Form; initial: string }
const object = (text: string, label: string): Record<string, string> => {
  let parsed: unknown
  try { parsed = JSON.parse(text.trim() || '{}') } catch { throw new Error(`${label}需要是合法的 JSON 对象。`) }
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object' || Object.values(parsed).some(value => typeof value !== 'string')) throw new Error(`${label}的每一项都需要是字符串。`)
  return parsed as Record<string, string>
}
const sample: PluginManifest = { name: '游戏交付工具包', description: '一套可复用的游戏交付检查方法。', version: '1.0.0', skills: [{ name: '交付前检查', description: '检查操作说明、入口与已知问题。', instructions: '逐项验证游戏入口、控制方式、胜负和重开流程，记录实际检查结果。交付时附上文件路径、操作说明和仍待解决的问题。', roles: ['qa', 'producer'], engines: [], enabled: true }] }

const minutePlugin: PluginManifest = {
  name: '首局观察台', version: '1.0.0', host_api_version: 1, skills: [],
  description: '手动记录玩家首分钟的操作、误触与提示，生成可复制的匿名时间线。不连接游戏，不上传或保存记录。',
  panels: [{ key: 'first-minute', name: '首局观察台', html: minutePanel }],
}

function PluginPanelFrame({ name, html }: { name: string; html: string }) {
  const frame = useRef<HTMLIFrameElement>(null)
  useLayoutEffect(() => {
    function receive(event: MessageEvent) {
      const target = frame.current?.contentWindow
      if (target && event.source === target && event.origin === 'null' && event.data?.type === 'ruojing.mcp.sandbox-ready') {
        target.postMessage({ type: 'ruojing.mcp.load', html }, '*')
      }
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [html])
  return <iframe ref={frame} className="plugin-panel-frame" title={name} sandbox="allow-scripts" referrerPolicy="no-referrer" src={coreUrl('/mcp-app-sandbox.html')}/>
}

type Props = { tab: Exclude<ExtensionSection, 'installed-skills'>; onNavigate: (view: CapabilityView) => void
  onEffects: () => void; onUseSkill: (prompt: string, skill?: Skill) => void; onDevelop: () => void }

export default function ExtensionsPage({ tab, onNavigate, onEffects, onUseSkill, onDevelop }: Props) {
  const confirm = useConfirm()
  const { roles } = useMeta()
  const file = useRef<HTMLInputElement>(null)
  const loadNumber = useRef(0)
  const [plugins, setPlugins] = useState<Plugin[] | null>(null)
  const [servers, setServers] = useState<MCPServer[] | null>(null)
  const [skills, setSkills] = useState<Skill[] | null>(null)
  const [catalog, setCatalog] = useState<CatalogPlugin[] | null>(null)
  const [catalogError, setCatalogError] = useState('')
  const browsing = tab === 'featured' || tab === 'plugins' || tab === 'skills' || tab === 'mcp'
  const builtins = tab === 'builtins'
  const [query, setQuery] = useState('')
  const needle = query.trim().toLocaleLowerCase()
  const matches = (item: Plugin | MCPServer) => [item.name, item.description, item.id].join(' ').toLocaleLowerCase().includes(needle)
  const [blender, setBlender] = useState<BlenderRTExtension | null>(null)
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState<string | null>(null)
  const [results, setResults] = useState<Record<string, MCPDiscovery>>({})
  const [editor, setEditor] = useState<Editor | null>(null)
  const [preview, setPreview] = useState<PluginManifest | null>(null)
  const [panel, setPanel] = useState<{ pluginId: string; key: string } | null>(null)
  const openPanel = plugins?.find(item => item.enabled && item.id === panel?.pluginId)?.panels?.find(item => item.key === panel?.key)
  const visiblePlugins = plugins?.filter(matches)
  const visibleServers = servers?.filter(server => matches(server) && (!server.plugin_id || plugins?.some(item => item.id === server.plugin_id && item.enabled)))
  const dirty = !!editor && JSON.stringify(editor.form) !== editor.initial
  useUnsaved(dirty, true)
  const load = useCallback(async () => {
    const number = ++loadNumber.current
    setLoadError('')
    async function update<Value>(request: Promise<Value>, apply: (value: Value) => void) {
      try {
        const value = await request
        if (loadNumber.current === number) apply(value)
      } catch (failure) {
        if (loadNumber.current === number) setLoadError(errMsg(failure))
      }
    }
    if (!browsing) setSkills(null)
    if (builtins) setServers(null)
    else setBlender(null)
    await Promise.all([
      update(api.plugins(), setPlugins),
      builtins ? update(api.blenderRt(), setBlender) : update(api.mcps(), setServers),
      browsing && update(api.skills(), setSkills),
    ])
  }, [browsing, builtins])
  const loadCatalog = useCallback(async () => {
    setCatalogError('')
    try { setCatalog(await api.extensionCatalog()) } catch (e) { setCatalogError(errMsg(e)) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { if (browsing) void loadCatalog() }, [browsing, loadCatalog])
  const edit = (item?: MCPServer, engine?: 'ue' | 'unity') => {
    const initial = formFor(item ?? blank()), form = engine ? formFor(engineMcpDraft(engine)) : initial
    setError(''); setEditor({ item, form, initial: JSON.stringify(initial) })
  }
  const close = async () => { if (!busy && (!dirty || await confirm('有尚未保存的 MCP 修改，确定放弃吗？'))) { setEditor(null); setError('') } }
  const change = (patch: Partial<MCPFields>) => setEditor(current => current ? { ...current, form: { ...current.form, values: { ...current.form.values, ...patch } } } : current)
  const textChange = (key: 'argsText' | 'envText' | 'headersText', value: string) => setEditor(current => current ? { ...current, form: { ...current.form, [key]: value } } : current)
  const save = async () => {
    if (!editor) return
    setBusy(true); setError('')
    try {
      const { values, argsText, envText, headersText } = editor.form
      const body = { ...values, args: argsText.split(/\r?\n/).filter(line => line.trim()), env: object(envText, '环境变量'), headers: object(headersText, '请求头') }
      const saved = await api.saveMcp(body, editor.item)
      setServers(items => [saved, ...(items ?? []).filter(item => item.id !== saved.id)])
      setResults(current => { const next = { ...current }; delete next[saved.id]; return next })
      setEditor(null); setNotice('MCP 配置已保存。测试连接可查看工具，启用后所选专家即可调用。')
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const test = async (item: MCPServer) => {
    setTesting(item.id); setError(''); setNotice('')
    setResults(current => { const next = { ...current }; delete next[item.id]; return next })
    try { const result = await api.testMcp(item.id); setResults(current => ({ ...current, [item.id]: result })); setNotice(`${item.name}连接成功，发现 ${result.tools.length} 个工具。`) } catch (e) { setError(errMsg(e)) } finally { setTesting(null) }
  }
  const removeMcp = async (item: MCPServer) => {
    if (!await confirm(`移除「${item.name}」的 MCP 连接？`)) return
    setBusy(true); setError('')
    try { await api.deleteMcp(item); setServers(items => items?.filter(entry => entry.id !== item.id) ?? []) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const toggleMcp = async (item: MCPServer, enabled: boolean) => {
    setBusy(true); setError('')
    try { const saved = await api.saveMcp({ ...fields(item), enabled }, item); setServers(items => items?.map(entry => entry.id === saved.id ? saved : entry) ?? []) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const readPlugin = async (input: File) => {
    setError('')
    setPreview(null)
    try {
      if (input.size > 512_000) throw new Error('请选择不超过 512 KB 的插件 JSON 文件。')
      const content: unknown = JSON.parse(await input.text())
      setPreview(await api.previewPlugin(content))
    } catch (e) { setError(errMsg(e)) }
  }
  const install = async () => {
    if (!preview) return
    setBusy(true); setError('')
    try { const saved = await api.installPlugin(preview); setPlugins(items => [saved, ...(items ?? [])]); setPreview(null); setNotice(`已安装「${saved.name}」。`); load() } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const togglePlugin = async (item: Plugin, enabled: boolean) => {
    setBusy(true); setError('')
    try { const saved = await api.togglePlugin(item, enabled); setPlugins(items => items?.map(entry => entry.id === saved.id ? saved : entry) ?? []) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const removePlugin = async (item: Plugin) => {
    if (!await confirm(`卸载「${item.name}」及其扩展功能？`)) return
    setBusy(true); setError('')
    try { await api.deletePlugin(item); setPlugins(items => items?.filter(entry => entry.id !== item.id) ?? []); load() } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const toggleBlender = async (item: BlenderRTExtension, enabled: boolean) => {
    if (enabled && !await confirm('启用后，3D 建模师可以在你打开的 Blender 中执行 Python 代码，这些代码拥有你的文件和网络权限。确定启用？')) return
    setBusy(true); setError(''); setNotice('')
    try { setBlender(await api.toggleBlenderRt(item, enabled)); setNotice(enabled ? 'Blender 实时通道已启用，新任务中的 3D 建模师可以使用。' : 'Blender 实时通道已停用。') } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const testBlender = async () => {
    setTesting('blender-rt'); setError(''); setNotice('')
    try { const status = await api.testBlenderRt(); setNotice(`Blender 连接正常：${status.summary}${status.protocol ? `（协议 ${status.protocol}）` : ''}`) } catch (e) { setError(errMsg(e)) } finally { setTesting(null) }
  }
  const startBlender = async () => {
    setTesting('blender-start'); setError(''); setNotice('')
    try {
      const status = await api.startBlenderRt()
      setNotice(`${status.summary}。${blender?.enabled ? '3D 建模师现在可以使用实时通道。' : '打开下方启用开关后，3D 建模师即可使用。'}`)
    } catch (e) { setError(errMsg(e)) } finally { setTesting(null) }
  }
  const download = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(sample, null, 2)], { type: 'application/json' }))
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'ruojing-plugin-example.json'; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const form = editor?.form.values
  const pixelMethodAdded = plugins?.some(item => item.name === PIXELFX_PLUGIN.name)
  const observation = plugins?.find(item => item.name === minutePlugin.name && item.panels?.some(entry => entry.key === 'first-minute'))
  useEffect(() => {
    setQuery('')
    setError('')
    setNotice('')
  }, [tab])

  return <>
    {loadError && <Failure error={loadError} retry={load}/>}
    {browsing ? <>
      {catalogError && <Failure error={catalogError} retry={loadCatalog}/>}
      <ExtensionCatalog key={tab} tab={tab} onNavigate={onNavigate} onUse={onUseSkill} catalog={catalog} plugins={plugins ?? []}
        skills={skills ?? []} servers={servers ?? []} onChanged={load} loadingLibrary={!plugins || !servers || !skills || !!loadError} loadingCatalog={!catalog && !catalogError}
        onConfigure={server => { onNavigate({ kind: 'extensions', section: 'connections' }); if (server) edit(server) }}/>
      {notice && <p className="pref-success" role="status"><Check size={15}/>{notice}</p>}
    </> : <div className="store-layout">
    <InstalledNavigation tab={tab} onNavigate={onNavigate} search={builtins ? undefined : { query, onQuery: setQuery }}>
      {tab === 'manage' ? <>
        <button className="store-button" onClick={onDevelop}><Code2 size={15}/>开发插件包</button>
        <button className="store-button solid" disabled={busy} onClick={() => file.current?.click()}><Upload size={15}/>添加插件</button>
        <input ref={file} type="file" accept=".json" hidden onChange={e => { const input = e.target.files?.[0]; if (input) void readPlugin(input); e.target.value = '' }}/>
      </> : tab === 'connections' && <button className="store-button solid" disabled={busy || !!testing} onClick={() => edit()}><Plus size={15}/>添加 MCP</button>}
    </InstalledNavigation>

    <div className="capability-content extensions-content">
      {error && !editor && !preview && <Failure error={error}/>}
      {notice && <p className="pref-success" role="status"><Check size={16}/>{notice}</p>}

      {builtins ? <>
        <section className="extensions-section" aria-labelledby="extensions-builtins">
          <h2 id="extensions-builtins">内置扩展</h2>
          {!blender && !loadError && <Loading/>}
          <div className="extensions-grid">
            <article className="extensions-card pixel-extension">
              <div className="extensions-card-head">
                <span className="extensions-symbol"><Sparkles size={22}/></span>
                <div><h3>游戏特效 · 像素特效</h3><small>pixelfx · 本地渲染</small></div>
              </div>
              <p>预览传送、冰霜与命中特效，调整配色、速度与镜像，保存为项目资产或导出透明精灵图与动画 JSON。</p>
              <small>添加专家方法后，专家可读取帧信息并将特效接入游戏。</small>
              <div className="extensions-card-actions">
                <button className="btn small" onClick={onEffects}><Play size={14}/>打开像素特效</button>
                <button className="extensions-text-action" disabled={busy || !plugins || pixelMethodAdded} onClick={() => setPreview(PIXELFX_PLUGIN)}>
                  {pixelMethodAdded ? <Check size={14}/> : <Plus size={14}/>}
                  {pixelMethodAdded ? '专家方法已添加' : '添加专家使用方法'}
                </button>
              </div>
            </article>
            <article className="extensions-card minute-extension">
              <div className="extensions-card-head">
                <span className="extensions-symbol"><FlaskConical size={22}/></span>
                <div><h3>{minutePlugin.name}</h3><small>玩家研究 · 本地插件</small></div>
              </div>
              <p>{minutePlugin.description}</p>
              <small>配合「首局黄金 60 秒」使用。关闭面板前请复制记录。</small>
              <div className="extensions-card-actions">
                {!observation ? <button className="btn small" disabled={busy || !plugins} onClick={() => setPreview(minutePlugin)}><Plus size={14}/>添加观察台</button>
                  : observation.enabled ? <button className="btn small" onClick={() => setPanel({ pluginId: observation.id, key: 'first-minute' })}><Play size={14}/>打开观察台</button>
                  : <button className="btn small" onClick={() => onNavigate({ kind: 'extensions', section: 'manage' })}>前往已安装插件启用</button>}
              </div>
            </article>
            {blender && <article className="extensions-card">
              <div className="extensions-card-head">
                <span className="extensions-symbol extensions-symbol-blender"><Box size={22}/></span>
                <div><h3>Blender 实时通道</h3><small>本机连接 · 3D 建模</small></div>
                <div className="extensions-switch">
                  <span>{blender.enabled ? '已启用' : '已停用'}</span>
                  <Toggle label="启用 Blender 实时通道" checked={blender.enabled} disabled={busy || !!testing} onChange={enabled => void toggleBlender(blender, enabled)}/>
                </div>
              </div>
              <p>启动 Blender 并加载内置插件。启用后，3D 建模师可执行 Python 建模、截图检查，并将 GLB 导出到资产库。</p>
              <small>已有连接会自动复用。首次启动约需 90 秒，退出若境后 Blender 会保持打开。</small>
              <div className="extensions-card-actions">
                <button className="btn small" disabled={busy || !!testing} onClick={() => void startBlender()}><Play size={14}/>{testing === 'blender-start' ? '正在启动并连接…' : '启动并连接 Blender'}</button>
                <button className="extensions-text-action" disabled={busy || !!testing} onClick={() => void testBlender()}><FlaskConical size={14}/>{testing === 'blender-rt' ? '检测中…' : '检测连接'}</button>
              </div>
              {testing === 'blender-start' && <small role="status">正在打开 Blender 并等待连接，请稍候…</small>}
            </article>}
          </div>
        </section>

      </> : tab === 'manage' ? <>
        <section className="extensions-section" aria-labelledby="extensions-installed">
          <div className="extensions-list-heading">
            <h2 id="extensions-installed">已安装插件{visiblePlugins && <small>{visiblePlugins.length} 个 · 已启用 {visiblePlugins.filter(item => item.enabled).length} 个</small>}</h2>
            <button className="extensions-text-action" onClick={download}><Download size={15}/>下载插件示例</button>
          </div>
          {!plugins && !loadError && <Loading/>}
          {visiblePlugins?.map(item => <article className="extensions-record" key={item.id}>
            <div className="extensions-record-main">
              <span className="extensions-symbol"><Package size={21}/></span>
              <div className="extensions-record-copy">
                <h3>{item.name}<small>v{item.manifest_version}</small></h3>
                <p>{item.description}</p>
                <small>{[
                  item.marketplace?.market_url === 'https://github.com/openai/plugins' ? 'OpenAI 插件目录' : item.marketplace ? 'Agentic Hub' : '',
                  item.skills.length ? `${item.skills.length} 个技能` : '',
                  item.canvas?.length ? `${item.canvas.length} 个画布模板` : '',
                  item.panels?.length ? `${item.panels.length} 个面板` : '',
                  item.project_types?.length ? `${item.project_types.length} 个项目类型` : '',
                  item.mcp_server_ids?.length ? `${item.mcp_server_ids.length} 个 MCP 连接` : '',
                ].filter(Boolean).join(' · ')}</small>
              </div>
              <div className="extensions-record-controls">
                <div className="extensions-switch">
                  <span>{item.enabled ? '已启用' : '已停用'}</span>
                  <Toggle label={`启用 ${item.name}`} checked={item.enabled} disabled={busy} onChange={enabled => void togglePlugin(item, enabled)}/>
                </div>
                {!!item.skills.length && <button className="btn small" onClick={() => onNavigate({ kind: 'extensions', section: 'installed-skills', skillSource: 'plugin:' + item.id })}>查看技能<ArrowUpRight size={14}/></button>}
                <button className="btn small danger" disabled={busy} onClick={() => void removePlugin(item)}><Trash2 size={14}/>卸载</button>
              </div>
            </div>
            {item.enabled && !!item.panels?.length && <div className="extensions-actions plugin-panels">
              {item.panels.map(entry => <button className="btn small" key={entry.key} onClick={() => setPanel({ pluginId: item.id, key: entry.key })}>{entry.name}</button>)}
            </div>}
            {item.enabled && !!item.mcp_server_ids?.length && <div className="extensions-actions plugin-panels">
              {servers?.filter(s => item.mcp_server_ids?.includes(s.id)).map(s => <button className="btn small" key={s.id} onClick={() => edit(s)}><Plug size={14}/>配置 {s.name}</button>)}
            </div>}
          </article>)}
          {visiblePlugins?.length === 0 && !needle && <div className="extensions-empty">
            <Package size={24}/>
            <div><strong>尚未安装插件</strong><p>导入 JSON 插件，添加技能、画布模板、面板、项目类型或 MCP 工具。</p></div>
          </div>}
        </section>
      </> : <>
        {!needle && <section className="extensions-section" aria-labelledby="extensions-presets">
          <h2 id="extensions-presets">引擎连接模板</h2>
          <div className="extensions-grid">
            <button className="extensions-preset" disabled={busy || !!testing} onClick={() => edit(undefined, 'ue')}>
              <span className="extensions-symbol"><Globe size={21}/></span>
              <span><strong>接入 Unreal MCP</strong><small>通过本机 HTTP 服务连接 Unreal 编辑器</small></span><ArrowUpRight size={16}/>
            </button>
            <button className="extensions-preset" disabled={busy || !!testing} onClick={() => edit(undefined, 'unity')}>
              <span className="extensions-symbol extensions-symbol-unity"><Terminal size={21}/></span>
              <span><strong>接入 Unity Gateway</strong><small>使用 Unity 工程的 Gateway 命令与参数</small></span><ArrowUpRight size={16}/>
            </button>
          </div>
        </section>}

        <section className="extensions-section" aria-labelledby="extensions-servers">
          <h2 id="extensions-servers">已配置服务{visibleServers && <small>{visibleServers.length} 个</small>}</h2>
          <p className="extensions-section-hint">测试连接会访问 HTTP 地址或启动本地命令。启用后，指定专家可在任务中调用服务提供的工具。</p>
          {!servers && !loadError && <Loading/>}
          {visibleServers?.map(item => <article className="extensions-record" key={item.id}>
            <div className="extensions-record-main">
              <span className="extensions-symbol"><Plug size={21}/></span>
              <div className="extensions-record-copy">
                <h3>{item.name}</h3><p>{item.description}</p>
                <div className="extensions-metadata">
                  <span className="pref-tag">{item.transport === 'http' ? 'HTTP' : 'stdio'}</span>
                  <span className={`pref-tag ${item.trusted ? 'published' : 'draft'}`}>{item.trusted ? '已信任' : '需确认'}</span>
                  <small>{item.roles.length ? item.roles.map(id => roles.find(role => role.id === id)?.name ?? id).join(' · ') : '所有专家'}</small>
                </div>
              </div>
              <div className="extensions-record-controls">
                <div className="extensions-switch">
                  <span>{item.enabled ? '已启用' : '已停用'}</span>
                  <Toggle label={`启用 ${item.name}`} checked={item.enabled} disabled={busy || !!testing} onChange={enabled => void toggleMcp(item, enabled)}/>
                </div>
                <div className="extensions-actions">
                  <button className="btn small" disabled={busy || !!testing} onClick={() => edit(item)}><Pencil size={14}/>配置</button>
                  <button className="btn small" disabled={busy || !!testing} onClick={() => void test(item)}><FlaskConical size={14}/>{testing === item.id ? '连接中…' : '测试连接'}</button>
                  <button className="icon-btn danger" title={`移除 ${item.name}`} aria-label={`移除 ${item.name}`} disabled={busy || !!testing} onClick={() => void removeMcp(item)}><Trash2 size={15}/></button>
                </div>
              </div>
            </div>
            {results[item.id] && <details className="mcp-tools"><summary>连接成功 · {results[item.id].tools.length} 个工具{results[item.id].truncated && '（仅显示前 100 个）'}</summary>
              {results[item.id].tools.map((tool, index) => <div key={`${tool.name}-${index}`}><strong>{tool.name}</strong><p>{tool.description}</p></div>)}
              {!results[item.id].tools.length && <p>服务连接正常，未提供可调用工具。</p>}
            </details>}
          </article>)}
          {visibleServers?.length === 0 && !needle && <div className="extensions-empty">
            <Plug size={24}/>
            <div><strong>尚未配置 MCP 服务</strong><p>选择引擎模板，或点击「添加 MCP」填写服务地址或本地命令。</p></div>
          </div>}
        </section>
      </>}
      {needle && (tab === 'manage' ? visiblePlugins : visibleServers)?.length === 0 && <div className="store-no-results">
        <strong>没有匹配的{tab === 'manage' ? '插件' : 'MCP 服务'}</strong><button onClick={() => setQuery('')}>清除搜索</button>
      </div>}
    </div>
    </div>}
    {openPanel && <Modal wide title={openPanel.name} onClose={() => setPanel(null)}>
      <PluginPanelFrame name={openPanel.name} html={openPanel.html}/>
    </Modal>}
    {preview && <Modal title="安装插件" onClose={() => { if (!busy) setPreview(null) }} footer={<><button className="btn" disabled={busy} onClick={() => setPreview(null)}>取消</button><button className="btn primary" disabled={busy} onClick={() => void install()}>{busy ? '安装中…' : '安装插件'}</button></>}>
      {error && <Failure error={error}/>}<h3>{preview.name}</h3><p>{preview.description}</p><p className="pref-hint">版本 {preview.version} · 兼容宿主 API v{preview.host_api_version ?? 1}</p>
      {!!preview.skills.length && <><h4>Skill（按需加载）</h4><ul>{preview.skills.map((skill, index) => <li key={index}>{skill.name} — {skill.description}</li>)}</ul></>}
      {!!preview.canvas?.length && <><h4>画布模板</h4><ul>{preview.canvas.map((item, index) => <li key={index}>{item.name} — {item.description}</li>)}</ul></>}
      {!!preview.panels?.length && <><h4>面板</h4><ul>{preview.panels.map((item, index) => <li key={index}>{item.name}</li>)}</ul></>}
      {!!preview.project_types?.length && <><h4>项目类型</h4><ul>{preview.project_types.map((item, index) => <li key={index}>{item.name} · {item.engine} · {item.dimension ?? '2d'}</li>)}</ul></>}
      {!!preview.mcp_servers?.length && <><h4>MCP 工具连接</h4><ul>{preview.mcp_servers.map((item, index) => <li key={index}>{item.name} · {item.transport === 'stdio' ? [item.command, ...item.args ?? []].join(' ') : item.url}</li>)}</ul><p className="pref-hint">连接安装后默认停用，可在「MCP 服务」中配置和启用。</p></>}
    </Modal>}
    {editor && form && <Modal wide title={editor.item ? '配置 MCP 服务' : '添加 MCP 服务'} onClose={close} footer={<><button className="btn" disabled={busy} onClick={close}>取消</button><button className="btn primary" disabled={busy || !dirty || !form.name.trim() || !form.description.trim() || !(form.transport === 'http' ? form.url.trim() : form.command.trim())} onClick={() => void save()}>{busy ? '保存中…' : '保存配置'}</button></>}>
      {error && <Failure error={error}/>}<fieldset className="pref-fieldset" disabled={busy}>
        <div className="pref-form-grid"><Field label="服务名称"><input maxLength={80} value={form.name} placeholder="例如：我的设计工具" onChange={e => change({ name: e.target.value })}/></Field><Field label="连接方式"><select value={form.transport} onChange={e => { change({ transport: e.target.value as 'http' | 'stdio', env: {}, headers: {} }); textChange('envText', '{}'); textChange('headersText', '{}') }}><option value="http">Streamable HTTP</option><option value="stdio">本地命令（stdio）</option></select></Field></div>
        <Field label="服务简介"><input maxLength={300} value={form.description} placeholder="告诉专家这个服务能做什么" onChange={e => change({ description: e.target.value })}/></Field>
        {form.transport === 'http' ? <><Field label="MCP 服务地址"><input type="url" value={form.url} placeholder="https://example.com/mcp" onChange={e => change({ url: e.target.value })}/></Field><Field label="请求头（JSON）" hint={'例如 {"Authorization":"Bearer …"}；已保存的值显示为 ***。'}><textarea rows={3} value={editor.form.headersText} onChange={e => textChange('headersText', e.target.value)}/></Field></> : <><Field label="可执行程序" hint="填写程序完整路径或命令名称；保存不会运行，测试连接与任务调用时才会启动。"><input value={form.command} placeholder="例如：C:\tools\mcp-server.exe" onChange={e => change({ command: e.target.value })}/></Field><Field label="启动参数" hint="每行一个参数，含空格的参数也无需加引号。"><textarea rows={3} value={editor.form.argsText} onChange={e => textChange('argsText', e.target.value)}/></Field><Field label="环境变量（JSON）" hint="已保存的值显示为 ***；修改启动目标后需重新填写。"><textarea rows={3} value={editor.form.envText} onChange={e => textChange('envText', e.target.value)}/></Field></>}
        <Field label="允许使用的专家（不选表示全部）"><div className="pref-checks">{roles.map(role => <label key={role.id}><input type="checkbox" checked={form.roles.includes(role.id)} onChange={e => change({ roles: e.target.checked ? [...form.roles, role.id] : form.roles.filter(id => id !== role.id) })}/>{role.name}</label>)}</div></Field>
        <Toggle label="启用 MCP 服务" hint="启用后，所选专家可在新任务中发现和调用该服务的工具。" checked={form.enabled} onChange={enabled => change({ enabled })}/>
        <Toggle label="信任此服务" hint="未信任时，工具调用需逐次确认或由画布明确授权；服务自行声明只读不能免除确认。" checked={form.trusted} onChange={async trusted => {
          if (trusted && !await confirm('信任后，该服务的非只读工具可直接执行，可能创建、修改或删除外部数据。确定信任？')) return
          change({ trusted })
        }}/>
      </fieldset>
    </Modal>}
  </>
}
