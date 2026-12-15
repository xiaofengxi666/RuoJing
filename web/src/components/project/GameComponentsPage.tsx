import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowUpCircle, Blocks, Check, Compass, Download, FileJson2, Gem, Link2, LoaderCircle, MonitorPlay, PanelsTopLeft, Play, Search, Settings2, Shield, Sparkles, Trash2, Upload } from 'lucide-react'
import { api, errMsg } from '../../api'
import { emptyDoc, projectGameNode } from '../../canvas'
import { hasDesignEdits, readDrafts } from '../../canvas-reliability'
import { COMPONENT_SERIES, MAX_PROJECT_COMPONENTS, compareVersions, hasSeriesTag, matchesComponentQuery, mergeCatalog, sameSelection, withComponentReference } from '../../game-components'
import type { Asset, GameComponent, InstalledGameComponent, Project } from '../../types'
import StudioPageHeading from '../shared/StudioPageHeading'
import ComponentDemo from './ComponentDemo'
import './game-components.css'

const CATEGORY_LABEL: Record<GameComponent['category'], string> = {
  ui: '界面', gameplay: '玩法', combat: '战斗', progression: '养成', effects: '特效', system: '系统',
}
const CATEGORY_ICON = { ui: PanelsTopLeft, gameplay: Compass, combat: Shield, progression: Gem, effects: Sparkles, system: Settings2 }
const covers = import.meta.glob<string>('./component-previews/*.webp', { eager: true, query: '?url', import: 'default' })

function catalogPriority(item: GameComponent) {
  if (!item.preview) return 0
  return hasSeriesTag(item) ? 2 : 1
}

type Props = {
  projects: Project[]
  initialPid: string | null
  onOpenCanvas: (pid: string) => void
  onStartAgent: (pid: string, prompt: string) => void
}

function effectSheet(asset: Asset) {
  return asset.meta.pixel_effect as { name?: string; effect_id?: string } | undefined
}

