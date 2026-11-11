import { Component, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { Minus, Sparkles } from 'lucide-react'
import { useEvents, type Subscribe } from '../events'
import { PET_BUSY_CHAT, PET_CHAT, PET_HELLO, petBusy, petReact, type PetState } from '../pet-lines'
import type { PetScene } from '../pet-scene'
import './FloatingPet.css'

/**
 * 应用内悬浮星灵：首页之外跟着创作者，播报当前项目的制作进展（规划、待确认、验收、任务完成、运行结束）。
 * 带骨骼的 3D 模型（pet-scene.ts）待机时悬浮呼吸、头跟着指针转；点一下歪头或捧起水晶球并说话，可以拖到不挡事的地方，也可以收成一枚小图标。
 * 位置与收起状态记在 localStorage；不支持 WebGL 或模型加载失败时显示静态图，播报照常。
 */

const STORE_KEY = 'ruojing.pet'
const SIZE = 148   // 与 FloatingPet.css 的 --size 一致
const CHIP = 40    // 收起后的图标尺寸，与 .float-pet-chip 一致
const MARGIN = 8

type Place = { right: number; bottom: number }
/** place 为 null 表示创作者还没拖动过，停在默认位置 */
type Saved = { place: Place | null; collapsed: boolean }

/** 默认位置：宽屏停在右下角（专家团页那里是制作面板的空白处）；窄屏时输入框横跨整行，停到它上方，不挡发送按钮 */
const restingPlace = (): Place => (window.innerWidth <= 1100 ? { right: 20, bottom: 236 } : { right: 28, bottom: 64 })

/** 记下的是想要的位置，显示时再按当前窗口收进可见范围：窗口缩小后放大，星灵会回到原处 */
const within = (place: Place, size: number): Place => ({
  right: Math.max(MARGIN, Math.min(place.right, window.innerWidth - size - MARGIN)),
  bottom: Math.max(MARGIN, Math.min(place.bottom, window.innerHeight - size - MARGIN)),
})

const load = (): Saved => {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) ?? 'null')
    if (saved) {
      const moved = Number.isFinite(saved.right) && Number.isFinite(saved.bottom)
      return { place: moved ? { right: saved.right, bottom: saved.bottom } : null, collapsed: saved.collapsed === true }
    }
  } catch { /* 记录损坏时回到默认位置 */ }
  return { place: null, collapsed: false }
}

const unit = (value: number) => Math.max(-1, Math.min(1, value))

type Props = {
  /** 当前项目的事件流 */
  subscribe: Subscribe
  /** 这个页面不显示星灵（首页有坐在输入框上的那只，画布是全屏编辑器，试玩页不能挡住游戏画面）；事件照常接收，回来时还记得任务进度 */
  hidden: boolean
}

/** 星灵只是陪伴：她自己出错时安静地消失，不能连累整个应用白屏（错误边界只能用类组件写） */
class PetBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() { return this.state.failed ? null : this.props.children }
}

export default function FloatingPet(props: Props) {
  return <PetBoundary><Pet {...props} /></PetBoundary>
}

