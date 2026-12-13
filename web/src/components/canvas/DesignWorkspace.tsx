import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUpRight, ChevronDown, FileInput, GitBranch, LayoutGrid, Map as MapIcon, Package, PanelLeft, Users } from 'lucide-react'
import { designProgress, questLanes, type DesignDoc, type DesignEditor } from '../../canvas-design'
import type { CanvasDraftNode, CanvasNode, Project } from '../../types'
import CharacterDesign from './CharacterDesign'
import ItemDesign from './ItemDesign'
import Modal from '../shared/Modal'
import OfficeDesign from './OfficeDesign'
import QuestDesign from './QuestDesign'
import RoadmapDesign from './RoadmapDesign'
import WorldDesign from './WorldDesign'
import RecipeDesign from './RecipeDesign'
import ConceptBoard from './ConceptBoard'
import BlueprintPreview from './BlueprintPreview'
import { buildBlueprintFromDoc } from '../../canvas-blueprint'
import './design-workspace.css'

const pages = {
  overview: '设计概览', blueprint: '蓝图预演', characters: '角色档案', relations: '角色关系网', quests: '剧情任务线',
  maps: '地图设计', concepts: '概念图板', items: '物品与数值', recipes: '合成配方',
  documents: '导入设计文档', roadmap: '开发路线图',
} as const
export type DesignPage = keyof typeof pages
type Navigate = (page: DesignPage, id?: string) => void

const sections: { label: string; pages: DesignPage[] }[] = [
  { label: '项目', pages: ['overview', 'blueprint', 'roadmap', 'documents'] },
  { label: '叙事', pages: ['characters', 'relations', 'quests'] },
  { label: '场景', pages: ['maps', 'concepts'] },
  { label: '道具', pages: ['items', 'recipes'] },
]

type Props = {
  initialPage: DesignPage
  initialId?: string
  project: Project
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  importOffice: (rows: CanvasDraftNode[], current: () => boolean) => Promise<void>
  addDialogue: () => void
  assist: (id: string) => void
  openCanvas: (id: string) => void
  saveStatus: ReactNode
  close: () => void
}
export default function DesignWorkspace({ initialPage, initialId, project, doc, mutate, add, importOffice, addDialogue, assist, openCanvas, saveStatus, close }: Props) {
  const [page, setPage] = useState(initialPage)
  const [target, setTarget] = useState(initialId)
  const [visitedOffice, setVisitedOffice] = useState(initialPage === 'documents')
  const content = useRef<HTMLElement>(null)
  useEffect(() => {
    const shell = content.current?.closest('[role="dialog"]')
    if (shell && !shell.contains(document.activeElement)) content.current?.focus({ preventScroll: true })
  }, [page])
  const navigate: Navigate = (next, id) => {
    if (next === page && !id) return
    setPage(next)
    setTarget(id)
    if (next === 'documents') setVisitedOffice(true)
    if (content.current) content.current.scrollTop = 0
  }
  return (
    <Modal wide fullWindow title={<div className="design-workbench-heading">
      <LayoutGrid size={18} aria-hidden="true" /><span className="design-project-name" title={project.name}>{project.name}</span>
      <span className="design-section-picker">
        <select aria-label="设计分区" value={page} onChange={e => navigate(e.target.value as DesignPage)}>
          {sections.map(group => <optgroup key={group.label} label={group.label}>
            {group.pages.map(key => <option key={key} value={key}>{pages[key]}</option>)}
          </optgroup>)}
        </select><ChevronDown size={14} aria-hidden="true" />
      </span>
    </div>} onClose={close} className="cv-design-dialog cv-design-workspace" headerActions={saveStatus}>
      <main className={page === 'maps' ? 'design-content design-page-maps' : 'design-content'} ref={content} tabIndex={-1} aria-label={pages[page]}>
        {page === 'overview' && <Overview doc={doc} project={project} navigate={navigate} />}
        {page === 'blueprint' && <BlueprintPreview blueprint={buildBlueprintFromDoc(project.name, doc)} onSelectNode={openCanvas} />}
        {(page === 'characters' || page === 'relations') && <CharacterDesign view={page} onView={navigate}
          initialId={target} doc={doc} mutate={mutate} assist={assist} openPlace={id => navigate('maps', id)} add={() => add({
            type: 'entity', name: '新角色', data: { items: [], description: '', character: { identity: '', motivation: '', portrait: null, relations: [] } }
          })} />}
        {page === 'quests' && <QuestDesign initialId={target} doc={doc} mutate={mutate} assist={assist} addDialogue={addDialogue}
          openPlace={id => navigate('maps', id)} add={lane => add({
            type: 'rule', name: '新' + questLanes[lane] + '任务', data: { when: '', then: '', enabled: true, quest: { lane, next: [] } }
          })} />}
        {page === 'maps' && <WorldDesign key={target} initialId={target} doc={doc} mutate={mutate} add={add}
          openQuest={id => navigate('quests', id)} openCanvas={openCanvas} />}
        {page === 'recipes' && <RecipeDesign pid={project.id} doc={doc} mutate={mutate} add={add} />}
        {page === 'concepts' && <ConceptBoard doc={doc} mutate={mutate} />}
        {page === 'items' && <ItemDesign doc={doc} mutate={mutate} add={add} importItems={() => navigate('documents')} />}
        {visitedOffice && <div hidden={page !== 'documents'}><OfficeDesign pid={project.id} apply={importOffice} close={close} /></div>}
        {page === 'roadmap' && <RoadmapDesign doc={doc} mutate={mutate} openQuest={id => navigate('quests', id)}
          openCharacters={id => navigate('characters', id)} openWorld={id => navigate('maps', id)} />}
      </main>
    </Modal>
  )
}

