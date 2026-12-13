import { useState } from 'react'
import { Gamepad2, PanelLeft, Plus, RefreshCw, Search, X } from 'lucide-react'
import { useMeta } from '../../meta'
import type { Project } from '../../types'
import { engineIcon, projectKind, type Tab } from '../../ui'
import { workspaceHref } from '../../workspace-routes'
import { isUnbuiltDraft } from '../../canvas-blueprint'

type Props = {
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
  const online = props.loaded && !props.loadError
  const matching = props.projects
    .filter(p => `${p.name} ${p.description ?? ''}`.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  return (
    <aside id="workspace-sidebar" className="sidebar" role={props.modal ? 'dialog' : undefined} aria-modal={props.modal || undefined} aria-label="项目导航">
      <div className="sidebar-heading">
        <span className="workspace-name">
          若境<small>游戏工作台</small>
        </span>
        <button className="icon-button" aria-label="收起侧栏" title="收起侧栏" onClick={props.onCollapse}>
          <PanelLeft size={18} />
        </button>
      </div>

      <button className="side-action side-create" onClick={props.onNew}>
        <Plus size={17} />
        新建项目
      </button>
      <div className="side-group">
        <div className="side-label">
          <button onClick={props.onProjects} title="查看全部项目">我的项目</button>
          <span className="count">{props.projects.length}</span>
        </div>
        {props.projects.length > 0 && <label className="project-search"><Search size={14} /><input aria-label="搜索项目" placeholder="搜索项目" value={query} onChange={e => setQuery(e.target.value)} />{query && <button className="icon-button tiny" aria-label="清除搜索" onClick={() => setQuery('')}><X size={12} /></button>}</label>}
        <div className="project-picker">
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
          {props.projects.length > 0 && matching.length === 0 && <p className="side-empty">没有找到相关项目，试试其他关键词。</p>}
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
                <span className={'project-thumb engine-' + p.engine}>
                  <Icon size={15} />
                </span>
                <span>
                  <strong>{p.name}</strong>
                  <small>
                    {projectKind(p)}
                    {isUnbuiltDraft(p) ? ' · 未建成' : ''}
                    {engine && !engine.available ? ' · 引擎未就绪' : ''}
                  </small>
                </span>
                {selected && <span className="project-selected-marker" aria-hidden="true" />}
              </a>
            )
          })}
        </div>
      </div>

      <div className="sidebar-bottom">
        <span className="avatar">RJ</span>
        <span>
          <strong>本地游戏工作室</strong>
          <small className={online ? 'connected' : 'warning'}><i />{online ? '核心服务已连接' : props.loaded ? '核心服务未连接' : '正在连接核心服务…'}</small>
        </span>
      </div>
    </aside>
  )
}