function Pet({ subscribe, hidden }: Props) {
  const [saved, setSaved] = useState(load)
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 600px)').matches)
  const [, setViewport] = useState(0)
  const [mode, setMode] = useState<'loading' | 'gl' | 'flat'>('loading')
  const [say, setSay] = useState<{ id: number; text: string } | null>(null)
  /** 收起期间错过的最后一句，展开时补说 */
  const [news, setNews] = useState('')
  const body = useRef<HTMLButtonElement>(null)
  const stage = useRef<HTMLSpanElement>(null)
  const scene = useRef<PetScene | null>(null)
  const brain = useRef<PetState>({})
  const seq = useRef(0)
  const timers = useRef<number[]>([])
  const chat = useRef(0)
  const drag = useRef<{ id: number; x: number; y: number; from: Place; moved: boolean } | null>(null)
  const skipClick = useRef(false)

  const shown = !hidden && !narrow
  const open = shown && !saved.collapsed

  const store = (next: Saved) => {
    setSaved(next)
    localStorage.setItem(STORE_KEY, JSON.stringify({ ...next.place, collapsed: next.collapsed }))
  }

  const speak = (text: string, ms = 5000) => {
    const id = ++seq.current
    setSay({ id, text })
    timers.current.push(window.setTimeout(() => setSay(current => (current?.id === id ? null : current)), ms))
  }

  useEffect(() => {
    const media = window.matchMedia('(max-width: 600px)')
    // 窗口变化时重新判断宽度并重算位置；媒体查询的 change 事件不一定触发（窗口从隐藏恢复时），两个都听
    const onResize = () => { setNarrow(media.matches); setViewport(tick => tick + 1) }
    media.addEventListener('change', onResize)
    window.addEventListener('resize', onResize)
    const pending = timers.current
    return () => {
      media.removeEventListener('change', onResize)
      window.removeEventListener('resize', onResize)
      pending.forEach(clearTimeout)
    }
  }, [])

  // 第一次露面打个招呼；已经在播报就不插嘴
  useEffect(() => {
    if (!open || seq.current) return
    const timer = window.setTimeout(() => { if (!seq.current) speak(PET_HELLO) }, 900)
    return () => clearTimeout(timer)
  }, [open])

  useEvents(subscribe, event => {
    const { state, cue } = petReact(brain.current, event)
    brain.current = state
    if (!cue) return
    if (open) {
      speak(cue.text, 6000)
      if (cue.motion) scene.current?.play(cue.motion)
    } else if (shown) setNews(cue.text)
  })

  // 展开时才创建场景，收起或离开时释放 WebGL 上下文
  useEffect(() => {
    const host = stage.current
    if (!open || !host) return
    let cancelled = false
    let own: PetScene | null = null
    const release = () => {
      own?.dispose()
      if (scene.current === own) scene.current = null
      own = null
    }
    const fail = () => { if (cancelled) return; release(); setMode('flat') }
    setMode('loading')
    // three.js 体积大，按需加载，不进首屏
    import('../pet-scene')
      .then(module => module.createPetScene(host, fail))
      .then(created => {
        if (cancelled) { created.dispose(); return }
        own = scene.current = created
        setMode('gl')
      })
      .catch(fail)
    return () => { cancelled = true; release() }
  }, [open])

  // 视线跟随：指针相对星灵的方向交给场景，不触发重渲染
  useEffect(() => {
    if (!open) return
    const move = (event: PointerEvent) => {
      const box = body.current?.getBoundingClientRect()
      if (!box) return
      // 星灵多半待在角落，按大半个窗口的距离归一，指针远近才看得出差别
      scene.current?.look(
        unit((event.clientX - (box.left + box.width / 2)) / (window.innerWidth * .7)),
        unit((event.clientY - (box.top + box.height * .4)) / (window.innerHeight * .7)),
      )
    }
    const leave = () => scene.current?.rest()
    window.addEventListener('pointermove', move, { passive: true })
    document.addEventListener('pointerleave', leave)
    return () => {
      window.removeEventListener('pointermove', move)
      document.removeEventListener('pointerleave', leave)
    }
  }, [open])

  if (!shown) return null

  if (saved.collapsed) {
    const spot = within(saved.place ?? restingPlace(), CHIP)
    const label = news ? `星灵有新消息：${news}` : '叫出星灵'
    return <button type="button" className={'float-pet-chip' + (news ? ' has-news' : '')} style={spot} title={label} aria-label={label}
      onClick={() => {
        store({ ...saved, collapsed: false })
        if (news) { speak(news, 6000); setNews('') }
      }}>
      <Sparkles size={18} aria-hidden="true" />
    </button>
  }

  const spot = within(saved.place ?? restingPlace(), SIZE)
  type Drag = NonNullable<typeof drag.current>
  const dragged = (event: ReactPointerEvent, state: Drag) => within({
    right: state.from.right - (event.clientX - state.x),
    bottom: state.from.bottom - (event.clientY - state.y),
  }, SIZE)
  const press = (event: ReactPointerEvent<HTMLButtonElement>) => {
    skipClick.current = false
    if (event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, from: spot, moved: false }
  }
  const move = (event: ReactPointerEvent) => {
    const state = drag.current
    if (!state || state.id !== event.pointerId) return
    // 手抖几个像素仍算点击
    if (!state.moved && Math.hypot(event.clientX - state.x, event.clientY - state.y) < 5) return
    state.moved = true
    // 位置在事件里当场算好：更新函数要到重绘时才执行，那时可能已经松手、拖动状态已清空
    const place = dragged(event, state)
    setSaved(current => ({ ...current, place }))
  }
  const lift = (event: ReactPointerEvent) => {
    const state = drag.current
    if (!state || state.id !== event.pointerId) return
    if (state.moved) {
      skipClick.current = true   // 拖动结束时的那次 click 不算戳她
      store({ ...saved, place: dragged(event, state) })
    }
    drag.current = null
  }
  const poke = () => {
    if (skipClick.current) { skipClick.current = false; return }
    // 歪头和捧球轮着来
    scene.current?.play(chat.current % 2 ? 'lift' : 'tilt')
    const lines = petBusy(brain.current) ? PET_BUSY_CHAT : PET_CHAT
    chat.current = (chat.current + 1) % lines.length
    speak(lines[chat.current])
  }

  // 气泡默认在左上；星灵被拖到左半屏或贴近顶部时换到另一侧，免得伸出窗口
  const onLeft = spot.right + SIZE / 2 > window.innerWidth / 2
  const nearTop = window.innerHeight - spot.bottom - SIZE < 96
  return <div className={`float-pet is-${mode}` + (onLeft ? ' on-left' : '') + (nearTop ? ' near-top' : '')} style={spot}>
    <button ref={body} type="button" className="float-pet-body" aria-label="若境星灵，点我聊聊，按住可以拖动"
      onPointerDown={press} onPointerMove={move} onPointerUp={lift} onPointerCancel={lift} onClick={poke}>
      <span className="float-pet-glow" aria-hidden="true" />
      <span className="float-pet-poster" aria-hidden="true" />
      {/* 画布由场景创建并放进这里 */}
      <span ref={stage} className="float-pet-stage" aria-hidden="true" />
    </button>
    <button type="button" className="float-pet-hide" aria-label="收起星灵" title="收起星灵" onClick={() => store({ ...saved, collapsed: true })}>
      <Minus size={13} aria-hidden="true" />
    </button>
    {say && <span key={say.id} className="float-pet-bubble" role="status">{say.text}</span>}
  </div>
}
