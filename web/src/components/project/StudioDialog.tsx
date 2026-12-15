import { useEffect, useRef, useState } from 'react'
import { Spline, Clapperboard, NotebookTabs, SlidersHorizontal, Footprints, Dna, Route } from 'lucide-react'
import type { Project } from '../../types'
import Modal from '../shared/Modal'
import { InventionStudio, LessonStudio } from './MechanicStudio'
import TwinStudio from './TwinStudio'
import AdaptiveStudio from './AdaptiveStudio'
import ExperienceStudio from './ExperienceStudio'
import DocumentaryStudio from './DocumentaryStudio'
import MotionStudio from './MotionStudio'
import { StudioDrafts } from './useStudioDraft'
import './studio.css'

export type StudioProps = {
  project: Project; revision: string; disabled: boolean; goal: string
  onChanged: (message: string) => void
  onRecord: () => void
  onBusy: (value: boolean) => void; onAdopted: () => void
  onPrototype: (project: Project) => void; onAskFix: (text: string) => void
}

export const studios = [
  ['motion', Spline, '轨迹示范', MotionStudio],
  ['genes', Dna, '玩法基因库', InventionStudio],
  ['lessons', Route, '逆向关卡', LessonStudio],
  ['twin', Footprints, '玩家分身', TwinStudio],
  ['adaptive', SlidersHorizontal, '局内导演', AdaptiveStudio],
  ['experience', NotebookTabs, '设计经验', ExperienceStudio],
  ['film', Clapperboard, '自动纪录片', DocumentaryStudio],
] as const
export type StudioTool = (typeof studios)[number][0]

export default function StudioDialog({ initial, onClose, ...props }: Omit<StudioProps, 'onBusy'> & {
  initial: StudioTool; onClose: () => void
}) {
  const [tool, setTool] = useState(initial)
  const [values] = useState(() => new Map<string, unknown>())
  const scope = [props.project.id, props.revision, tool].join('/')
  const [busy, setBusy] = useState(false)
  const tabs = useRef<HTMLElement>(null)
  useEffect(() => {
    // Disabling a focused action during a request moves DOM focus to body.
    if (!busy && document.activeElement === document.body) {
      tabs.current?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus({ preventScroll: true })
    }
  }, [busy, tool])
  useEffect(() => {
    const nav = tabs.current
    if (!nav) return
    const reveal = () => {
      const active = nav.querySelector<HTMLButtonElement>('[aria-pressed=true]')
      if (!active || nav.scrollWidth <= nav.clientWidth) return
      const bounds = nav.getBoundingClientRect(), item = active.getBoundingClientRect()
      if (item.left < bounds.left || item.right > bounds.right) {
        nav.scrollLeft += (item.left + item.right - bounds.left - bounds.right) / 2
      }
    }
    const observer = new ResizeObserver(reveal)
    observer.observe(nav)
    reveal()
    return () => observer.disconnect()
  }, [tool])
  const [, Icon, title, Content] = studios.find(row => row[0] === tool)!
  return <Modal wide portal className="mind-studio" onClose={() => { if (!busy) onClose() }}
    title={<><Icon size={19}/> {title} <small>{props.project.name} · {props.revision.slice(0, 8)}</small></>}>
    <nav ref={tabs} className="studio-tabs" aria-label="创作实验">
      {studios.map(([key, ItemIcon, name]) => <button key={key} disabled={busy} aria-pressed={tool === key}
        data-studio={key} onClick={() => setTool(key)}><ItemIcon size={15}/>{name}</button>)}
    </nav>
    {props.disabled && <p role="alert">工程已变化或正在制作，请关闭并刷新后再试。</p>}
    <StudioDrafts.Provider value={{ scope, values }}>
      <Content key={scope} {...props} disabled={props.disabled || busy} onBusy={setBusy}/>
    </StudioDrafts.Provider>
  </Modal>
}
