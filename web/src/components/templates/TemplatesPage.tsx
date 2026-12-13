import { useCallback, useEffect, useMemo, useState } from 'react'
import { BadgeCheck, CopyPlus, Gamepad2, Layers, LayoutGrid, LayoutTemplate, Play, RefreshCw, SlidersHorizontal, Trash2, UserRound, X } from 'lucide-react'
import { errMsg } from '../../api'
import { templateApi, templateSize, type GameTemplate } from '../../template-api'
import type { Dimension, EngineId, Project } from '../../types'
import { engineShort, useToast } from '../../ui'
import { useConfirm } from '../shared/ConfirmDialog'
import LibraryTabs from '../shared/LibraryTabs'
import Modal from '../shared/Modal'
import StudioPageHeading from '../shared/StudioPageHeading'
import StudioSearch from '../shared/StudioSearch'
import TemplateCover from '../home/TemplateCover'
import { RemixDialog } from '../home/TemplateShelf'
import '../home/game-templates.css'
import './templates-page.css'

const ORIGINS = [
  { id: 'all', label: '全部', icon: LayoutGrid },
  { id: 'builtin', label: '官方精选', icon: BadgeCheck },
  { id: 'mine', label: '我的模板', icon: UserRound },
] as const
type OriginFilter = typeof ORIGINS[number]['id']
const COMMON_GAMEPLAY_TAGS = ['益智', '资源经营', '分支叙事', '竖屏休闲', '策略防守', '探索']

