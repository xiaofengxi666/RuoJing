import { useRef, useState, type MouseEvent } from 'react'
import { AlertCircle, ArchiveRestore, ArrowUpRight, ArrowDownWideNarrow, Clock3, FolderOpen, GalleryHorizontal, LayoutGrid, List, LoaderCircle, Play, Plus, RefreshCw, Search, Sparkles, Workflow, X } from 'lucide-react'
import type { Project } from '../../types'
import { api, errMsg } from '../../api'
import { engineIcon, fmtRelative, projectKind } from '../../ui'
import './projects.css'
import GalleryDialog from './GalleryDialog'
import { hasWebDelivery } from '../../publishing'
import { workspaceHref } from '../../workspace-routes'
import { isUnbuiltDraft } from '../../canvas-blueprint'
import StudioPageHeading from '../shared/StudioPageHeading'
import ProjectCover from './ProjectCover'

const VIEW_KEY = 'ruojing.projects.layout'
type Layout = 'grid' | 'list'
type SortOrder = 'updated_at' | 'created_at' | 'name'

function follow(event: MouseEvent<HTMLAnchorElement>, open: () => void) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  open()
}

type Props = {
  projects: Project[]
  loaded: boolean
  loadError: string | null
  onOpen: (pid: string, tab: 'team' | 'play') => void
  onCanvas: (pid: string) => void
  onNew: () => void
  onImport: () => void
  onRestored: (project: Project) => void
  onCreate: () => void
  onRetry: () => void
}

