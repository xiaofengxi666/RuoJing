import { useEffect, useMemo, useRef, useState } from 'react'
import { Blocks, Check, ChevronLeft, ChevronRight, CircleAlert, ExternalLink, FileImage, Lightbulb, LoaderCircle, MessageCircle, Plug, Plus, Search, SlidersHorizontal } from 'lucide-react'
import { api, errMsg } from '../../api'
import { roleName, useMeta } from '../../meta'
import type { CatalogPlugin, CatalogSkill, MCPServer, Plugin, Skill } from '../../types'
import { engineShort } from '../../ui'
import { Failure, Loading } from '../settings/controls'
import Modal from '../shared/Modal'
import { libraryView, marketView, type CapabilityView, type CatalogSection } from '../../workspace-routes'
import { visibleSkillPacks } from '../../skill-packs'
import { useConfirm } from '../shared/ConfirmDialog'
import { enableSkill } from './skillActivation'
import { MarketNavigation } from './ExtensionNavigation'
import './extension-catalog.css'

const source = 'https://github.com/openai/plugins'
const shelves = [
  { title: '开发工具', ids: ['github', 'game-studio', 'build-web-apps'], art: 'development' },
  { title: '数据分析', ids: ['data-analytics', 'build-web-data-visualization', 'posthog'], art: 'analytics' },
  { title: '内容创作', ids: ['hyperframes', 'remotion', 'canva'], art: 'creation' },
]
const recommended = ['game-studio', 'github', 'figma', 'data-analytics', 'hyperframes', 'notion', 'openai-developers', 'build-web-apps', 'remotion']
const featuredSkills = ['game-studio/game-studio', 'build-web-apps/frontend-app-builder', 'game-studio/game-playtest',
  'build-web-apps/frontend-testing-debugging', 'build-web-apps/react-best-practices', 'game-studio/sprite-pipeline',
  'figma/figma-design-to-code', 'notion/notion-knowledge-capture', 'data-analytics/build-dashboard', 'hyperframes/gsap']
const categories = ['开发工具', '效率提升', '界面设计', '数据分析', '调研分析', '内容创作', '其他']
const tabs = { plugins: '插件', skills: '技能', mcp: 'MCP' } as const
const descriptions = {
  featured: '精选插件、制作技能和 MCP 连接器。也可以从在线市场获取社区资源。',
  plugins: '安装整套插件，一次获得配套技能与工具连接。',
  skills: '浏览随附技能包，或从插件中单独安装所需技能。',
  mcp: '添加工具连接器，再到「我的扩展」配置、测试和启用服务。',
}
type Tab = keyof typeof tabs
type Entry = { kind: Tab; id: string; name: string; description: string; category: string; author: string; prompts: string[]
  plugin: CatalogPlugin; skill?: CatalogSkill; server?: MCPServer; connection?: string }
type Props = {
  tab: CatalogSection; onNavigate: (view: CapabilityView) => void; onUse: (text: string, skill?: Skill) => void
  onConfigure: (server?: MCPServer) => void
  plugins: Plugin[]; skills: Skill[]; servers: MCPServer[]; catalog: CatalogPlugin[] | null
  onChanged: () => Promise<void>; loadingLibrary: boolean
  loadingCatalog: boolean
}

function Mark({ plugin, name, small = false }: { plugin: CatalogPlugin; name: string; small?: boolean }) {
  return <span className={'store-mark' + (small ? ' compact' : '')} aria-hidden="true">
    {plugin.icon ? <img src={'/codex-plugins/' + plugin.icon} alt="" loading="lazy"/> : <b>{name.slice(0, 2).toUpperCase()}</b>}
  </span>
}

function Artwork({ kind }: { kind: string }) {
  return <div className={'shelf-art ' + kind} aria-hidden="true">
    {kind === 'development' ? <div className="code-window"><i/><i/><i/><pre><em>class</em> GameStudio<br/>{'  '}<em>def</em> update(self):<br/>{'    '}scene = <b>load</b>()<br/>{'    '}<em>for</em> item <em>in</em> scene:<br/>{'      '}item.play()</pre></div>
      : kind === 'analytics' ? <div className="chart-window"><strong>项目数据</strong><div>{[72, 85, 53, 66, 78, 48, 61, 40, 32, 46, 29, 20].map((n, i) => <i key={i} style={{ height: n + '%' }}/>)}</div></div>
      : <div className="film-window"><div><FileImage/><span/></div><i/><i/><i/></div>}
  </div>
}

