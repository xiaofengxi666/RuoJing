import { useRef } from 'react'
import { ArrowRight, Blocks, Box, Check, CheckCheck, ChevronDown, ChevronRight, CircleDot, FileCode2, FolderCode, Layers3, LoaderCircle, Network, Plus, Puzzle, RefreshCw, Search, Sparkles, UserRound, Users, X } from 'lucide-react'
import { DEVELOPMENT_LABELS, filterDevelopmentDrafts } from '../../development'
import type { DevelopmentFilters, DevelopmentKind, DevelopmentSummary } from '../../development'

export const developmentIcons = { skill: Blocks, expert: Users, plugin: Puzzle }
const kinds = ['skill', 'expert', 'plugin'] as const
const descriptions = {
  skill: '将工作步骤写成专家可调用的制作方法。',
  expert: '组合专家角色，为团队分配职责和技能。',
  plugin: '打包多个技能与画布模板，安装到其他项目。',
}
const steps = ['创建草稿', '编辑与校验', '独立试运行', '安装与分享']

function ResourcePreview({ kind }: { kind: DevelopmentKind }) {
  return <span className="development-type-preview" aria-hidden="true">
    {kind === 'skill' && <span className="development-preview-sheet"><FileCode2 size={19}/><i/><Check size={12}/><i/><Check size={12}/><i/></span>}
    {kind === 'expert' && <span className="development-preview-team"><span><Users size={19}/></span><i/><span><UserRound size={13}/></span><span><UserRound size={13}/></span></span>}
    {kind === 'plugin' && <span className="development-preview-pack"><i><Layers3 size={18}/></i><i><Puzzle size={18}/></i><b><Box size={26} strokeWidth={1.5}/></b></span>}
  </span>
}
const stamp = (value: string) => new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
const projectStatus = (item: DevelopmentSummary) => item.generating
  ? { tone: 'busy', label: '正在生成' }
  : item.installed ? { tone: 'ok', label: '已安装副本' }
    : item.trial_count ? { tone: 'info', label: '已试运行' } : { tone: 'idle', label: '草稿' }

type Props = {
  items: DevelopmentSummary[]
  filters: DevelopmentFilters
  onFilters: (filters: DevelopmentFilters) => void
  loaded: boolean
  ready: boolean
  modelConfigured: boolean
  busy: boolean
  refreshing: boolean
  onCreate: (kind: DevelopmentKind) => void
  onOpen: (id: string) => void
  onRefresh: () => void
}

