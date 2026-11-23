import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowUpRight, BookOpen, Boxes, FileInput, GitBranch, Image, LayoutGrid, Map as MapIcon,
  Milestone, Network, Package, PanelLeft, Sparkles, Users
} from 'lucide-react'
import { designProgress, questLanes, type DesignDoc, type DesignEditor } from '../canvas-design'
import type { CanvasDraftNode, CanvasNode, Project } from '../types'
import CharacterDesign from './CharacterDesign'
import ItemDesign from './ItemDesign'
import Modal from './Modal'
import OfficeDesign from './OfficeDesign'
import QuestDesign from './QuestDesign'
import RoadmapDesign from './RoadmapDesign'
import WorldDesign, { type WorldDesignTab } from './WorldDesign'
import './design-workspace.css'

const pages = {
  overview: { label: '概览', title: '设计工作台', icon: LayoutGrid },
  characters: { label: '角色', title: '角色与关系', icon: Users },
  quests: { label: '任务线', title: '剧情任务线', icon: GitBranch },
  maps: { label: '地图设计', title: '世界设计', icon: MapIcon },
  relations: { label: '关系网', title: '关系网', icon: Network },
  items: { label: '物品', title: '物品与数值', icon: Package },
  recipes: { label: '合成配方', title: '合成配方', icon: Boxes },
  concepts: { label: '概念图', title: '概念图板', icon: Image },
  documents: { label: '文档', title: '导入设计文档', icon: FileInput },
  roadmap: { label: '路线图', title: '开发路线图', icon: Milestone },
} as const
export type DesignPage = keyof typeof pages
type Navigate = (page: DesignPage, id?: string) => void

type Props = {
  initialPage: DesignPage
  project: Project
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  importOffice: (rows: CanvasDraftNode[], current: () => boolean) => Promise<void>
  assist: (id: string) => void
  openAssistant: () => void
  saveStatus: ReactNode
  close: () => void
}
const worldTabs: Partial<Record<DesignPage, WorldDesignTab>> = { maps: '地图设计', recipes: '合成配方', concepts: '概念图板' }

export default function DesignWorkspace({ initialPage, project, doc, mutate, add, importOffice, assist, openAssistant, saveStatus, close }: Props) {
  const [page, setPage] = useState(initialPage)
  const [target, setTarget] = useState<string>()
  const [visitedOffice, setVisitedOffice] = useState(initialPage === 'documents')
  const content = useRef<HTMLElement>(null)
  const sidebar = useRef<HTMLElement>(null)
  useEffect(() => {
    const nav = sidebar.current, active = nav?.querySelector<HTMLElement>('[aria-current="page"]')
    if (nav && active && nav.scrollWidth > nav.clientWidth)
      nav.scrollLeft += active.getBoundingClientRect().left - nav.getBoundingClientRect().left - (nav.clientWidth - active.offsetWidth) / 2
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
  const worldTab = worldTabs[page]
  return (
    <Modal wide fullWindow title={<div className="design-workbench-heading">
      <span className="design-workbench-mark"><BookOpen size={18} /></span>
      <span><strong>{pages[page].title}</strong><small>{project.name}</small></span>
    </div>} onClose={close} className="cv-design-dialog cv-design-workspace" headerActions={saveStatus}>
      <aside className="design-sidebar" ref={sidebar}>
        <nav aria-label="设计工作台导航">
          {(Object.keys(pages) as DesignPage[]).map(key => {
            const { label, icon: Icon } = pages[key]
            return <button type="button" key={key} aria-current={page === key ? 'page' : undefined}
              title={label} onClick={() => navigate(key)}><Icon size={16} strokeWidth={1.7} /><span>{label}</span></button>
          })}
        </nav>
        <button type="button" className="design-assistant" title="AI 助手" aria-label="打开 AI 助手" onClick={openAssistant}><Sparkles size={16} /><span>AI</span></button>
      </aside>
      <main className="design-content" ref={content} tabIndex={-1} aria-label={pages[page].title}>
        {page === 'overview' && <Overview doc={doc} project={project} navigate={navigate} />}
        {(page === 'characters' || page === 'relations') && <CharacterDesign view={page} onView={navigate}
          initialId={target} doc={doc} mutate={mutate} assist={assist} openPlace={id => navigate('maps', id)} add={() => add({
            type: 'entity', name: '新角色', data: { items: [], description: '', character: { identity: '', motivation: '', portrait: null, relations: [] } }
          })} />}
        {page === 'quests' && <QuestDesign initialId={target} doc={doc} mutate={mutate} assist={assist}
          openPlace={id => navigate('maps', id)} add={lane => add({
            type: 'rule', name: '新' + questLanes[lane] + '任务', data: { when: '', then: '', enabled: true, quest: { lane, next: [] } }
          })} />}
        {worldTab && <WorldDesign tab={worldTab}
          initialId={target} doc={doc} mutate={mutate} add={add} openQuest={id => navigate('quests', id)} />}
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
    { page: 'characters', label: '角色档案', count: progress.characters.total, detail: '身份、性格与目标' },
    { page: 'quests', label: '剧情任务', count: progress.quests.total, detail: '主线、支线与隐藏任务' },
    { page: 'maps', label: '世界地图', count: progress.maps, detail: '2D 图块与 3D 地形' },
    { page: 'items', label: '物品与数值', count: doc.nodes.filter(n => n.type === 'params' || (n.type === 'entity' && !n.data.character)).length, detail: '道具属性与参数表' },
  ] as const
  return <div className="design-overview">
    <header><h2>{project.name}</h2><button className="btn" onClick={() => navigate('documents')}><FileInput size={15} />导入设计文档</button></header>
    <div className="design-shelves">{shelves.map(({ page, label, count, detail }) => {
      const Icon = pages[page].icon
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
