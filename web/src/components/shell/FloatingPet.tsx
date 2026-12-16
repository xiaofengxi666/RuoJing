import { Component, useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { ArrowUp, Bell, LoaderCircle, Minus, PenLine, Sparkles } from 'lucide-react'
import { ApiError, api, errMsg } from '../../api'
import { useEvents, type Subscribe } from '../../events'
import { PET_ASK, PET_BUSY_CHAT, PET_CHAT, PET_HELLO, PET_SENT, PET_TOO_SHORT, petBusy, petReact, petRoute, petTarget, type PetState } from '../../pet-lines'
import type { PetScene } from '../../pet-scene'
import type { Project, ProjectChatSelection } from '../../types'
import { fmtRelative } from '../../ui'
import { savedPermissionMode } from '../team/ComposerPermissions'
import { useVoiceInput } from '../team/useVoiceInput'
import './FloatingPet.css'

/**
 * 应用内悬浮星灵：首页之外跟着创作者，播报当前项目的制作进展（规划、待确认、验收、任务完成、运行结束）。
 * 带骨骼的 3D 模型（pet-scene.ts）待机时悬浮呼吸、头跟着指针转；点一下歪头或捧起水晶球并说话，可以拖到不挡事的地方，也可以收成一枚小图标。
 * 平时只有她自己；点一下才叫出右上角的铃铛和脚下的快捷条，再点一下或点到别处收回。
 * 铃铛收着她说过的进展，需要创作者过目的（计划待确认、运行结束）计未读，有未读时铃铛自己露出来；
 * 快捷条可以打字或语音跟她说一句话：有任务在制作就作为补充要求转告，没有就在当前项目发起新任务。
 * 位置与收起状态记在 localStorage；不支持 WebGL 或模型加载失败时显示静态图，播报照常。
 */

const STORE_KEY = 'ruojing.pet'
const SIZE = 176   // 与 FloatingPet.css 的 --size 一致
const CHIP = 40    // 收起后的图标尺寸，与 .float-pet-chip 一致
const MARGIN = 8
const DOCK = 46    // 脚下快捷条占的高度（间距 6 + 条高 40），与 .float-pet-dock 一致
const INBOX = 300  // 消息面板的最大高度
const KEEP_NOTES = 30
const TEXT_MAX = 4000   // 补充要求的上限，比新任务的 8000 小，取小的

type Place = { right: number; bottom: number }
/** place 为 null 表示创作者还没拖动过，停在默认位置 */
type Saved = { place: Place | null; collapsed: boolean }

/** 默认位置：宽屏停在右下角（专家团页那里是制作面板的空白处）；窄屏时输入框横跨整行，停到它上方，不挡发送按钮 */
const restingPlace = (): Place => (window.innerWidth <= 1100 ? { right: 20, bottom: 236 } : { right: 28, bottom: 64 })

/** 记下的是想要的位置，显示时再按当前窗口收进可见范围：窗口缩小后放大，星灵会回到原处 */
const within = (place: Place, size: number, below = 0): Place => ({
  // 取整：画布落在半个像素上会被合成器再插值一次，发糊
  right: Math.round(Math.max(MARGIN, Math.min(place.right, window.innerWidth - size - MARGIN))),
  // below：脚下要留给快捷条的高度，贴着窗口底边时快捷条也露得出来
  bottom: Math.round(Math.max(MARGIN + below, Math.min(place.bottom, window.innerHeight - size - MARGIN))),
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

/** 她说过的一句进展，收在铃铛里 */
type Note = { id: number; text: string; at: string; alert: boolean; projectId: string; runId: string }

type Props = {
  /** 当前项目的事件流 */
  subscribe: Subscribe
  /** 这个页面不显示星灵（首页有坐在输入框上的那只，画布是全屏编辑器，试玩页不能挡住游戏画面）；事件照常接收，回来时还记得任务进度 */
  hidden: boolean
  onDismiss?: () => void
  /** 当前项目（最近打开的那个）；没有时说的话带回首页 */
  project: Project | null
  selectedChat: ProjectChatSelection | null
  /** 打开某次运行的制作记录 */
  onOpenRun: (projectId: string, runId: string) => void
  /** 星灵替创作者发起了新任务 */
  onStarted: (projectId: string, runId: string) => void
  /** 还没有项目：把想法带到首页的输入框 */
  onIdea: (text: string) => void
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

function Pet({ subscribe, hidden, onDismiss, project, selectedChat, onOpenRun, onStarted, onIdea }: Props) {
  const [saved, setSaved] = useState(load)
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 600px)').matches)
  const [, setViewport] = useState(0)
  const [mode, setMode] = useState<'loading' | 'gl' | 'flat'>('loading')
  const [say, setSay] = useState<{ id: number; text: string } | null>(null)
  /** 收起期间错过的最后一句，展开时补说 */
  const [news, setNews] = useState('')
  const [notes, setNotes] = useState<Note[]>([])
  const [unread, setUnread] = useState(0)
  /** 点她一下才叫出铃铛和快捷条，平时只有她自己 */
  const [tools, setTools] = useState(false)
  const [inbox, setInbox] = useState(false)
  const [compose, setCompose] = useState(false)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLButtonElement>(null)
  const bell = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const stage = useRef<HTMLSpanElement>(null)
  const scene = useRef<PetScene | null>(null)
  const brain = useRef<PetState>({})
  const seq = useRef(0)
  const noteSeq = useRef(0)
  const timers = useRef<number[]>([])
  const chat = useRef(0)
  const drag = useRef<{ id: number; x: number; y: number; from: Place; moved: boolean } | null>(null)
  const skipClick = useRef(false)
  /** 没发出去的那句话的发送标识：重试时沿用，后端据此去重 */
  const unsent = useRef<{ project: string; chat: string; text: string; route: ReturnType<typeof petRoute>; id: string; permission: 'auto' | 'ask' } | null>(null)
  const sendPending = useRef(false)
  const inboxId = useId()

  const shown = !hidden && !narrow
  const open = shown && (!!onDismiss || !saved.collapsed)
  const voice = useVoiceInput({ onChange: setText, disabled: sending || !open, maxLength: TEXT_MAX })
  /** 话写到一半、正在聆听或发送：这时不收起铃铛和快捷条 */
  const engaged = useRef(false)
  engaged.current = !!text.trim() || voice.active || sending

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
    if (!cue || !event.run_id) return
    // 不在场（首页、试玩页）或收起时也记下来，回来能在铃铛里翻到
    const note: Note = { id: ++noteSeq.current, text: cue.text, at: event.ts, alert: !!cue.alert, projectId: event.project_id, runId: event.run_id }
    setNotes(list => [note, ...list].slice(0, KEEP_NOTES))
    if (cue.alert && !inbox) setUnread(count => count + 1)
    if (open) {
      speak(cue.text, 6000)
      if (cue.motion) scene.current?.play(cue.motion)
    } else if (shown) setNews(cue.text)
  })

  // 离开或收起时合上铃铛、消息面板和输入条；没发出去的话留着
  useEffect(() => {
    if (!open) { setTools(false); setInbox(false); setCompose(false) }
  }, [open])

  // 点到别处就收回铃铛和快捷条，像菜单一样
  useEffect(() => {
    if (!tools) return
    const outside = (event: PointerEvent) => {
      if (engaged.current || root.current?.contains(event.target as Node)) return
      setTools(false); setInbox(false); setCompose(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [tools])

  useEffect(() => {
    if (!inbox) return
    panel.current?.focus({ preventScroll: true })
    const outside = (event: PointerEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !bell.current?.contains(target)) setInbox(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [inbox])

  // 在快捷条上点了麦克风：开始聆听就展开输入条，识别出的字看得见
  useEffect(() => {
    if (voice.active) setCompose(true)
  }, [voice.active])

  // 输入条一打开就说清楚话会交给谁：她跟着的是最近打开的项目，创作者此刻可能在别的页面
  useEffect(() => {
    if (!compose) return
    input.current?.focus({ preventScroll: true })
    speak(petTarget(project?.name ?? null), 6000)
  }, [compose])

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
    import('../../pet-scene')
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

  if (!open) {
    const spot = within(saved.place ?? restingPlace(), CHIP)
    const label = news ? `星灵有新消息：${news}` : unread ? `星灵有 ${unread} 条消息等你看` : '叫出星灵'
    return <button type="button" className={'float-pet-chip' + (news || unread ? ' has-news' : '')} style={spot} title={label} aria-label={label}
      onClick={() => {
        store({ ...saved, collapsed: false })
        if (news) { speak(news, 6000); setNews('') }
      }}>
      <Sparkles size={18} aria-hidden="true" />
    </button>
  }

  const spot = within(saved.place ?? restingPlace(), SIZE, DOCK)
  type Drag = NonNullable<typeof drag.current>
  const dragged = (event: ReactPointerEvent, state: Drag) => within({
    right: state.from.right - (event.clientX - state.x),
    bottom: state.from.bottom - (event.clientY - state.y),
  }, SIZE, DOCK)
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
    // 再点一下收回铃铛和快捷条；话写到一半时不收
    if (tools && !engaged.current) { setTools(false); setInbox(false); setCompose(false); return }
    setTools(true)
    // 歪头和捧球轮着来
    scene.current?.play(chat.current % 2 ? 'lift' : 'tilt')
    const lines = petBusy(brain.current) ? PET_BUSY_CHAT : PET_CHAT
    chat.current = (chat.current + 1) % lines.length
    speak(lines[chat.current])
  }

  const toggleInbox = () => {
    // 有未读时铃铛会自己露出来；从那里点开也把快捷条一起叫出来，点到别处时一并收回
    setTools(true)
    setInbox(value => !value)
    setUnread(0)
  }
  const send = async () => {
    const value = text.trim()
    if (sendPending.current || voice.active) return
    if (value.length < 2) { speak(PET_TOO_SHORT); return }
    if (!project) {
      onIdea(value)
      setText('')
      return
    }
    sendPending.current = true
    setSending(true)
    const heard = seq.current
    try {
      const chats = selectedChat?.project_id === project.id ? selectedChat : await api.conversations(project.id)
      let attempt = unsent.current
      if (!attempt || attempt.project !== project.id || attempt.chat !== chats.active_id || attempt.text !== value) {
        attempt = { project: project.id, chat: chats.active_id, text: value, route: petRoute(await api.activeRuns(project.id), chats),
          id: crypto.randomUUID(), permission: savedPermissionMode() === 'ask' ? 'ask' : 'auto' }
      }
      const { route } = attempt
      unsent.current = attempt
      if (route.kind === 'steer') {
        await api.steerRun(route.runId, value, attempt.id)
      } else if (route.kind === 'start') {
        // 这里看不到权限选项：沿用创作者选过的「逐项确认」，但不替他开启完全访问
        const run = await api.createRun(project.id, { prompt: value, mode: 'auto', conversation_id: attempt.chat,
          permission_mode: attempt.permission }, attempt.id)
        onStarted(project.id, run.id)
      }
      unsent.current = null
      // 请求返回前运行的事件可能已经到了（比如一开工就失败）：她播报过进展，就不再用「收到」盖住它
      if (seq.current === heard) {
        speak(PET_SENT[route.kind], 6000)
        scene.current?.play(route.kind === 'review' ? 'tilt' : 'lift')
      }
      // 计划待确认：话留在输入条里，方便抄进计划卡片
      if (route.kind === 'review') onOpenRun(project.id, route.runId)
      else { setText(''); setCompose(false) }
    } catch (failure) {
      if (failure instanceof ApiError && [400, 404, 409, 422].includes(failure.status)) unsent.current = null
      speak(errMsg(failure), 8000)
    } finally {
      sendPending.current = false
      setSending(false)
    }
  }

  // 气泡默认在左上；星灵被拖到左半屏或贴近顶部时换到另一侧，免得伸出窗口
  const onLeft = spot.right + SIZE / 2 > window.innerWidth / 2
  const above = window.innerHeight - spot.bottom - SIZE
  const nearTop = above < 96
  // 消息面板默认开在头顶；上方放不下时开在身侧，高度不超过她头顶到窗口底边的距离
  const inboxAside = above < INBOX + 16
  const inboxHeight = inboxAside ? Math.min(INBOX, spot.bottom + SIZE - MARGIN) : INBOX
  const bellLabel = unread ? `星灵的消息，${unread} 条未读` : '星灵的消息'
  return <div ref={root} className={`float-pet is-${mode}` + (onLeft ? ' on-left' : '') + (nearTop ? ' near-top' : '') + (inboxAside ? ' inbox-aside' : '')} style={spot}>
    <button ref={body} type="button" className="float-pet-body" aria-label="若境星灵，点我叫出消息、输入和语音，按住可以拖动" aria-expanded={tools}
      onPointerDown={press} onPointerMove={move} onPointerUp={lift} onPointerCancel={lift} onClick={poke}>
      <span className="float-pet-poster" aria-hidden="true" />
      {/* 画布由场景创建并放进这里 */}
      <span ref={stage} className="float-pet-stage" aria-hidden="true" />
    </button>
    <button type="button" className="float-pet-hide" aria-label="收起星灵" title="收起星灵" onClick={onDismiss ?? (() => store({ ...saved, collapsed: true }))}>
      <Minus size={13} aria-hidden="true" />
    </button>
    {/* 铃铛平时不显示；有需要过目的未读消息时自己露出来 */}
    {(tools || unread > 0) && <button ref={bell} type="button" className="float-pet-bell" aria-label={bellLabel} title={bellLabel}
      aria-haspopup="dialog" aria-expanded={inbox} aria-controls={inbox ? inboxId : undefined} onClick={toggleInbox}>
      <Bell size={14} aria-hidden="true" />
      {unread > 0 && <span className="float-pet-badge" aria-hidden="true">{unread > 9 ? '9+' : unread}</span>}
    </button>}
    {inbox && <div ref={panel} id={inboxId} className="float-pet-inbox" role="dialog" aria-label="星灵的消息" tabIndex={-1}
      style={{ maxHeight: inboxHeight }} onKeyDown={event => {
        if (event.key === 'Escape') { event.stopPropagation(); setInbox(false); bell.current?.focus({ preventScroll: true }) }
      }}>
      <div className="float-pet-inbox-head">
        <strong>星灵的消息</strong>
        {notes.length > 0 && <button type="button" onClick={() => setNotes([])}>清空</button>}
      </div>
      {notes.length ? <ul>
        {notes.map(note => <li key={note.id}>
          <button type="button" className={'float-pet-note' + (note.alert ? ' is-alert' : '')} title="查看制作记录"
            onClick={() => { setInbox(false); onOpenRun(note.projectId, note.runId) }}>
            <span>{note.text}</span>
            <small>{fmtRelative(note.at)}</small>
          </button>
        </li>)}
      </ul> : <p className="float-pet-inbox-empty">还没有消息，有进展我会记在这里～</p>}
    </div>}
    {/* 输入条空着且焦点离开时自动收回快捷条 */}
    {tools && <div className={'float-pet-dock' + (compose ? ' is-compose' : '')} onBlur={event => {
      if (compose && !event.currentTarget.contains(event.relatedTarget) && !engaged.current) setCompose(false)
    }}>
      {compose ? <>
        <input ref={input} type="text" value={text} maxLength={TEXT_MAX} readOnly={sending} placeholder={PET_ASK}
          aria-label={project ? `跟星灵说想做的事，会转告「${project.name}」的专家团` : '跟星灵说想做的事，会带回首页'}
          onChange={event => setText(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); void send() }
            if (event.key === 'Escape') { event.preventDefault(); setCompose(false) }
          }} />
        {voice.button}
        <button type="button" className="float-pet-send" aria-label="发送给星灵" title="发送" disabled={sending || voice.active || text.trim().length < 2} onClick={() => void send()}>
          {sending ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> : <ArrowUp size={17} aria-hidden="true" />}
        </button>
      </> : <>
        <button type="button" className="float-pet-write" aria-label="写给星灵" title="写给星灵" onClick={() => setCompose(true)}>
          <PenLine size={17} aria-hidden="true" />
        </button>
        {voice.button}
      </>}
    </div>}
    {voice.feedback ? <div className="float-pet-voice">{voice.feedback}</div>
      : say && !inbox && <span key={say.id} className="float-pet-bubble" role="status">{say.text}</span>}
  </div>
}
