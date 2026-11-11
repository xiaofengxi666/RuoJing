import { useRef } from 'react'
import { ArrowRight, ArrowUpRight, Blocks, CheckCheck, ChevronRight, CircleDot, Code2, FolderCode, LoaderCircle, Play, Plus, Puzzle, RefreshCw, Search, Sparkles, Upload, Users, X } from 'lucide-react'
import { DEVELOPMENT_LABELS, filterDevelopmentDrafts } from '../development'
import type { DevelopmentFilters, DevelopmentKind, DevelopmentSummary } from '../development'

export const developmentIcons = { skill: Blocks, expert: Users, plugin: Puzzle }
const kinds = ['skill', 'expert', 'plugin'] as const
const descriptions = {
  skill: '沉淀你的经验与工作步骤，让专家每次都能用上好方法。',
  expert: '找到合适的专家组合，用清晰的分工完成你的创作。',
  plugin: '将技能和画布模板组合成套，复用一整套制作流程。',
}
const includes = {
  skill: ['工作方法', '适用引擎', '按需调用'],
  expert: ['角色分工', '协作要求', '技能绑定'],
  plugin: ['技能合集', '画布模板', '一键安装'],
}
const steps = [
  { icon: Sparkles, title: '描述想法', text: '从模板或 AI 对话开始' },
  { icon: Code2, title: '打磨内容', text: '编辑、校验并保存草稿' },
  { icon: Play, title: '独立试运行', text: '在测试项目中验证效果' },
  { icon: Upload, title: '安装与分享', text: '放入能力库，导出给伙伴' },
]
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
  busy: boolean
  refreshing: boolean
  onCreate: (kind: DevelopmentKind) => void
  onOpen: (id: string) => void
  onRefresh: () => void
}

export default function DevelopmentLibrary({ items, filters, onFilters, loaded, ready, busy, refreshing, onCreate, onOpen, onRefresh }: Props) {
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
        <span><small>接着上次的灵感</small><strong>{recent.name}</strong></span><span>继续开发<ArrowRight size={15}/></span>
      </button>
    </div>}

    <div className={`development-section-title${items.length ? ' compact' : ''}`}><div><h2>创建新的能力</h2><p>选择一个起点，把你的制作方法变成可复用的资源。</p></div><span>支持 AI 辅助与手动编辑</span></div>
    <div className={`development-types${items.length ? ' compact' : ''}`}>{kinds.map((kind, index) => {
      const Icon = developmentIcons[kind]
      const label = `创建${kind === 'skill' ? ' Skill' : DEVELOPMENT_LABELS[kind]}`
      // 已有项目时入口收成一行，把首屏让给项目列表。
      if (items.length) return <button className={`development-type kind-${kind}`} key={kind} disabled={busy || !ready} aria-label={label} onClick={() => onCreate(kind)}>
        <span className="development-symbol small"><Icon size={19}/></span>
        <span className="development-type-body"><strong>{kind === 'skill' ? 'Skill 技能' : DEVELOPMENT_LABELS[kind]}</strong><span className="development-type-text">{includes[kind].join(' · ')}</span></span>
        <Plus size={16} aria-hidden="true"/>
      </button>
      return <button className={`development-type kind-${kind}`} key={kind} disabled={busy || !ready} aria-label={label} onClick={() => onCreate(kind)}>
        <span className="development-type-heading"><span className="development-symbol"><Icon size={24} strokeWidth={1.7}/></span><span className="development-type-number">0{index + 1}</span></span>
        <strong>{kind === 'skill' ? 'Skill 技能' : DEVELOPMENT_LABELS[kind]}</strong>
        <span className="development-type-text">{descriptions[kind]}</span>
        <span className="development-chips">{includes[kind].map(label => <em key={label}>{label}</em>)}</span>
        <small>开始创建<ArrowUpRight size={17}/></small>
      </button>
    })}</div>
    {/* 流程说明只给第一次来的人看；已有项目时让出位置，使项目列表进入首屏。 */}
    {loaded && !items.length && <ol className="development-flow" aria-label="开发流程">{steps.map(({ icon: Icon, title, text }, index) => <li key={title}>
      <span className="development-flow-index">{index + 1}</span><Icon size={16} aria-hidden="true"/><span><strong>{title}</strong><small>{text}</small></span>
      {index < steps.length - 1 && <ArrowRight className="development-flow-arrow" size={14} aria-hidden="true"/>}
    </li>)}</ol>}

    <section className="development-library" ref={library} aria-labelledby="development-library-title">
      {/* 总数已在标题和类型筛选上；筛选生效时才在标题旁说明结果，不另占一行。 */}
      <div className="development-library-head"><h2 id="development-library-title">我的开发项目 <span>{items.length}</span></h2>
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
        <strong>{filtered ? '没有找到匹配的开发项目' : '让第一个想法，有自己的工作方法'}</strong>
        <p>{filtered ? '换个关键词，或清除筛选查看全部项目。' : '从一个 Skill 开始，把常用的步骤与经验保存下来。草稿保存在本机，随时回来继续。'}</p>
        {filtered ? <button className="btn small" onClick={clear}>清除筛选</button> : <button className="btn small primary" disabled={busy || !ready} onClick={() => onCreate('skill')}><Plus size={14}/>创建第一个 Skill</button>}
      </div></div>}
    </section>
  </>
}