function Showcase({ catalog, onOpen }: { catalog: CatalogPlugin[]; onOpen: (id: string) => void }) {
  const rail = useRef<HTMLDivElement>(null)
  const [edges, setEdges] = useState({ first: true, last: true })
  useEffect(() => {
    const el = rail.current
    if (!el) return
    const update = () => setEdges({ first: el.scrollLeft < 2, last: el.scrollLeft + el.clientWidth >= el.scrollWidth - 2 })
    const observer = new ResizeObserver(update)
    observer.observe(el)
    update()
    el.addEventListener('scroll', update)
    return () => { observer.disconnect(); el.removeEventListener('scroll', update) }
  }, [])
  const slide = (direction: number) => {
    const el = rail.current
    if (el) el.scrollBy({ left: direction * ((el.firstElementChild?.clientWidth ?? el.clientWidth) + 16), behavior: 'smooth' })
  }
  return <section className="store-showcase" aria-label="精选插件专题">
    <div className="store-shelves" ref={rail}>{shelves.map(shelf => <article className="store-shelf" key={shelf.art}>
      <div><h2>{shelf.title}</h2>{shelf.ids.map(id => {
        const p = catalog.find(item => item.id === id)
        return p && <button key={id} onClick={() => onOpen(id)}><Mark small plugin={p} name={p.name}/><span>{p.name}</span></button>
      })}</div><Artwork kind={shelf.art}/>
    </article>)}</div>
    {!edges.first && <button className="shelf-arrow back" aria-label="上一个专题" onClick={() => slide(-1)}><ChevronLeft size={17}/></button>}
    {!edges.last && <button className="shelf-arrow next" aria-label="下一个专题" onClick={() => slide(1)}><ChevronRight size={17}/></button>}
  </section>
}

function catalogEntries(tab: Tab, catalog: CatalogPlugin[], servers: MCPServer[]): Entry[] {
  const entries = catalog.flatMap((plugin): Entry[] => {
    const base = { kind: tab, id: plugin.id, name: plugin.name, author: plugin.author, plugin, category: plugin.category,
      description: plugin.description, prompts: plugin.prompts }
    if (tab === 'plugins') return [base]
    if (tab === 'mcp') return plugin.servers.map(s => {
      const saved = servers.find(item => item.catalog_connection?.plugin === plugin.id && item.catalog_connection.key === s.key)
      return { ...base, id: plugin.id + '/mcp/' + s.key, connection: s.key, server: saved, category: saved ? '已配置' : plugin.category }
    })
    return plugin.skills.map(skill => ({ ...base, ...skill, id: plugin.id + '/' + skill.key, skill }))
  })
  if (tab === 'skills') {
    const rank = (entry: Entry) => {
      const index = featuredSkills.indexOf(entry.id)
      return index < 0 ? featuredSkills.length : index
    }
    entries.sort((a, b) => rank(a) - rank(b))
  }
  return entries
}

