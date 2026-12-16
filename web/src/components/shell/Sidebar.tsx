import { useState, type ReactNode, type Ref } from 'react'
import { ChevronDown, Folder, FolderOpen, Gamepad2, LayoutGrid, PanelLeft, Plus, RefreshCw, Search, X } from 'lucide-react'
import { useMeta } from '../../meta'
import type { Project } from '../../types'
import { engineIcon, projectKind, type Tab } from '../../ui'
import { workspaceHref } from '../../workspace-routes'
import { isUnbuiltDraft } from '../../canvas-blueprint'

type Props = {
  chat?: { listRef: Ref<HTMLDivElement>; menu: ReactNode; model: ReactNode; onHome: () => void; petOpen: boolean; onPet: () => void }
  modal?: boolean
  projects: Project[]
  loaded: boolean
  selected: Project | null
  loadError: string | null
  projectTab: Tab
  onOpen: (pid: string) => void
  onProjects: () => void
  onNew: () => void
  onCollapse: () => void
  onRetry: () => void
}

export default function Sidebar(props: Props) {
  const { engines } = useMeta()
  const [query, setQuery] = useState('')
  const [folded, setFolded] = useState<string>()
  const [searching, setSearching] = useState(false)
  const { chat, selected } = props
  const expanded = selected?.id !== folded
  const search = chat && !searching ? '' : query.trim().toLowerCase()
  const online = props.loaded && !props.loadError
  const matching = props.projects
    .filter(p => (!chat || p.id !== selected?.id) && `${p.name} ${p.description ?? ''}`.toLowerCase().includes(search))
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  return (
    <aside id="workspace-sidebar" className="sidebar" role={props.modal ? 'dialog' : undefined} aria-modal={props.modal || undefined} aria-label="项目导航">
      <div className="sidebar-heading">
        {chat ? <div className="chat-brand">
          <button className="chat-spirit" aria-pressed={chat.petOpen} title={chat.petOpen ? '收起星灵' : '叫出星灵'} onClick={chat.onPet}><img src="/logo.png" alt="若境星灵" /></button>
          <button onClick={chat.onHome} title="返回创作首页">若境</button>
        </div> : <span className="workspace-name">
          若境<small>游戏工作台</small>
        </span>}
        <button className="icon-button" aria-label="收起侧栏" title="收起侧栏" onClick={props.onCollapse}>
          <PanelLeft size={18} />
        </button>
      </div>

      {!chat && <button className="side-action side-create" onClick={props.onNew}>
        <Plus size={17} />
        新建项目
      </button>}
      <div className="side-group">
        <div className="side-label">
          <button onClick={props.onProjects} title="查看全部项目">我的项目</button>
          {chat ? <>
            <button className="icon-button tiny" title="搜索项目" aria-label="搜索项目" aria-expanded={searching} onClick={() => setSearching(!searching)}><Search size={15}/></button>
            <button className="icon-button tiny" title="新建项目" aria-label="新建项目" onClick={props.onNew}><Plus size={17}/></button>
          </> : <span className="count">{props.projects.length}</span>}
        </div>
        {props.projects.length > 0 && (!chat || searching) && <label className="project-search"><Search size={14} /><input autoFocus={!!chat} aria-label="搜索项目" placeholder="搜索项目" value={query} onChange={e => setQuery(e.target.value)} />{query && <button className="icon-button tiny" aria-label="清除搜索" onClick={() => setQuery('')}><X size={12} /></button>}</label>}
        <div className="project-picker">
          {chat && selected && <div className="chat-folder">
            <button className="project-item selected" title={selected.name} aria-expanded={expanded} onClick={() => setFolded(expanded ? selected.id : undefined)}>
              <FolderOpen size={17}/><strong>{selected.name}</strong><ChevronDown size={14}/>
            </button>
            <div ref={chat.listRef} hidden={!expanded} />
          </div>}
          {props.loadError && (
            <div className="side-error">
              <strong>无法连接核心服务</strong>
              <small>{props.loadError}</small>
              <button className="secondary small" onClick={props.onRetry}>
                <RefreshCw size={13} /> 重试
              </button>
            </div>
          )}
          {!props.loadError && props.projects.length === 0 && (
            <div className="side-empty side-welcome"><Gamepad2 size={25} strokeWidth={1.3} /><strong>{props.loaded ? '下一个好玩的世界' : '正在读取项目…'}</strong><p>{props.loaded ? '从你的一个想法开始。创建后，项目会收纳在这里。' : '正在连接本地创作空间'}</p></div>
          )}
          {props.projects.length > 0 && !matching.length && search && <p className="side-empty">{chat ? '没有匹配的其他项目' : '没有找到相关项目，试试其他关键词。'}</p>}
          {matching.map((p) => {
            const selected = props.selected?.id === p.id
            const Icon = engineIcon(p.engine)
            const engine = engines.find((e) => e.id === p.engine)
            return (
              <a
                key={p.id}
                href={workspaceHref({ kind: 'project', pid: p.id, tab: props.projectTab })}
                className={'project-item' + (selected ? ' selected' : '')}
                aria-current={selected ? 'page' : undefined}
                onClick={event => {
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
                  event.preventDefault()
                  props.onOpen(p.id)
                }}
                title={p.description || p.name}
              >
                {chat ? <Folder size={17}/> : <span className={'project-thumb engine-' + p.engine}>
                  <Icon size={15} />
                </span>}
                <span>
                  <strong>{p.name}</strong>
                  {!chat && <small>
                    {projectKind(p)}
                    {isUnbuiltDraft(p) ? ' · 未建成' : ''}
                    {engine && !engine.available ? ' · 引擎未就绪' : ''}
                  </small>}
                </span>
                {selected && <span className="project-selected-marker" aria-hidden="true" />}
              </a>
            )
          })}
        </div>
      </div>

      {chat && <div className="chat-model">{chat.model}</div>}
      <div className="sidebar-bottom">
        <span className="avatar">RJ</span>
        <span>
          <strong>本地游戏工作室</strong>
          <small className={online ? 'connected' : 'warning'}><i />{online ? '核心服务已连接' : props.loaded ? '核心服务未连接' : '正在连接核心服务…'}</small>
        </span>
        {chat && <>
          <button className="icon-button" aria-label="工作台导航" title="工作台导航与设置" popoverTarget="chat-navigation"><LayoutGrid size={18}/></button>
          <div id="chat-navigation" popover="auto" onClick={event => {
            if ((event.target as Element).closest('button')) event.currentTarget.hidePopover()
          }}>{chat.menu}</div>
        </>}
      </div>
    </aside>
  )
}