export default function GameComponentsPage({ projects, initialPid, onOpenCanvas, onStartAgent }: Props) {
  const [projectId, setProjectId] = useState(() => initialPid && projects.some(project => project.id === initialPid) ? initialPid : projects[0]?.id ?? '')
  const [catalog, setCatalog] = useState<GameComponent[]>([])
  const [bundled, setBundled] = useState<readonly GameComponent[]>([])
  const [demo, setDemo] = useState<GameComponent | null>(null)
  const [installed, setInstalled] = useState<InstalledGameComponent[]>([])
  const [assets, setAssets] = useState<Asset[]>([])
  const [effectSelection, setEffectSelection] = useState<Record<string, string[]>>({})
  const [loading, setLoading] = useState(true)
  const [projectLoading, setProjectLoading] = useState(false)
  const [busyId, setBusyId] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<GameComponent['category'] | ''>('')
  const [scope, setScope] = useState<'all' | typeof COMPONENT_SERIES[number] | 'installed'>('all')
  const fileInput = useRef<HTMLInputElement>(null)
  const activePid = useRef(projectId)
  activePid.current = projectId
  const selectedProject = projects.find(project => project.id === projectId)
  const installedById = useMemo(() => new Map(installed.map(item => [item.id, item])), [installed])
  const effectAssets = useMemo(() => assets.filter(asset => !!effectSheet(asset)), [assets])
  const categories = useMemo(() => [...new Set(catalog.map(component => component.category))], [catalog])
  const visibleCatalog = useMemo(() => catalog.filter(component =>
    (scope === 'all' || (scope === 'installed' ? installedById.has(component.id) : component.tags.includes(scope)))
    && (!category || component.category === category) && matchesComponentQuery(component, query)), [catalog, category, installedById, query, scope])
  const atLimit = installed.length >= MAX_PROJECT_COMPONENTS

  useEffect(() => {
    if (projectId || !projects.length) return
    setProjectId(initialPid && projects.some(project => project.id === initialPid) ? initialPid : projects[0].id)
  }, [initialPid, projectId, projects])

  useEffect(() => {
    let live = true
    api.gameComponents()
      .then(items => {
        if (!live) return
        setBundled(items)
        setCatalog(current => mergeCatalog([...items].sort((a, b) => catalogPriority(b) - catalogPriority(a)), current))
      })
      .catch(failure => { if (live) setError(errMsg(failure)) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    setError(''); setNotice('')
    setInstalled([]); setAssets([]); setEffectSelection({})
    if (!projectId) { setProjectLoading(false); return }
    setProjectLoading(true)
    Promise.all([api.projectGameComponents(projectId), api.assets(projectId)])
      .then(([items, projectAssets]) => {
        if (!live) return
        setInstalled(items)
        setAssets(projectAssets)
        setEffectSelection(Object.fromEntries(items.map(item => [item.id, item.effect_asset_ids])))
      })
      .catch(failure => { if (live) setError(errMsg(failure)) })
      .finally(() => { if (live) setProjectLoading(false) })
    return () => { live = false }
  }, [projectId])

  // Installed components that the catalog lacks (or only has in an older version) are read from the project's own manifest.
  // Waits for the catalog so built-in components are not fetched again; failed manifests leave the catalog unchanged, so this does not loop.
  useEffect(() => {
    if (loading || !projectId) return
    const missing = installed.filter(item => {
      const known = catalog.find(component => component.id === item.id)
      return !known || compareVersions(known.version, item.version) < 0
    })
    if (!missing.length) return
    let live = true
    Promise.all(missing.map(item => api.projectGameComponentManifest(projectId, item.id).catch(() => null)))
      .then(manifests => {
        if (live) setCatalog(current => mergeCatalog(current, manifests.filter((item): item is GameComponent => !!item)))
      })
    return () => { live = false }
  }, [catalog, installed, loading, projectId])

  /** Put a reference note for the component on the project canvas. Returns a sentence for the notice. */
  const addCanvasReference = async (pid: string, component: InstalledGameComponent) => {
    if (readDrafts(localStorage, pid).some(hasDesignEdits)) return '画布有未保存的修改，请在画布「库」面板中手动插入组件引用。'
    try {
      const saved = await api.canvas(pid)
      // A project that never opened its canvas gets the same starter game node the canvas page would create.
      const project = projects.find(item => item.id === pid)
      const base = saved.doc ?? { ...emptyDoc(), nodes: project?.description?.trim() ? [projectGameNode(project)] : [] }
      const next = withComponentReference(base, component, effectAssets)
      if (!next) return ''
      await api.saveCanvas(pid, next, saved.revision)
      return component.preview ? '画布中已放入组件节点，可在画布上预览和调参。' : '画布中已放入组件引用节点。'
    } catch (failure) {
      return `组件引用未能写入画布（${errMsg(failure)}），可在画布「库」面板中手动插入。`
    }
  }

  const install = async (component: GameComponent) => {
    if (!projectId || !selectedProject) return
    const pid = projectId
    const previous = installedById.get(component.id)
    setBusyId(component.id); setError(''); setNotice('')
    try {
      const result = await api.installGameComponent(pid, component, effectSelection[component.id] ?? previous?.effect_asset_ids ?? [])
      if (activePid.current !== pid) return
      setInstalled(result.items)
      setEffectSelection(current => ({ ...current, [component.id]: result.component.effect_asset_ids }))
      const canvasNote = await addCanvasReference(pid, result.component)
      if (activePid.current !== pid) return
      setNotice((!previous ? `「${component.name}」已写入 ${selectedProject.name}。`
        : previous.version !== component.version ? `「${component.name}」已从 v${previous.version} 更新到 v${component.version}，旧版本源码仍保留在工程中。`
          : `「${component.name}」的特效关联已保存。`) + canvasNote)
    } catch (failure) { if (activePid.current === pid) setError(errMsg(failure)) } finally { setBusyId('') }
  }

  const importPackage = async (file: File) => {
    setError(''); setNotice('')
    try {
      if (file.size > 1_000_000) throw new Error('组件 JSON 文件不能超过 1 MB。')
      const raw: unknown = JSON.parse(await file.text())
      if (!raw || typeof raw !== 'object' || Array.isArray(raw) || !Array.isArray((raw as { files?: unknown }).files)) {
        throw new Error('文件内容不是有效的游戏组件清单。')
      }
      const imported = await api.validateGameComponent(raw)
      // Importing an unchanged export should keep its cover and interactive demo.
      // Only run the catalog's original module, never the imported file.
      const original = bundled.find(item => item.id === imported.id)
      const component = original && JSON.stringify(original) === JSON.stringify(imported) ? original : imported
      setCatalog(current => [component, ...current.filter(item => item.id !== component.id)])
      setScope('all'); setQuery(''); setCategory('')
      setNotice(`已读取「${component.name || component.id}」，检查兼容信息后可安装到项目。`)
    } catch (failure) { setError(errMsg(failure)) }
  }

  const exportPackage = (component: GameComponent) => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(component, null, 2)], { type: 'application/json' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `${component.id}-${component.version}.json`
    anchor.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  const remove = async (component: InstalledGameComponent) => {
    if (!projectId) return
    const pid = projectId
    setBusyId(component.id); setError(''); setNotice('')
    try {
      const result = await api.removeGameComponent(pid, component.id)
      if (activePid.current !== pid) return
      setInstalled(result.items)
      setEffectSelection(current => {
        const next = { ...current }
        delete next[component.id]
        return next
      })
      setNotice(`「${component.name}」已从项目组件清单移除，源码文件仍保留在工程中。`)
    } catch (failure) { if (activePid.current === pid) setError(errMsg(failure)) } finally { setBusyId('') }
  }

  const startAgent = (component: InstalledGameComponent) => {
    if (!projectId) return
    onStartAgent(projectId,
      `请在当前游戏中接入组件「${component.name}」(${component.id}@${component.version})。阅读 ${component.manifest_path} 和组件源码，遵循组件接口及其接入说明。`)
  }

  const toggleEffect = (componentId: string, assetId: string, checked: boolean) => {
    setEffectSelection(current => {
      const values = new Set(current[componentId] ?? installedById.get(componentId)?.effect_asset_ids ?? [])
      if (checked) values.add(assetId)
      else values.delete(assetId)
      return { ...current, [componentId]: [...values] }
    })
  }

  return <section className="preferences-page game-components-page" aria-labelledby="game-components-title">
    <StudioPageHeading id="game-components-title" icon={Blocks} title="游戏组件" description="试用内置组件，安装到项目后可在画布中调参和拼装页面。">
      <input ref={fileInput} type="file" accept=".json,application/json" hidden onChange={event => {
        const file = event.target.files?.[0]
        event.target.value = ''
        if (file) void importPackage(file)
      }}/>
      <button className="btn" onClick={() => fileInput.current?.click()}><Upload size={15}/>导入组件 JSON</button>
    </StudioPageHeading>

    <div className="game-components-toolbar">
      <label className="game-components-project"><span>目标项目</span>
        <select aria-label="目标项目" value={projectId} onChange={event => {
          if (scope === 'installed' && !event.target.value) setScope('all')
          setProjectId(event.target.value)
        }}>
          <option value="">选择一个游戏项目</option>
          {projects.map(project => <option value={project.id} key={project.id}>{project.name} · {project.engine}</option>)}
        </select>
      </label>
      <label className="game-components-search"><span>搜索</span>
        <span className="game-components-search-field"><Search size={15} aria-hidden/>
          <input type="search" aria-label="搜索组件" placeholder="名称、ID、标签，例如灯港" value={query} onChange={event => setQuery(event.target.value)}/>
        </span>
      </label>
      {categories.length > 1 && <label className="game-components-project game-components-category"><span>分类</span>
        <select aria-label="组件分类" value={category} onChange={event => setCategory(event.target.value as GameComponent['category'] | '')}>
          <option value="">全部分类</option>
          {categories.map(value => <option value={value} key={value}>{CATEGORY_LABEL[value] ?? value}</option>)}
        </select>
      </label>}
    </div>

    {!!catalog.length && <div className="game-components-scopes" role="group" aria-label="组件范围">
      <button type="button" aria-pressed={scope === 'all'} onClick={() => setScope('all')}>全部组件 <span>{catalog.length}</span></button>
      {COMPONENT_SERIES.map(series => {
        const count = catalog.filter(item => item.tags.includes(series)).length
        const Icon = series === '潮痕防线' ? Shield : Sparkles
        return count > 0 && <button type="button" key={series} aria-pressed={scope === series} onClick={() => setScope(series)}>
          <Icon size={14}/>{series} <span>{count}</span>
        </button>
      })}
      {selectedProject && <button type="button" aria-pressed={scope === 'installed'} onClick={() => setScope('installed')}>
        已安装 {projectLoading ? <LoaderCircle size={13} className="spin"/> : <span>{installed.length} / {MAX_PROJECT_COMPONENTS}</span>}
      </button>}
    </div>}

    {notice && <p className="game-components-notice" role="status"><Check size={15}/>{notice}</p>}
    {error && <p className="game-components-error" role="alert">{error}</p>}
    {!projects.length && <p className="game-components-empty">先创建或打开游戏项目，再把组件安装到工程中。</p>}

    <div className="game-components-grid" aria-label="组件目录">
      {visibleCatalog.map(component => {
        const Icon = CATEGORY_ICON[component.category]
        const canTry = !!component.preview && bundled.includes(component)
        const cover = canTry ? covers[`./component-previews/${component.id}.webp`] : undefined
        const existing = installedById.get(component.id)
        const compatible = !!selectedProject && (component.engines.includes('*') || component.engines.includes(selectedProject.engine))
        const missingDependencies = component.dependencies.filter(id => !installedById.has(id))
        const dependents = installed.filter(item => item.dependencies?.includes(component.id))
        const versionOrder = existing ? compareVersions(component.version, existing.version) : 0
        const selectedEffects = effectSelection[component.id] ?? existing?.effect_asset_ids ?? []
        const effectsChanged = !!existing && !sameSelection(selectedEffects, existing.effect_asset_ids)
        const blockedByLimit = !existing && atLimit
        const canInstall = compatible && !missingDependencies.length && !blockedByLimit && !projectLoading && versionOrder >= 0
          && (!existing || versionOrder > 0 || effectsChanged)
        const actionLabel = !existing ? '安装到项目' : versionOrder > 0 ? `更新到 v${component.version}` : '保存特效关联'
        return <article className="game-component-card" key={component.id} data-component={component.id}>
          {cover && <button type="button" className="game-component-cover game-component-try" data-scene={hasSeriesTag(component)}
            aria-label={`试用${component.name}`} onClick={() => setDemo(component)}>
            <img loading="lazy" src={cover} alt="" />
            <span><MonitorPlay size={14}/>试用</span>
          </button>}
          <header className="game-component-card-head">
            <span className="game-component-icon"><Icon size={19}/></span>
            <div className="game-component-title"><h2>{component.name}</h2><p>{CATEGORY_LABEL[component.category]} · {component.engines.map(engine => engine === '*' ? '通用引擎' : engine).join('、')} · v{component.version}</p></div>
            {existing && (versionOrder > 0
              ? <span className="game-component-installed update"><ArrowUpCircle size={13}/>可更新 · 已装 v{existing.version}</span>
              : <span className="game-component-installed"><Check size={13}/>已安装{versionOrder < 0 && ` v${existing.version}`}</span>)}
          </header>
          <p className="game-component-description">{component.description}</p>
          {component.dependencies.length > 0 && <p className="game-component-dependencies">依赖：{component.dependencies.join('、')}{missingDependencies.length > 0 && ' · 尚未安装'}</p>}
          {!cover && <ul className="game-component-features">{component.features.slice(0, 5).map(feature => <li key={feature}>{feature}</li>)}</ul>}
          <details className="game-component-details">
            <summary><FileJson2 size={14}/>{cover ? '功能、接口与文件' : '接口与文件'}</summary>
            <p>{component.id} · {component.license}</p>
            {cover && <ul className="game-component-features">{component.features.map(feature => <li key={feature}>{feature}</li>)}</ul>}
            <ul>{component.interfaces.map(item => <li key={item}>{item}</li>)}</ul>
            <p>{component.files.map(file => file.path).join(' · ')}</p>
            <p>{component.agent_instructions}</p>
          </details>

          {!!effectAssets.length && <details className="game-component-links"><summary><Link2 size={14}/>关联项目特效{selectedEffects.length > 0 && ` · ${selectedEffects.length}`}</summary>
          <fieldset className="game-component-effects">
            <legend><Link2 size={14}/>关联项目特效</legend>
            {component.id === 'effect-player' && <small>新建节点使用首个勾选的图集。已有节点可在画布中切换精灵图。</small>}
            {effectAssets.map(asset => {
              const sheet = effectSheet(asset)
              return <label key={asset.id}>
                <input type="checkbox" checked={selectedEffects.includes(asset.id)} disabled={!selectedProject}
                  onChange={event => toggleEffect(component.id, asset.id, event.target.checked)}/>
                <span>{sheet?.name || asset.name}</span><small>{sheet?.effect_id || asset.id}</small>
              </label>
            })}
          </fieldset></details>}

          <footer className="game-component-actions">
            {canTry && !cover && <button className="btn game-component-try" aria-label={`试用${component.name}`} onClick={() => setDemo(component)}>
              <MonitorPlay size={14}/>试用
            </button>}
            <button className="btn primary" disabled={!canInstall || !!busyId} onClick={() => void install(component)}>
              {busyId === component.id ? <LoaderCircle size={14} className="spin"/> : versionOrder > 0 ? <ArrowUpCircle size={14}/> : existing ? <Check size={14}/> : <Blocks size={14}/>}
              {actionLabel}
            </button>
            {existing && <>
              <button className="btn" disabled={!!busyId} onClick={() => startAgent(existing)}><Play size={14}/>让 Agent 接入</button>
              <button className="btn" onClick={() => onOpenCanvas(projectId)}>画布</button>
              <button className="icon-button" aria-label={`从项目清单移除${existing.name}`}
                title={dependents.length ? `被${dependents.map(item => item.name).join('、')}依赖` : '从项目组件清单移除'}
                disabled={!!busyId || !!dependents.length} onClick={() => void remove(existing)}><Trash2 size={15}/></button>
            </>}
            <button className="icon-button" aria-label={`导出${component.name} JSON`} title="导出组件 JSON" onClick={() => exportPackage(component)}><Download size={15}/></button>
            {!compatible && selectedProject && <small>该组件不支持当前项目引擎</small>}
            {compatible && missingDependencies.length > 0 && <small>请先安装依赖：{missingDependencies.join('、')}</small>}
            {compatible && blockedByLimit && <small>每个项目最多安装 {MAX_PROJECT_COMPONENTS} 个组件</small>}
            {existing && versionOrder < 0 && <small>项目中已安装更新的 v{existing.version}，目录版本较旧</small>}
            {existing && dependents.length > 0 && <small>被其他组件依赖，暂不能移除</small>}
          </footer>
        </article>
      })}
      {loading && <p className="game-components-empty"><LoaderCircle size={16} className="spin"/>正在读取组件目录…</p>}
      {!loading && !catalog.length && <p className="game-components-empty">目录暂无组件，可以导入组件 JSON。</p>}
      {!loading && !!catalog.length && !visibleCatalog.length && <p className="game-components-empty">
        {scope === 'installed' && !installed.length ? '该项目还没有安装组件。' : '没有匹配的组件。'}<button className="btn small" onClick={() => { setScope('all'); setQuery(''); setCategory('') }}>清除筛选</button>
      </p>}
    </div>

    {demo && <ComponentDemo component={demo} onClose={() => setDemo(null)} onSelect={setDemo}
      choices={visibleCatalog.filter(item => item.preview && bundled.includes(item))} />}
    {installed.length > 0 && <section className="game-components-installed-list" aria-labelledby="installed-component-title">
      <h2 id="installed-component-title">项目组件清单</h2>
      {installed.map(component => <div className="game-components-installed-row" key={component.id}>
        <div><strong>{component.name}</strong><span>{component.id}@{component.version}</span></div>
        <small>{component.manifest_path}</small>
        <button className="btn small" onClick={() => onOpenCanvas(projectId)}>查看画布</button>
      </div>)}
    </section>}
  </section>
}
