import { useRef, useState } from 'react'
import { AlertCircle, ArrowUpRight, Clock3, FolderOpen, GalleryHorizontal, LoaderCircle, Play, Plus, RefreshCw, Search, Sparkles, X } from 'lucide-react'
import type { Project } from '../../types'
import { api, errMsg } from '../../api'
import { engineIcon, fmtRelative, projectKind } from '../../ui'
import './projects.css'
import GalleryDialog from './GalleryDialog'
import { hasWebDelivery } from '../../publishing'
import { workspaceHref } from '../../workspace-routes'

const COVER_TONES = 5

/** 按项目 id 稳定地选择封面色调，同一项目每次显示一致 */
const coverTone = (id: string): number => {
  let hash = 0
  for (const ch of id) hash = (hash * 31 + ch.charCodeAt(0)) | 0
  return Math.abs(hash) % COVER_TONES
}

type Props = {
  projects: Project[]
  loaded: boolean
  loadError: string | null
  onOpen: (pid: string) => void
  onNew: () => void
  onImport: () => void
  onRestored: (project: Project) => void
  onCreate: () => void
  onRetry: () => void
}

export default function ProjectsPage({ projects, loaded, loadError, onOpen, onNew, onImport, onRestored, onCreate, onRetry }: Props) {
  const [query, setQuery] = useState('')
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
    .filter(project => `${project.name} ${project.description} ${projectKind(project)}`.toLowerCase().includes(search))
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  return (
    <section className="projects-page" aria-labelledby="projects-title">
      <header className="projects-header">
        <div>
          <div className="projects-eyebrow"><FolderOpen size={15} />若境 · 项目空间</div>
          <h1 id="projects-title">我的项目</h1>
          <p>所有游戏项目都在这里，随时回来继续制作。</p>
        </div>
        <div className="header-actions"><button onClick={onImport}><FolderOpen size={16}/>打开已有项目</button><button className="primary" onClick={onNew}><Plus size={16} />新建项目</button></div>
      </header>

      <div className="projects-toolbar">
        <input hidden ref={archiveInput} type="file" accept=".zip" aria-label="选择若境创作归档" onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          void restore(file)
        }}/>
        <button type="button" disabled={restoring} onClick={() => archiveInput.current?.click()}>
          {restoring ? <LoaderCircle size={16} className="spin"/> : <FolderOpen size={16}/>}
          {restoring ? '正在恢复…' : '恢复创作归档'}
        </button>
        <button type="button" disabled={!loaded || !!loadError || !projects.some(hasWebDelivery)} onClick={() => setGallery(true)}><GalleryHorizontal size={16}/>导出作品画廊</button>
        <label className="projects-search">
          <Search size={16} />
          <input aria-label="搜索全部项目" placeholder="搜索名称、描述或引擎…" value={query} onChange={event => setQuery(event.target.value)} />
          {query && <button className="icon-button tiny" aria-label="清除项目搜索" onClick={() => setQuery('')}><X size={14} /></button>}
        </label>
        {loaded && !loadError && <span role="status">{search ? `${matching.length} / ${projects.length}` : projects.length} 个项目 · 最近更新优先</span>}
      </div>

      {restoreError && <p role="alert">{restoreError}</p>}
      {loadError ? (
        <div className="projects-state" role="alert">
          <AlertCircle size={32} />
          <h2>暂时无法读取项目</h2>
          <p>{loadError}</p>
          <button className="secondary" onClick={onRetry}><RefreshCw size={15} />重新加载</button>
        </div>
      ) : !loaded ? (
        <div className="projects-state" role="status"><LoaderCircle size={28} className="spin" /><p>正在读取项目…</p></div>
      ) : projects.length === 0 ? (
        <div className="projects-state">
          <FolderOpen size={36} strokeWidth={1.4} />
          <h2>第一个游戏，从一个想法开始</h2>
          <p>去创作页描述你的灵感，或新建一个空项目。创建后，它会出现在这里。</p>
          <button className="primary" onClick={onCreate}><Sparkles size={16} />去创作</button>
        </div>
      ) : matching.length === 0 ? (
        <div className="projects-state">
          <Search size={32} />
          <h2>没有找到相关项目</h2>
          <p>试试其他关键词，或清除搜索查看全部项目。</p>
          <button className="secondary" onClick={() => setQuery('')}>清除搜索</button>
        </div>
      ) : (
        <div className="projects-grid">
          {matching.map(project => {
            const Icon = engineIcon(project.engine)
            return (
              <a className="project-card" key={project.id} href={workspaceHref({ kind: 'project', pid: project.id, tab: 'team' })}
                onClick={event => {
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
                  event.preventDefault()
                  onOpen(project.id)
                }} aria-label={`打开项目：${project.name}`}>
                <div className={`project-card-cover cover-${coverTone(project.id)}`}>
                  <span className="project-card-icon"><Icon size={26} strokeWidth={1.5} /></span>
                  {project.preview_url && <span className="project-card-preview"><Play size={11} fill="currentColor" />可试玩</span>}
                </div>
                <div className="project-card-body">
                  <span className="project-card-kind">{projectKind(project)}</span>
                  <h2>{project.name}</h2>
                  <p>{project.description || '还没有项目描述，打开项目开始制作。'}</p>
                  <div className="project-card-footer">
                    <span><Clock3 size={13} />{fmtRelative(project.updated_at)}</span>
                    <span className="project-card-open">打开<ArrowUpRight size={14} /></span>
                  </div>
                </div>
              </a>
            )
          })}
        </div>
      )}
      {gallery && <GalleryDialog projects={projects} onClose={() => setGallery(false)}/>}
    </section>
  )
}
