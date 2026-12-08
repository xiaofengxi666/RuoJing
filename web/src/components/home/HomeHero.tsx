import { lazy, Suspense, useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject, type SyntheticEvent } from 'react'
import { ArrowLeft, Rotate3d } from 'lucide-react'

const StarSpirit = lazy(() => import('../shared/StarSpirit'))

type Props = {
  inputRef: RefObject<HTMLTextAreaElement | null>
  expandedSettings: boolean
  mascot: ReactNode
  children: ReactNode
}

export default function HomeHero({ inputRef, expandedSettings, mascot, children }: Props) {
  const [writing, setWriting] = useState(expandedSettings)
  const stage = useRef<HTMLDivElement>(null)
  const editorEvents = useRef(new WeakSet<Event>())
  const editorPress = useRef<PointerEvent | null>(null)

  useEffect(() => {
    if (expandedSettings) setWriting(true)
  }, [expandedSettings])

  // React capture also sees the form's menus rendered in document.body.
  // Their clicks and focus changes belong to the editor even outside its DOM subtree.
  const insideEditor = (event: SyntheticEvent) => {
    editorEvents.current.add(event.nativeEvent)
    if (event.target === inputRef.current) setWriting(true)
  }

  useEffect(() => {
    if (!writing) return
    const classifyPress = (event: PointerEvent) => {
      if (editorPress.current !== event) editorPress.current = null
    }
    const leaveOnOutside = (event: Event) => {
      // Finish a pointer click on the example shelf before moving its target.
      if (event.type === 'focusin' && event.target instanceof Element && !event.target.matches(':focus-visible')) return
      // The expanding field can move away from a held pointer before its click lands.
      if (event instanceof MouseEvent && event.detail && editorPress.current) return
      if (!editorEvents.current.has(event)) setWriting(false)
    }
    document.addEventListener('pointerdown', classifyPress)
    document.addEventListener('click', leaveOnOutside)
    document.addEventListener('focusin', leaveOnOutside)
    return () => {
      document.removeEventListener('pointerdown', classifyPress)
      document.removeEventListener('click', leaveOnOutside)
      document.removeEventListener('focusin', leaveOnOutside)
    }
  }, [writing])

  const collapse = () => {
    setWriting(false)
    stage.current?.focus({ preventScroll: true })
  }

  const handleKey = (event: KeyboardEvent) => {
    if (!writing || event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return
    if (event.target instanceof Element && event.target.closest('[role="dialog"]')) return
    event.preventDefault()
    event.stopPropagation()
    collapse()
  }

  return <div className="moon-home-hero" ref={stage} data-mode={writing ? 'write' : 'browse'} tabIndex={-1}>
    <div className="moon-home-copy">
      <div className="moon-headings">
        <div className="hero-title moon-title-browse" aria-hidden={writing}>
          <h1>想做<wbr/><span>什么游戏？</span></h1>
          <p>描述玩法，或选择一个灵感模板。</p>
        </div>
        <div className="hero-title moon-title-write" aria-hidden={!writing}>
          <h1>描述你的<span>游戏创意</span></h1>
          <p>玩家要做什么、怎样操作、如何获胜？</p>
        </div>
      </div>
      <div className="moon-editor"
        onPointerDownCapture={event => { editorPress.current = event.nativeEvent }}
        onClickCapture={insideEditor} onFocusCapture={insideEditor} onKeyDown={handleKey}>
        {mascot}
        {children}
        <button className="moon-return" type="button" inert={!writing} aria-hidden={!writing} title="收起输入框（Esc）" onClick={collapse}>
          <ArrowLeft size={14} />收起输入框
        </button>
      </div>
    </div>
    <div className="moon-home-art" inert={writing} aria-hidden={writing}>
      <div className="moon-orbit" aria-hidden="true" />
      <div className="moon-orbit outer" aria-hidden="true" />
      <div className="moon-figurine" role="img" aria-label="若境星灵手捧星球，坐在月环前">
        <div className="moon-figurine-poster" aria-hidden="true" />
        <Suspense fallback={null}><StarSpirit /></Suspense>
      </div>
      <div className="moon-art-caption"><strong>若境星灵</strong><span><Rotate3d size={13} />拖动旋转</span></div>
    </div>
  </div>
}