export default function ExtensionCatalog({ tab, onNavigate, onUse, onConfigure, catalog, plugins, skills, servers, onChanged, loadingLibrary, loadingCatalog }: Props) {
  const { roles } = useMeta()
  const confirm = useConfirm()
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('全部')
  const [detail, setDetail] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [chosenPrompt, setChosenPrompt] = useState('')
  const entries = useMemo(() => tab === 'featured'
    ? (Object.keys(tabs) as Tab[]).flatMap(kind => catalogEntries(kind, catalog ?? [], servers))
    : catalogEntries(tab, catalog ?? [], servers), [tab, catalog, servers])
  const selected = entries.find(e => e.id === detail)
  const installed = useMemo(() => new Map(plugins.filter(p => p.marketplace?.market_url === source).map(p => [p.marketplace!.asset_id, p])), [plugins])
  const skillIndex = useMemo(() => {
    const index = new Map<string, Skill>()
    for (const s of skills) {
      if (s.marketplace?.market_url !== source || !s.marketplace.skill_path) continue
      const key = s.marketplace.asset_id.split('/')[0] + '/' + s.marketplace.skill_path.slice('skills/'.length, -'/SKILL.md'.length)
      if (!index.get(key)?.enabled || (s.enabled && !s.plugin_id)) index.set(key, s)
    }
    return index
  }, [skills])
  const configure = async (pack: Plugin) => {
    const list = await api.mcps()
    onConfigure(list.find(s => pack.mcp_server_ids?.includes(s.id)))
  }
  const ownedSkill = (e: Entry) => skillIndex.get(e.id)
  const needle = query.trim().toLocaleLowerCase()
  const items = entries.filter(entry => (category === '全部' || category === entry.category)
    && [entry.name, entry.id, entry.description, entry.author, entry.plugin.name, entry.category, 'OpenAI Codex'].join(' ').toLocaleLowerCase().includes(needle))
  const groups: { name: string; rows: Entry[]; more?: Tab }[] = []
  const tabsCategories = [...(tab === 'mcp' ? ['已配置'] : []), ...categories].filter(c => entries.some(e => e.category === c))
  if (tab === 'featured') {
    for (const kind of Object.keys(tabs) as Tab[]) {
      const matches = items.filter(entry => entry.kind === kind)
      const rows = needle ? matches : kind === 'plugins' ? recommended.flatMap(id => matches.find(entry => entry.id === id) ?? []) : matches.slice(0, 6)
      if (rows.length) groups.push({ name: (needle ? '' : '精选') + tabs[kind], rows, more: needle ? undefined : kind })
    }
  } else {
    for (const name of tabsCategories) {
      const rows = items.filter(entry => entry.category === name)
      if (rows.length) groups.push({ name, rows })
    }
  }
  const packs = tab === 'skills' && category === '全部' ? visibleSkillPacks(skills, skills)
    .filter(({ pack }) => [pack.label, pack.name].join(' ').toLocaleLowerCase().includes(needle)) : []
  const open = (id: string) => { setError(''); setChosenPrompt(''); setDetail(id) }
  const act = async (fn: () => Promise<void>) => {
    if (busy) return
    setBusy(true); setError(''); setNotice('')
    try { await fn() } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const label = (entry: Entry) => {
    if (!entry.plugin.sha256) return '查看要求'
    if (entry.server?.plugin_id && plugins.some(pack => pack.id === entry.server?.plugin_id && !pack.enabled)) return '启用插件'
    if (entry.server) return '配置'
    if (entry.kind === 'mcp') return '添加'
    if (entry.kind === 'skills') {
      const s = ownedSkill(entry)
      return s?.enabled ? '使用' : s ? '启用' : '安装'
    }
    const p = installed.get(entry.plugin.id)
    if (p && !p.enabled) return '启用'
    return !p ? '安装' : p.skills.length ? '使用' : '配置'
  }
  const run = (entry: Entry, example?: string) => void act(async () => {
    const p = entry.plugin
    if (!p.sha256) { open(entry.id); return }
    if (entry.kind === 'skills') {
      let s = ownedSkill(entry)
      if (!s || !s.enabled) {
        if (s) {
          s = await enableSkill(s, confirm, onChanged)
          if (!s) return
        } else {
          s = await api.installCatalogSkill(p.id, entry.skill!.key)
          await onChanged()
        }
        if (!example) { setNotice(`已启用「${entry.name}」，可在新任务中使用。`); return }
      }
      onUse(example ?? entry.prompts[0] ?? '', s)
      return
    }
    if (entry.server) {
      const parent = plugins.find(pack => pack.id === entry.server?.plugin_id)
      if (parent && !parent.enabled) { await api.togglePlugin(parent, true); await onChanged() }
      onConfigure(entry.server)
      return
    }
    if (entry.kind === 'mcp' && entry.connection) {
      const server = await api.installCatalogConnection(p.id, entry.connection)
      await onChanged()
      setDetail(null)
      onConfigure(server)
      return
    }
    let pack = installed.get(p.id)
    if (!pack || !pack.enabled) {
      pack = pack ? await api.togglePlugin(pack, true) : await api.installCatalogPlugin(p.id)
      await onChanged()
      setNotice(`「${p.name}」已启用。${p.servers.length ? '请在 MCP 中配置并测试连接。' : ''}`)
      if (!example) return
    }
    if (!p.skills.length) {
      if (pack.mcp_server_ids?.length) await configure(pack)
      else if (p.servers[0]) {
        const server = await api.installCatalogConnection(p.id, p.servers[0].key)
        await onChanged()
        onConfigure(server)
      }
    } else if (example) {
      const available = (await api.skills()).filter(s => s.plugin_id === pack.id && s.enabled)
      const method = available.find(s => s.marketplace?.skill_path === 'skills/' + p.id + '/SKILL.md') ?? (available.length === 1 ? available[0] : undefined)
      if (!method && available.length > 1) { open(entry.id); setChosenPrompt(example); setNotice('请选择要用于新任务的技能。'); return }
      if (!available.length) { onNavigate({ kind: 'extensions', section: 'installed-skills', skillSource: 'plugin:' + pack.id }); return }
      onUse(example, method)
    } else {
      open(entry.id)
    }
  })
  const actionIcon = (text: string) => text === '使用' ? <MessageCircle size={14}/> : text === '配置' ? <SlidersHorizontal size={14}/> : ['安装', '添加'].includes(text) ? <Plus size={15}/> : null
  const detailLabel = selected ? label(selected) : ''
  const selectedSkill = selected?.kind === 'skills' ? ownedSkill(selected) : undefined
  const selectedPack = selected && (selected.kind === 'plugins' || selectedSkill?.plugin_id)
    ? installed.get(selected.plugin.id) : undefined
  const updateTarget = selectedPack ?? selectedSkill
  const hasSkillUpdate = selected?.plugin?.sha256 && updateTarget?.marketplace
    && selected.plugin.sha256 !== updateTarget.marketplace.sha256
    && (!selectedPack || !selected.plugin.servers.length && !selectedPack.mcp_server_ids?.length)
  const updateSkills = () => void act(async () => {
    if (!selected?.plugin || !updateTarget) return
    if (selectedPack) await api.installCatalogPlugin(selected.plugin.id, selectedPack.version)
    else if (selected.skill) await api.installCatalogSkill(selected.plugin.id, selected.skill.key, updateTarget.version)
    await onChanged()
    setNotice(`已更新「${updateTarget.name}」，新任务可使用新版技能。`)
  })
  return <>
    <div className="store-layout">
    <MarketNavigation tab={tab} description={descriptions[tab]} onNavigate={onNavigate} search={{ query, onQuery: setQuery }} disabled={busy}>
      {tab !== 'featured' && <button className="store-button" onClick={() => onNavigate(tab === 'mcp'
        ? { kind: 'extensions', section: 'connections' } : libraryView(tab === 'skills' ? 'skill' : 'plugin'))}>
        <SlidersHorizontal size={15}/>{tab === 'skills' ? '打开技能库' : tab === 'mcp' ? '管理 MCP' : '已安装插件'}
      </button>}
    </MarketNavigation>
    {tab === 'featured' && catalog && !needle && <Showcase catalog={catalog} onOpen={open}/>}
    {tab !== 'featured' && <div className="store-filters" role="group" aria-label="按类别筛选">{['全部', ...tabsCategories].map(name =>
      <button key={name} aria-pressed={name === category} onClick={() => setCategory(name)}>{name}</button>)}</div>}
    {!!packs.length && <section className="store-group">
      <h2>随附技能包</h2>
      <div className="store-pack-links">{packs.map(({ pack, total, shown }) => <button key={pack.id}
        onClick={() => onNavigate({ kind: 'extensions', section: 'installed-skills', skillSource: 'pack:' + pack.id })}>
        <Blocks size={20}/><span><strong>{pack.label}</strong><small>{total} 个技能 · 已启用 {shown.filter(skill => skill.enabled).length} 个</small></span><ChevronRight size={16}/>
      </button>)}</div>
    </section>}
    {error && !selected && <Failure error={error}/>}
    {notice && <p className="store-notice" role="status"><Check size={15}/>{notice}</p>}
    {loadingCatalog ? <Loading/> : !groups.length && !packs.length ? <div className="store-no-results"><Search size={24}/><strong>没有找到匹配的{tab === 'featured' ? '扩展' : tabs[tab]}</strong>
      <button onClick={() => { setQuery(''); setCategory('全部') }}>清除筛选</button></div> : groups.map(({ name, rows, more }) => <section className="store-group" key={name}>
      <div className="store-group-heading"><h2>{name}</h2>{more && <button aria-label={'查看全部' + tabs[more]} onClick={() => onNavigate(marketView(more))}>查看全部<ChevronRight size={14}/></button>}</div>
      <div className="store-grid">{rows.map(entry => {
        const action = label(entry)
        return <article className="store-row" key={entry.id}>
          <button className="store-row-open" title={entry.name} onClick={() => open(entry.id)}>
            <Mark name={entry.name} plugin={entry.plugin}/><span><strong>{entry.name}</strong><small>{entry.description}</small></span></button>
          <button className="store-button row-action" disabled={busy || loadingLibrary} aria-label={action + ' ' + entry.name} onClick={() => run(entry)}>{actionIcon(action)}{action}</button>
        </article>
      })}</div>
    </section>)}
    </div>
    {selected && <Modal className="store-detail" wide onClose={() => { if (!busy) setDetail(null) }}
      title={<div className="store-detail-heading"><Mark name={selected.name} plugin={selected.plugin}/><div><strong>{selected.name}</strong><small>{tabs[selected.kind]} · {selected.author} · OpenAI 插件目录</small></div></div>}
      footer={<>{notice && <span className="store-footer-notice" role="status">{notice}</span>}
        {hasSkillUpdate && <button className="store-button" disabled={busy || loadingLibrary} onClick={updateSkills}>
          {selectedPack ? '更新整包技能' : '更新技能'}</button>}
        {!selected.plugin.sha256 ? <span className="store-inactive"><CircleAlert size={15}/>需要 Codex 宿主</span>
        : <button className="store-button solid" disabled={busy || loadingLibrary} onClick={() => detailLabel === '使用' && selected.kind === 'plugins'
          ? run(selected, selected.prompts[0] || selected.description) : run(selected)}>
          {busy ? <LoaderCircle size={15} className="spin"/> : actionIcon(detailLabel)}{detailLabel === '安装' ? '安装' + tabs[selected.kind] : detailLabel}</button>}</>}>
      {error && <Failure error={error}/>}
      <p className="store-description">{selected.description}</p>
      {!!selected.skill?.engines?.length && <p>适用引擎　{selected.skill.engines.map(engineShort).join('、')}</p>}
      {selected.skill?.suggested_dimension && <p>新项目默认维度　{selected.skill.suggested_dimension.toUpperCase()}</p>}
      {!!selected.skill?.roles?.length && <p>适用专家　{selected.skill.roles.map(id => roleName(roles, id)).join('、')}</p>}
      {hasSkillUpdate && selectedSkill?.marketplace?.locally_modified && <p>更新将载入目录中的正文，本地编辑的版本可在技能历史中查看。</p>}
      {selected.prompts.length > 0 && selected.plugin.sha256 && selected.kind !== 'mcp' && (selected.kind === 'skills' || selected.plugin.skills.length > 0) && <div className="store-examples"><h3><Lightbulb size={15}/>试试这样用？</h3>
        {selected.prompts.map(prompt => <button key={prompt} disabled={busy || loadingLibrary} onClick={() => run(selected, prompt)}>
          <span><Mark small name={selected.name} plugin={selected.plugin}/>{selected.name}</span>{prompt}</button>)}
      </div>}
      {selected.kind === 'plugins' && !!selected.plugin.skills.length && <details className="store-includes" open={detailLabel === '使用' || undefined}><summary>包含 {selected.plugin.skills.length} 项技能</summary>
        <ul>{selected.plugin.skills.map(s => {
          const method = skillIndex.get(selected.plugin.id + '/' + s.key)
          return <li key={s.key}>{method?.enabled ? <button disabled={busy} onClick={() => onUse(chosenPrompt || s.prompts[0] || '', method)}>{s.name}<ChevronRight size={12}/></button> : s.name}</li>
        })}</ul></details>}
      {selected.plugin && !!selected.plugin.servers.length && <div className="store-adaptation">{selected.plugin.servers.map(s => <p key={s.key}><Plug size={13}/>{s.key} · {s.url ?? [s.command, ...s.args ?? []].join(' ')}</p>)}</div>}
      {selected.plugin && <div className="store-adaptation">{selected.plugin.notes.map(note => <p key={note}>{note}</p>)}
        <small>v{selected.plugin.version}{selected.plugin.license && ' · ' + selected.plugin.license}</small>
        <a href={source + '/tree/main/plugins/' + selected.plugin.id} target="_blank" rel="noreferrer">插件来源 <ExternalLink size={11}/></a></div>}
    </Modal>}
  </>
}