export default function DevelopmentLibrary({ items, filters, onFilters, loaded, ready, modelConfigured, busy, refreshing, onCreate, onOpen, onRefresh }: Props) {
  const library = useRef<HTMLElement>(null)
  const visible = filterDevelopmentDrafts(items, filters)
  const recent = filterDevelopmentDrafts(items, { kind: 'all', query: '', status: 'all', sort: 'updated' })[0]
  // 一个项目都没有时不算「筛选无结果」，直接给第一次使用的引导。
  const filtered = items.length > 0 && (filters.kind !== 'all' || filters.status !== 'all' || !!filters.query.trim())
  const clear = () => onFilters({ ...filters, kind: 'all', query: '', status: 'all' })
  const showStatus = (status: DevelopmentFilters['status']) => {
    onFilters({ ...filters, kind: 'all', query: '', status })
    library.current?.scrollIntoView({ block: 'start' })
  }

  return <>
    {/* 概览只在已有项目时出现；第一次来时全是 0，没有信息量。 */}
    {recent && <div className="development-overview">
      <div className="development-stats" aria-label="开发项目概览">
        {[{ icon: FolderCode, label: '开发项目', value: items.length, status: 'all' },
          { icon: CheckCheck, label: '已安装', value: items.filter(item => item.installed).length, status: 'installed' },
          { icon: Sparkles, label: '正在生成', value: items.filter(item => item.generating).length, status: 'generating' }].map(({ icon: Icon, label, value, status }) =>
          <button key={status} aria-label={`查看${label}`} onClick={() => showStatus(status as DevelopmentFilters['status'])}>
            <span className="development-stat-icon" aria-hidden="true"><Icon size={17}/></span><strong>{value}</strong><span>{label}</span>
          </button>)}
      </div>
      <button className="development-resume" disabled={busy} onClick={() => onOpen(recent.id)}>
        <span><small>最近更新的项目</small><strong>{recent.name}</strong></span><span>继续开发<ArrowRight size={15}/></span>
      </button>
    </div>}

    <div className="development-section-title"><h2 id="development-create-title">创建能力</h2><span className={`development-model-status${modelConfigured ? ' ready' : ''}`}><i/>{modelConfigured ? 'AI 开发助手已就绪' : '手动编辑模式'}</span></div>
    <div className={`development-types${items.length ? ' compact' : ''}`} role="group" aria-labelledby="development-create-title">{kinds.map(kind => {
      const Icon = developmentIcons[kind]
      const label = `创建${kind === 'skill' ? ' Skill' : DEVELOPMENT_LABELS[kind]}`
      return <button className={`development-type kind-${kind}`} key={kind} disabled={busy || !ready} aria-label={label} onClick={() => onCreate(kind)}>
        {!items.length && <ResourcePreview kind={kind}/>}
        <span className="development-type-body">
          <span className="development-symbol small" aria-hidden="true"><Icon size={18}/></span>
          <strong>{kind === 'skill' ? 'Skill 技能' : DEVELOPMENT_LABELS[kind]}</strong>
          <span className="development-type-text">{descriptions[kind]}</span>
          <Plus className="development-type-add" size={16} aria-hidden="true"/>
        </span>
      </button>
    })}</div>

    <section className="development-library" ref={library} aria-labelledby="development-library-title">
      {/* 总数已在标题和类型筛选上；筛选生效时才在标题旁说明结果，不另占一行。 */}
      <div className="development-library-head"><h2 id="development-library-title"><FolderCode size={18} aria-hidden="true"/>我的开发项目 <span>{items.length}</span></h2>
        <div className="development-library-result"><span role="status">{filtered ? `找到 ${visible.length} 个项目` : ''}</span>{filtered && visible.length > 0 && <button onClick={clear}><X size={12}/>清除筛选</button>}</div>
        <button className="btn small" disabled={busy || refreshing} onClick={onRefresh}><RefreshCw className={refreshing ? 'spin' : ''} size={14}/>{refreshing ? '刷新中…' : '刷新列表'}</button>
      </div>
      {/* 没有任何项目时不摆筛选工具，只留下面的空状态引导。 */}
      {items.length > 0 && <div className="development-library-toolbar">
        <div className="development-filters" aria-label="筛选开发类型">{(['all', ...kinds] as const).map(kind => <button key={kind} aria-pressed={filters.kind === kind} onClick={() => onFilters({ ...filters, kind })}>
          {kind === 'all' ? '全部' : DEVELOPMENT_LABELS[kind]}<span>{kind === 'all' ? items.length : items.filter(item => item.kind === kind).length}</span>
        </button>)}</div>
        <div className="development-library-tools">
          <div className="development-search"><Search size={16} aria-hidden="true"/><input type="search" aria-label="搜索开发项目" placeholder="搜索项目名称或类型…" value={filters.query} onChange={event => onFilters({ ...filters, query: event.target.value })}/>{filters.query && <button aria-label="清除开发项目搜索" onClick={() => onFilters({ ...filters, query: '' })}><X size={14}/></button>}</div>
          <select aria-label="筛选开发状态" value={filters.status} onChange={event => onFilters({ ...filters, status: event.target.value as DevelopmentFilters['status'] })}>
            <option value="all">全部状态</option><option value="generating">正在生成</option><option value="installed">已安装</option><option value="uninstalled">未安装</option><option value="tested">已试运行</option>
          </select><select aria-label="开发项目排序" value={filters.sort} onChange={event => onFilters({ ...filters, sort: event.target.value as DevelopmentFilters['sort'] })}><option value="updated">最近更新</option><option value="name">名称排序</option></select>
        </div>
      </div>}
      <div className="development-projects" aria-busy={refreshing}>{visible.map(item => {
        const Icon = developmentIcons[item.kind], status = projectStatus(item)
        return <button className={`development-project kind-${item.kind}`} key={item.id} disabled={busy} aria-label={`打开开发项目：${item.name}`} onClick={() => onOpen(item.id)}>
          <span className="development-symbol small"><Icon size={19}/></span>
          <span className="development-project-body"><strong title={item.name}>{item.name}</strong><small>{DEVELOPMENT_LABELS[item.kind]}<i/>v{item.revision}{item.trial_count > 0 && <><i/>{item.trial_count} 次试运行</>}<i/><time dateTime={item.updated_at}>{stamp(item.updated_at)} 更新</time></small></span>
          <span className={`development-project-status ${status.tone}`}>{item.generating ? <LoaderCircle className="spin" size={12}/> : <CircleDot size={12}/>}{status.label}</span>
          <ChevronRight className="development-project-arrow" size={16} aria-hidden="true"/>
        </button>
      })}</div>
      {loaded && ready && !visible.length && <div className="development-empty"><span className="development-symbol">{filtered ? <Search size={23}/> : <FolderCode size={23}/>}</span><div>
        <strong>{filtered ? '没有找到匹配的开发项目' : '还没有开发项目'}</strong>
        <p>{filtered ? '换个关键词，或清除筛选查看全部项目。' : '选择上方的能力类型创建草稿，或从已有游戏项目中提炼。'}</p>
        {filtered ? <button className="btn small" onClick={clear}>清除筛选</button> : <button className="btn small primary" disabled={busy || !ready} onClick={() => onCreate('skill')}><Plus size={14}/>创建第一个 Skill</button>}
      </div></div>}
      {loaded && ready && !items.length && <details className="development-flow"><summary><Network size={15} aria-hidden="true"/>开发流程<ChevronDown size={14} aria-hidden="true"/></summary>
        <ol>{steps.map((step, index) => <li key={step}><span className="development-flow-index">{index + 1}</span>{step}</li>)}</ol>
      </details>}
    </section>
  </>
}