function Overview({ doc, project, navigate }: { doc: DesignDoc; project: Project; navigate: Navigate }) {
  const progress = designProgress(doc)
  const shelves = [
    { page: 'characters', icon: Users, label: '角色档案', count: progress.characters.total, detail: '身份、性格与目标' },
    { page: 'quests', icon: GitBranch, label: '剧情任务', count: progress.quests.total, detail: '主线、支线与隐藏任务' },
    { page: 'maps', icon: MapIcon, label: '世界地图', count: progress.maps, detail: '2D 图块与 3D 地形' },
    { page: 'items', icon: Package, label: '物品与数值', count: doc.nodes.filter(n => n.type === 'params' || (n.type === 'entity' && !n.data.character)).length, detail: '道具属性与参数表' },
  ] as const
  return <div className="design-overview">
    <header><h2>{project.name}</h2><button className="btn" onClick={() => navigate('documents')}><FileInput size={15} />导入设计文档</button></header>
    <div className="design-shelves">{shelves.map(({ page, icon: Icon, label, count, detail }) => {
      return <button key={page} data-area={page} onClick={() => navigate(page)}>
        <span className="design-shelf-icon"><Icon size={22} /></span><strong>{label}</strong>
        <span className="design-shelf-detail">{detail}</span><b>{count}</b><ArrowUpRight size={15} />
      </button>
    })}</div>
    <section className="design-overview-work">
      <header><h3><PanelLeft size={18} />设计待办</h3>
        <button onClick={() => navigate('roadmap')}>查看路线图 <ArrowUpRight size={14} /></button></header>
      {progress.todo.length ? <ul>{progress.todo.slice(0, 8).map((item, i) =>
        <li key={item.id + i}><button onClick={() => navigate(item.area === 'character' ? 'characters' : item.area === 'place' ? 'maps' : 'quests', item.id)}>
          <strong>{item.name}</strong><span>{item.text}</span><ArrowUpRight size={14} /></button></li>
      )}</ul> : <p>{progress.percent == null ? '创建角色、任务或地点后，可以在这里查看待补全的设定。' : '当前角色、任务和地点的设定已填写完整。'}</p>}
    </section>
  </div>
}