export default function TemplatesPage({ busy, onCreated }: {
  busy: boolean
  onCreated: (project: Project, prompt?: string) => void
}) {
  const confirm = useConfirm()
  const notify = useToast()
  const [templates, setTemplates] = useState<GameTemplate[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [origin, setOrigin] = useState<OriginFilter>('all')
  const [engine, setEngine] = useState<EngineId | 'all'>('all')
  const [dimension, setDimension] = useState<Dimension | 'all'>('all')
  const [tag, setTag] = useState<string>('all')
  const [query, setQuery] = useState('')
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [remixing, setRemixing] = useState<GameTemplate | null>(null)
  const [previewed, setPreviewed] = useState<GameTemplate | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const [removing, setRemoving] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setTemplates(await templateApi.list())
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    let current = true
    setPreviewUrl('')
    setPreviewError('')
    if (previewed) {
      void templateApi.preview(previewed.id)
        .then(result => { if (current) setPreviewUrl(result.url) })
        .catch(e => { if (current) setPreviewError(errMsg(e)) })
    }
    return () => { current = false }
  }, [previewed, previewAttempt])

  const remove = async (template: GameTemplate) => {
    if (!await confirm(`移除模板「${template.name}」？原项目和已复制的新项目都会保留。`)) return
    setRemoving(template.id)
    try {
      await templateApi.remove(template.id)
      setTemplates(current => current?.filter(item => item.id !== template.id) ?? [])
      notify('模板已移除，已有项目保留。')
    } catch (e) {
      notify(errMsg(e))
    } finally {
      setRemoving('')
    }
  }

  const counts = useMemo(() => {
    const list = templates ?? []
    const builtin = list.filter(item => item.is_builtin).length
    return { all: list.length, builtin, mine: list.length - builtin }
  }, [templates])

  const availableEngines = useMemo(() => {
    const set = new Set<EngineId>()
    for (const item of templates ?? []) set.add(item.engine)
    return Array.from(set)
  }, [templates])

  const availableTags = useMemo(() => {
    const freq = new Map<string, number>()
    for (const item of templates ?? []) {
      if (origin === 'builtin' && !item.is_builtin) continue
      if (origin === 'mine' && item.is_builtin) continue
      for (const t of item.tags) freq.set(t, (freq.get(t) ?? 0) + 1)
    }
    return Array.from(freq.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN'))
      .map(([name]) => name)
  }, [templates, origin])
  const quickTags = COMMON_GAMEPLAY_TAGS.filter(name => availableTags.includes(name))

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (templates ?? []).filter(item => {
      if (origin === 'builtin' && !item.is_builtin) return false
      if (origin === 'mine' && item.is_builtin) return false
      if (engine !== 'all' && item.engine !== engine) return false
      if (dimension !== 'all' && item.dimension !== dimension) return false
      if (tag !== 'all' && !item.tags.includes(tag)) return false
      if (!q) return true
      return `${item.name} ${item.description} ${item.tags.join(' ')} ${engineShort(item.engine)} ${item.dimension}`.toLowerCase().includes(q)
    })
  }, [templates, origin, engine, dimension, tag, query])

  const activeFilters = [
    { key: 'engine', value: engine !== 'all' ? engineShort(engine) : '', clear: () => setEngine('all') },
    { key: 'dimension', value: dimension !== 'all' ? dimension.toUpperCase() : '', clear: () => setDimension('all') },
    { key: 'tag', value: tag !== 'all' && !quickTags.includes(tag) ? tag : '', clear: () => setTag('all') },
  ].filter(filter => filter.value)
  const hasActiveFilters = activeFilters.length > 0 || tag !== 'all' || !!query.trim()
  const resetFilters = () => {
    setEngine('all')
    setDimension('all')
    setTag('all')
    setQuery('')
  }

  return (
    <section className="studio-library-page library-browser templates-page" aria-label="模板库" tabIndex={0}>
      <StudioPageHeading
        icon={LayoutTemplate}
        title="模板库"
        description="从模板创建独立项目，HTML5 可试玩。"
      >
        <button className="text-button library-refresh" onClick={load} disabled={loading} aria-label="刷新模板库" title="刷新模板库">
          <RefreshCw size={14} className={loading ? 'spin' : ''} /> <span>刷新</span>
        </button>
      </StudioPageHeading>

      <div className="library-toolbar templates-toolbar">
        <LibraryTabs label="模板来源" items={ORIGINS} counts={counts} value={origin}
          onChange={id => { if (id !== origin) { setOrigin(id); setTag('all') } }} />

        <div className="library-tools templates-search-tools">
          <StudioSearch label="搜索模板" placeholder="搜索名称、玩法或引擎" value={query} onChange={setQuery} />
          <button type="button" className="secondary templates-filter-toggle" aria-label="筛选" aria-expanded={filtersOpen}
            aria-controls="template-filter-options" onClick={() => setFiltersOpen(open => !open)}>
            <SlidersHorizontal size={15} aria-hidden="true" /> <span>筛选</span>
            {activeFilters.length > 0 && <span className="count">{activeFilters.length}</span>}
          </button>
        </div>
      </div>

      {templates && !error && (
        <div className="library-results templates-quick-filters" role="group" aria-label="常用玩法与已选筛选">
          {quickTags.length > 0 && <span className="templates-quick-label">常用玩法</span>}
          {quickTags.map(name => (
            <button key={name} className="filter-pill" type="button" aria-pressed={tag === name}
              onClick={() => setTag(tag === name ? 'all' : name)}>{name}</button>
          ))}
          {activeFilters.map(filter => (
            <button key={filter.key} type="button" className="filter-pill is-selected" onClick={filter.clear}
              aria-label={`取消筛选：${filter.value}`}><span>{filter.value}</span><X size={12} /></button>
          ))}
          {hasActiveFilters && <button type="button" className="text-button" onClick={resetFilters}>重置筛选</button>}
          <span role="status">{filtered.length} 个模板</span>
        </div>
      )}
      <div id="template-filter-options" className="templates-filters" hidden={!filtersOpen}>
        <label>引擎
          <select value={engine} onChange={e => setEngine(e.target.value as EngineId | 'all')}>
            <option value="all">全部引擎</option>
            {availableEngines.map(id => <option key={id} value={id}>{engineShort(id)}</option>)}
          </select>
        </label>
        <label>维度
          <select value={dimension} onChange={e => setDimension(e.target.value as Dimension | 'all')}>
            <option value="all">全部维度</option><option value="2d">2D</option><option value="3d">3D</option>
          </select>
        </label>
        <label>标签
          <select value={tag} onChange={e => setTag(e.target.value)}>
            <option value="all">全部标签</option>
            {availableTags.map(name => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
      </div>

      {error ? (
        <p className="template-error" role="alert">
          {error}
          <button className="text-button" onClick={load}>重试</button>
        </p>
      ) : templates === null ? (
        <p className="muted" role="status">正在读取模板库…</p>
      ) : filtered.length === 0 ? (
        <div className="library-empty templates-empty">
          <Layers size={28} strokeWidth={1.5} aria-hidden="true" />
          <strong>{origin === 'mine' && counts.mine === 0 ? '还没有保存自己的创作模板' : '没有符合条件的模板'}</strong>
          <p>
            {origin === 'mine' && counts.mine === 0
              ? '项目通过验收后，可在项目页点击「保存为模板」，方便后续复用工程与 Skill。'
              : '试试切换来源、清除筛选或换个关键词搜索。'}
          </p>
          {origin === 'mine' && counts.mine === 0
            ? <button className="secondary" onClick={() => { resetFilters(); setOrigin('builtin') }}>浏览官方模板</button>
            : <button className="secondary" onClick={() => { resetFilters(); setOrigin('all') }}>查看全部模板</button>}
        </div>
      ) : (
        <div className="templates-page-grid">
          {filtered.map(template => (
            <article className="template-card" key={template.id}>
              <div className="template-card-cover">
                <Gamepad2 size={48} strokeWidth={1.3} aria-hidden="true" />
                <TemplateCover path={template.cover_url} />
                {template.engine === 'web' && (
                  <button className="template-play" disabled={busy || !!removing}
                    aria-label={`试玩模板「${template.name}」`} onClick={() => setPreviewed(template)}>
                    <span><Play size={13} fill="currentColor" /> 试玩</span>
                  </button>
                )}
              </div>
              <div className="template-card-top">
                <h3 title={template.name}>{template.name}</h3>
                {template.is_builtin && <span className="template-verified" title="官方精选" aria-label="官方精选" role="img"><BadgeCheck size={16} /></span>}
                <span className="template-engine">{engineShort(template.engine)} · {template.dimension.toUpperCase()}</span>
                {!template.is_builtin && (
                  <button
                    className="icon-button tiny"
                    title={`移除模板「${template.name}」`}
                    aria-label={`移除模板「${template.name}」`}
                    disabled={!!removing || busy}
                    onClick={() => void remove(template)}
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </div>
              <p title={template.description}>{template.description}</p>
              <div className="template-tags" title={template.tags.join(' · ')}>
                {template.tags.slice(0, 4).map(name => <span key={name}>{name}</span>)}
                {template.tags.length > 4 && <span>+{template.tags.length - 4}</span>}
              </div>
              <div className="template-card-actions">
                <small>
                  {template.file_count} 个文件 · {templateSize(template.size)}
                  {template.skills.length > 0 && <span> · {template.skills.length} 个 Skill</span>}
                </small>
                <button
                  className="primary"
                  disabled={busy || !!removing}
                  aria-label={`使用模板「${template.name}」`}
                  onClick={() => setRemixing(template)}
                >
                  <CopyPlus size={14} /> 做同款
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {remixing && (
        <RemixDialog
          key={remixing.id}
          template={remixing}
          onClose={() => setRemixing(null)}
          onCreated={(project, prompt) => {
            setRemixing(null)
            notify(prompt ? `${engineShort(project.engine)} 工程已创建，制作需求已填好。` : '独立项目已创建。')
            onCreated(project, prompt)
          }}
        />
      )}

      {previewed && (
        <Modal
          wide
          title={previewed.name}
          className="template-modal"
          onClose={() => setPreviewed(null)}
          footer={
            <>
              <span className="muted">试玩固定版本，不创建新项目。</span>
              <button className="primary" onClick={() => { setRemixing(previewed); setPreviewed(null) }}>
                <CopyPlus size={15} /> 做同款
              </button>
            </>
          }
        >
          <div className="template-preview">
            {previewUrl ? (
              <iframe
                src={previewUrl}
                title={`${previewed.name}模板试玩`}
                sandbox="allow-scripts allow-same-origin allow-pointer-lock"
                referrerPolicy="no-referrer"
                allow="autoplay; fullscreen; gamepad"
                allowFullScreen
              />
            ) : (
              <p role="status">{previewError || '正在准备试玩…'}</p>
            )}
          </div>
          <div className="template-action-row">
            <p className="muted">{previewed.controls ?? previewed.description}</p>
            <button className="text-button" onClick={() => setPreviewAttempt(v => v + 1)}>
              <RefreshCw size={14} /> 重新加载
            </button>
          </div>
        </Modal>
      )}
    </section>
  )
}