export default function ProjectsPage({ projects, loaded, loadError, onOpen, onCanvas, onNew, onImport, onRestored, onCreate, onRetry }: Props) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<SortOrder>('updated_at')
  const [layout, setLayout] = useState<Layout>(() => localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'grid')
  function changeLayout(next: Layout) {
    setLayout(next)
    localStorage.setItem(VIEW_KEY, next)
  }
  const searchInput = useRef<HTMLInputElement>(null)
  const [gallery, setGallery] = useState(false)
  const archiveInput = useRef<HTMLInputElement>(null)
  const [restoring, setRestoring] = useState(false)
  const [restoreError, setRestoreError] = useState('')
  const restore = async (file?: File) => {
    if (!file || restoring) return
    setRestoring(true)
    setRestoreError('')
    try {
      onRestored(await api.restoreCreatorProject(file))
    } catch (error) {
      setRestoreError(errMsg(error))
    } finally {
      setRestoring(false)
    }
  }
  const search = query.trim().toLowerCase()
  const matching = projects
    .filter(project => `${project.name} ${project.description} ${project.engine} ${projectKind(project)}`.toLowerCase().includes(search))
    .sort((first, second) => sort === 'name'
      ? first.name.localeCompare(second.name, 'zh-CN', { numeric: true })
      : second[sort].localeCompare(first[sort]))
  const listReady = loaded && !loadError
  const emptyLibrary = listReady && projects.length === 0
  const galleryProjects = projects.filter(project => hasWebDelivery(project) && project.preview_url)
  const clearSearch = () => {
    setQuery('')
    searchInput.current?.focus()
  }

  return (
    <section className="studio-library-page projects-page" aria-labelledby="projects-title">
      <StudioPageHeading
        className="projects-header"
        id="projects-title"
        icon={FolderOpen}
        title="我的项目"
        description={listReady && !emptyLibrary ? `共 ${projects.length} 个项目 · ${projects.filter(project => project.preview_url).length} 个可试玩` : '打开本地工程，或恢复若境导出的 ZIP 归档。'}
      >
        <button type="button" className="secondary" onClick={onImport}>
          <FolderOpen size={16} aria-hidden="true" />打开项目文件夹
        </button>
        <input hidden ref={archiveInput} type="file" accept=".zip" aria-label="选择若境创作归档" onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          void restore(file)
        }} />
        <button type="button" className="secondary" disabled={restoring} onClick={() => archiveInput.current?.click()}>
          {restoring ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> : <ArchiveRestore size={16} aria-hidden="true" />}
          {restoring ? '正在恢复…' : '从归档恢复'}
        </button>
        {!emptyLibrary && (
          <button type="button" className="primary" onClick={onNew}><Plus size={16} aria-hidden="true" />新建项目</button>
        )}
      </StudioPageHeading>

      {restoreError && <p className="projects-restore-error" role="alert">{restoreError}</p>}
      {listReady && projects.length > 0 && (
        <div className="projects-toolbar">
          <div className="projects-search" role="search" aria-label="项目搜索">
            <Search size={16} aria-hidden="true" />
            <input ref={searchInput} aria-label="搜索全部项目" placeholder="搜索名称、描述或引擎…" value={query} onChange={event => setQuery(event.target.value)} />
            {query && <button type="button" className="icon-button tiny" aria-label="清除项目搜索" onClick={clearSearch}><X size={14} /></button>}
          </div>
          <span className="projects-result" role="status">{search && `${matching.length} / ${projects.length} 个项目`}</span>
          <label className="projects-order">
            <ArrowDownWideNarrow size={15} aria-hidden="true" />
            <select aria-label="项目排序" value={sort} onChange={event => setSort(event.target.value as SortOrder)}>
              <option value="updated_at">最近更新</option>
              <option value="created_at">最近创建</option>
              <option value="name">项目名称</option>
            </select>
          </label>
          <div className="projects-layout" role="group" aria-label="项目视图">
            <button type="button" title="卡片视图" aria-label="卡片视图" aria-pressed={layout === 'grid'} onClick={() => changeLayout('grid')}><LayoutGrid size={16} /></button>
            <button type="button" title="列表视图" aria-label="列表视图" aria-pressed={layout === 'list'} onClick={() => changeLayout('list')}><List size={17} /></button>
          </div>
          {galleryProjects.length > 0 && (
            <button type="button" className="secondary projects-gallery" title="导出作品画廊" onClick={() => setGallery(true)}>
              <GalleryHorizontal size={16} aria-hidden="true" /><span>导出作品画廊</span>
            </button>
          )}
        </div>
      )}

      {loadError ? (
        <div className="projects-state" role="alert">
          <AlertCircle size={32} />
          <h2>暂时无法读取项目</h2>
          <p>{loadError}</p>
          <button className="secondary" onClick={onRetry}><RefreshCw size={15} />重新加载</button>
        </div>
      ) : !loaded ? (
        <div className="projects-state" role="status"><LoaderCircle size={28} className="spin" /><p>正在读取项目…</p></div>
      ) : emptyLibrary ? (
        <div className="projects-state projects-empty">
          <ProjectCover id="first-game" />
          <h2>创建你的第一个游戏</h2>
          <p>描述游戏玩法，或选一个引擎自行搭建。</p>
          <div className="projects-empty-actions">
            <button type="button" className="primary" onClick={onCreate}><Sparkles size={16} aria-hidden="true" />从想法开始</button>
            <button type="button" className="secondary" onClick={onNew}><Plus size={16} aria-hidden="true" />新建空项目</button>
          </div>
        </div>
      ) : matching.length === 0 ? (
        <div className="projects-state">
          <Search size={32} />
          <h2>没有找到相关项目</h2>
          <p>试试其他关键词，或清除搜索查看全部项目。</p>
          <button className="secondary" onClick={clearSearch}>清除搜索</button>
        </div>
      ) : (
        <div className="projects-grid" data-layout={layout}>
          {matching.map(project => {
            const Icon = engineIcon(project.engine)
            const timestamp = sort === 'created_at' ? project.created_at : project.updated_at
            return (
              <article className="project-tile" key={project.id}>
                <a className="project-card" title={project.name} href={workspaceHref({ kind: 'project', pid: project.id, tab: 'team' })}
                  onClick={event => follow(event, () => onOpen(project.id, 'team'))} aria-label={`打开项目：${project.name}`}>
                  <ProjectCover id={project.id} />
                  <div className="project-card-body">
                    <div className="project-card-meta">
                      <span className="project-card-kind"><Icon size={13} />{projectKind(project)}</span>
                      {project.preview_url ? <span className="project-card-preview">可试玩</span> : isUnbuiltDraft(project) ? <span className="project-card-preview draft-badge">未建成</span> : null}
                    </div>
                    <h2><span>{project.name}</span><ArrowUpRight size={15} aria-hidden="true" /></h2>
                    <p>{project.description || '暂无项目描述'}</p>
                  </div>
                </a>
                <div className="project-card-footer">
                  <time dateTime={timestamp} title={new Date(timestamp).toLocaleString()}><Clock3 size={13} />{sort === 'created_at' ? '创建于 ' : ''}{fmtRelative(timestamp)}</time>
                  <a aria-label={`打开画布：${project.name}`} href={workspaceHref({ kind: 'canvas', pid: project.id })}
                    onClick={event => follow(event, () => onCanvas(project.id))}><Workflow size={14} />画布</a>
                  {project.preview_url && <a aria-label={`试玩：${project.name}`} href={workspaceHref({ kind: 'project', pid: project.id, tab: 'play' })}
                    onClick={event => follow(event, () => onOpen(project.id, 'play'))}><Play size={13} />试玩</a>}
                </div>
              </article>
            )
          })}
        </div>
      )}
      {gallery && <GalleryDialog projects={galleryProjects} onClose={() => setGallery(false)} />}
    </section>
  )
}
