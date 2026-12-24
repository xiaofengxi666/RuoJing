import { useEffect, useState } from 'react'
import { AlertCircle, Blocks, FolderOpen, FolderPlus, Gamepad2, Image as ImageIcon, ListChecks, LoaderCircle, Workflow } from 'lucide-react'
import { api, ApiError, errMsg } from '../../api'
import { emptyDoc, projectGameNode } from '../../canvas'
import { readDrafts } from '../../canvas-reliability'
import { mergeExtraction } from '../../canvas-workbench'
import type { Subscribe } from '../../events'
import type { CanvasDoc, CapabilitySettings, Project, ProjectChatSelection } from '../../types'
import { engineShort, type Tab } from '../../ui'
import NewProjectDialog from '../project/NewProjectDialog'
import type { SourceLocation } from './RuntimeEntityTrace'
import CanvasEditor from './CanvasEditor'

const PROJECT_KEY = 'ruojing.canvasProject'

type Props = {
  projects: Project[]
  loaded: boolean
  initialPid: string | null
  routePid?: string
  initialNode?: string
  initialRunId?: string
  subscribe: Subscribe
  onChatSelected: (chat: ProjectChatSelection) => void
  onOpenProject: (pid: string, tab?: Tab, runId?: string) => void
  onOpenConversation: (pid: string, runId?: string) => void
  onConfigure: (section: CapabilitySettings) => void
  onOpenSource: (pid: string, source: SourceLocation) => void
  onSelectProject: (pid: string, replace?: boolean) => void
  onOpenComponents: (pid: string) => void
  onProjectCreated: (project: Project) => void
}

/** 菜单「画布」：新建或选择项目，用节点编排创作与游戏规则。 */
export default function CanvasPage({ projects, loaded, initialPid, routePid, initialNode, initialRunId, subscribe, onChatSelected,
  onOpenProject, onOpenConversation, onConfigure, onOpenSource, onSelectProject, onOpenComponents, onProjectCreated }: Props) {
  const [rememberedPid] = useState(() => localStorage.getItem(PROJECT_KEY))
  const project = projects.find(p => p.id === initialPid) ?? projects.find(p => p.id === rememberedPid) ?? projects[0] ?? null
  const [showNew, setShowNew] = useState(false)
  const [state, setState] = useState<{ pid: string; doc: CanvasDoc; revision: string | null } | null>(null)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    if (loaded && project && !routePid) onSelectProject(project.id, true)
  }, [loaded, project?.id, routePid, onSelectProject])

  useEffect(() => {
    if (!project) return
    let live = true
    setState(null); setError('')
    localStorage.setItem(PROJECT_KEY, project.id)
    api.canvas(project.id)
      .then(async saved => {
        if (!live) return
        // A saved empty document can contain pending removals or reflect a deliberate edit.
        const webTemplate = project.engine === 'web' && !!project.template_source
        if (saved.doc === null && (project.description?.trim() || webTemplate) && !readDrafts(localStorage, project.id).length) {
          let doc: CanvasDoc = { ...emptyDoc(), nodes: [projectGameNode(project)] }
          const parameters = webTemplate
            ? await api.productionCanvas(project.id, { parameters_only: true }).catch(() => null) : null
          if (!live) return
          if (parameters) {
            // Only the parameter table is ready. Still request the full graph when the editor opens.
            doc = mergeExtraction(doc, { ...parameters, source_revision: undefined }, {}, project.description ?? '').doc
          }
          try {
            const { revision } = await api.saveCanvas(project.id, doc, null, parameters?.source_revision)
            saved = { doc, revision }
          } catch (error) {
            if (!(error instanceof ApiError && error.status === 409)) throw error
            // Another editor saved first. Open that document, including an intentionally empty one.
            saved = await api.canvas(project.id)
          }
        }
        if (live) setState({ pid: project.id, doc: saved.doc ?? emptyDoc(), revision: saved.revision })
      })
      .catch(e => { if (live) setError(errMsg(e)) })
    return () => { live = false }
  }, [project?.id, reload])

  if (!loaded) return <div className="page-loading muted">正在读取项目…</div>
  return (
    <>
    {!project ? (
      <section className="page cv-studio cv-page-empty">
        <div className="cv-project-welcome">
          <div className="cv-welcome-copy">
            <h1>创作画布</h1>
            <p>新建项目后，在画布上连接素材与玩法规则，制作并试玩你的游戏。</p>
            <button className="btn primary" onClick={() => setShowNew(true)}><FolderPlus size={16} />新建项目</button>
          </div>
          <div className="cv-welcome-graph" aria-hidden="true">
            <span className="cv-welcome-image"><ImageIcon size={18} />图片生成</span>
            <span className="cv-welcome-rule"><ListChecks size={18} />玩法规则</span>
            <span className="cv-welcome-game"><span><Gamepad2 size={22} />游戏</span></span>
          </div>
        </div>
      </section>
    ) : (
    <section className="cv-shell cv-studio">
      <div className="cv-top">
        <div className="cv-top-heading"><Workflow size={18} className="cv-top-icon" /><h1 className="cv-top-title">创作画布</h1></div>
        <label className="cv-project">
          <span className="sr-only">选择项目</span>
          <select value={project.id} onChange={e => onSelectProject(e.target.value)}>
            {projects.map(p => <option key={p.id} value={p.id}>{p.name} · {engineShort(p.engine)}</option>)}
          </select>
        </label>
        <div className="cv-top-spacer" />
        <button className="cv-top-button cv-new-project" title="新建项目" aria-label="新建项目" onClick={() => setShowNew(true)}><FolderPlus size={15} /><span>新建项目</span></button>
        <button className="cv-top-button cv-open-components" title="游戏组件" aria-label="游戏组件" onClick={() => onOpenComponents(project.id)}><Blocks size={15} /><span>游戏组件</span></button>
        <button className="cv-top-button cv-open-project" title="打开项目" aria-label="打开项目" onClick={() => onOpenProject(project.id, 'play')}><FolderOpen size={15} /><span>打开项目</span></button>
      </div>
      {error ? (
        <div className="cv-banner"><AlertCircle size={14} /><span>打开画布失败：{error}</span><button onClick={() => setReload(n => n + 1)}>重试</button>
          <button onClick={() => {
            const draft = readDrafts(localStorage, project.id)[0]
            if (draft) { setState({ pid: project.id, doc: draft.base, revision: draft.revision }); setError('') }
            else setError('本机没有可恢复的草稿，请联网后重试')
          }}>打开本地草稿</button></div>
      ) : state && state.pid === project.id ? (
        <CanvasEditor key={project.id + ':' + reload} project={project} initial={state.doc} revision={state.revision}
          initialNode={project.id === initialPid ? initialNode : undefined} initialRunId={project.id === initialPid ? initialRunId : undefined}
          subscribe={subscribe} onChatSelected={onChatSelected} onOpenProject={onOpenProject} onOpenConversation={onOpenConversation}
          onConfigure={onConfigure} onOpenSource={onOpenSource} />
      ) : (
        <div className="cv-loading"><LoaderCircle size={16} className="spin" />正在打开画布…</div>
      )}
    </section>
    )}
    {showNew && <NewProjectDialog onClose={() => setShowNew(false)} onCreated={p => {
      onProjectCreated(p)
      setShowNew(false)
    }} />}
    </>
  )
}
