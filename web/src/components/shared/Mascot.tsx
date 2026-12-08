import { useEffect, useRef, useState } from 'react'
import { createMascotScene, type MascotMood, type MascotScene } from '../../mascot-scene'
import './Mascot.css'

/**
 * 首页桌面宠物：坐在输入框上沿的月亮星灵（身体在输入框后、小腿垂在前面）。
 * WebGL 按深度图做 2.5D 视差与光影（见 mascot-scene.ts），转向并被指针"照亮"；待机呼吸、眨眼、歪头，发梢随风摆动。
 * 跟着创作状态反应：选模板或 Skill 时点头并说一句，输入时看向输入框，提交时盯着水晶球施法，没能出发时有点失落。
 * 点击会说话并撒星星，连点会转晕。不支持 WebGL 时退回静态图片（台词照常）。
 */

const reduceMotion = () => document.documentElement.dataset.reduceMotion === 'true' || window.matchMedia('(prefers-reduced-motion: reduce)').matches

// 点击时的台词按草稿状态挑选：还没写 / 写了一点 / 可以发送 / 正在出发
const LINES = [
  '今天想做什么游戏？告诉我吧～',
  '水晶球里……我看见了一个好玩的世界！',
  '月亮说，你的创意会发光 ✦',
  '卡住了？试试从一个 Skill 开始～',
  '专家团已经待命啦，随时开工！',
  '要不要来点像素风？还是 3D？',
  '先写一句话就好，剩下的交给我们～',
]
const TYPING_LINES = [
  '玩法、画风、怎么赢，写得越具体越好～',
  '再多说一点点，我就懂啦～',
  '主角是谁？想想第一眼看到什么～',
]
const READY_LINES = [
  '写得真好！按 Ctrl + Enter 就出发～',
  '水晶球亮了，随时可以开工！',
  '想再改改也行，我等你～',
]
const BUSY_LINE = '别急别急，专家们正在集合～'
const DIZZY_LINE = '晕、晕了……别再戳啦～'
const LISTEN_LINE = '嗯嗯，我在听～'
const READY_LINE = '可以出发啦！按 Ctrl + Enter 或点发送～'
const LAUNCH_LINE = '收到！正在召集专家团……'
const FAILED_LINE = '哎呀，没能出发……看看上面的提示？'
const SPARKS = ['✦', '✧', '★', '⋆', '✦', '✧', '♥', '✦']

function greeting() {
  const h = new Date().getHours()
  if (h < 6) return '夜深了，做完这个就休息吧～'
  if (h < 11) return '早上好！今天也来造个世界吧～'
  if (h < 14) return '中午好，吃饱了才有灵感哦～'
  if (h < 18) return '下午好！灵感正在发光 ✦'
  return '晚上好，月亮出来陪你啦～'
}

type Burst = { id: number; sparks: { x: number; y: number; r: number; d: number; ch: string }[] }

type Props = {
  /** 当前选中的模板或 Skill 及其反馈台词；key 变化时说一次并点头 */
  pick?: { key: string; line: string } | null
  /** 输入框里的需求 */
  draft: string
  /** 当前可以发送 */
  ready: boolean
  /** 本次提交正在创建项目；成功会离开首页，所以在首页上结束就是没能出发 */
  launching: boolean
}

export default function Mascot({ pick, draft, ready, launching }: Props) {
  const root = useRef<HTMLButtonElement>(null)
  const stage = useRef<HTMLSpanElement>(null)
  const scene = useRef<MascotScene | null>(null)
  const [mode, setMode] = useState<'loading' | 'gl' | 'flat'>('loading')
  const [say, setSay] = useState<{ id: number; text: string } | null>(null)
  const [mood, setMood] = useState<'idle' | 'happy' | 'dizzy'>('idle')
  const [listening, setListening] = useState(false)
  const [sad, setSad] = useState(false)
  const [bursts, setBursts] = useState<Burst[]>([])
  const clicks = useRef<number[]>([])
  const lineIndex = useRef(Math.floor(Math.random() * LINES.length))
  const seq = useRef(0)
  const timers = useRef<number[]>([])
  const spokeAt = useRef(0)
  const listenTimer = useRef(0)
  const said = useRef({ listenAt: -1e9, ready: false })
  const prev = useRef({ pick: pick?.key, draft, ready, launching })

  const later = (fn: () => void, ms: number) => { timers.current.push(window.setTimeout(fn, ms)) }

  const speak = (text: string, ms = 4000) => {
    const id = ++seq.current
    spokeAt.current = Date.now()
    setSay({ id, text })
    later(() => setSay((cur) => (cur?.id === id ? null : cur)), ms)
  }
  /** 状态带出的顺口一句：刚说过话（如选模板时自动填入示例）就不插嘴；返回是否说出口 */
  const remark = (text: string) => {
    if (Date.now() - spokeAt.current < 3000) return false
    speak(text, 3200)
    return true
  }

  // 打招呼一次，并在卸载时清理所有计时器
  useEffect(() => {
    later(() => { if (!spokeAt.current) speak(greeting()) }, 700)
    const pending = timers.current
    return () => { pending.forEach(clearTimeout); clearTimeout(listenTimer.current) }
  }, [])

  // 跟着创作状态反应（只响应变化，挂载时的初始状态不算）
  useEffect(() => {
    const before = prev.current
    prev.current = { pick: pick?.key, draft, ready, launching }
    if (launching && !before.launching) {
      setSad(false)
      scene.current?.nod()
      speak(LAUNCH_LINE, 6000)
      return
    }
    if (!launching && before.launching) {
      setSad(true)
      later(() => setSad(false), 4000)
      speak(FAILED_LINE, 4500)
      return
    }
    if (launching) return
    if (pick && pick.key !== before.pick) {
      scene.current?.nod()
      scene.current?.smile(1000)
      speak(pick.line, 3600)
    }
    if (draft !== before.draft) {
      // 输入时看向输入框，停下 2.5 秒后回到平时的样子
      setListening(true)
      clearTimeout(listenTimer.current)
      listenTimer.current = window.setTimeout(() => setListening(false), 2500)
      if (!draft.trim()) said.current.ready = false
      else if (!before.draft.trim() && Date.now() - said.current.listenAt > 20000 && remark(LISTEN_LINE)) said.current.listenAt = Date.now()
    }
    // 写到可以发送时提醒一次（清空后重新计）；刚说过话就等下一次输入再说
    if (ready && !said.current.ready && draft.trim().length >= 8 && remark(READY_LINE)) {
      said.current.ready = true
      scene.current?.smile(800)
    }
  }, [pick?.key, draft, ready, launching])

  // 神态交给场景；场景晚于状态就绪时（mode 变成 gl）补发一次
  const pose: MascotMood = launching ? 'think' : sad ? 'sad' : listening ? 'listen' : 'calm'
  useEffect(() => { scene.current?.mood(pose) }, [pose, mode])

  // 创建 WebGL 场景；失败或上下文丢失时退回静态图片。
  // 每次挂载都新建画布：一张画布只有一个 WebGL 上下文，旧场景 dispose 时会 loseContext；
  // 开发模式下 StrictMode 双调用 effect、热更新都复用同一个 DOM，沿用旧画布会让新场景拿到已丢失的上下文而退回静态图。
  useEffect(() => {
    const host = stage.current
    if (!host) return
    const el = document.createElement('canvas')
    el.className = 'mascot-canvas'
    host.appendChild(el)
    let cancelled = false
    let own: MascotScene | null = null
    const release = () => {
      own?.dispose()
      if (scene.current === own) scene.current = null
      own = null
    }
    const fail = () => { if (cancelled) return; release(); setMode('flat') }
    createMascotScene(el, { reduced: reduceMotion(), onLost: fail })
      .then((s) => {
        if (cancelled) { s?.dispose(); return }
        if (!s) { fail(); return }
        own = scene.current = s
        setMode('gl')
      })
      .catch(fail)
    return () => { cancelled = true; release(); el.remove() }
  }, [])

  // 视线跟随：指针相对宠物的方向交给场景，不触发重渲染
  useEffect(() => {
    const el = root.current
    if (!el || reduceMotion()) return
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect()
      const dx = (e.clientX - (r.left + r.width / 2)) / window.innerWidth
      const dy = (e.clientY - (r.top + r.height / 2)) / window.innerHeight
      scene.current?.look(Math.max(-1, Math.min(1, dx * 2.4)), Math.max(-1, Math.min(1, dy * 2.4)))
    }
    const leave = () => scene.current?.idle()
    window.addEventListener('pointermove', move, { passive: true })
    document.addEventListener('pointerleave', leave)
    return () => {
      window.removeEventListener('pointermove', move)
      document.removeEventListener('pointerleave', leave)
    }
  }, [])

  const poke = () => {
    const now = Date.now()
    clicks.current = [...clicks.current.filter((t) => now - t < 1600), now]
    const id = ++seq.current
    const sparks = SPARKS.map((ch, i) => {
      const angle = (i / SPARKS.length) * Math.PI * 2 + Math.random() * .6
      const dist = 46 + Math.random() * 34
      return { x: Math.cos(angle) * dist, y: Math.sin(angle) * dist - 18, r: Math.random() * 240 - 120, d: Math.random() * 120, ch }
    })
    setBursts((list) => [...list.slice(-3), { id, sparks }])
    later(() => setBursts((list) => list.filter((b) => b.id !== id)), 1000)

    if (clicks.current.length >= 5) {
      clicks.current = []
      setMood('dizzy')
      scene.current?.dizzy()
      speak(DIZZY_LINE, 2400)
      later(() => setMood('idle'), 1500)
      return
    }
    if (mood === 'dizzy') return
    setMood('idle')
    requestAnimationFrame(() => setMood('happy'))
    scene.current?.hop()
    scene.current?.smile(700)
    later(() => setMood((m) => (m === 'happy' ? 'idle' : m)), 650)
    if (launching) { speak(BUSY_LINE); return }
    const lines = !draft.trim() ? LINES : ready ? READY_LINES : TYPING_LINES
    lineIndex.current = (lineIndex.current + 1) % lines.length
    speak(lines[lineIndex.current])
  }

  return (
    <button ref={root} type="button" className={`mascot is-${mood} is-${mode}`} aria-label="若境星灵，点我聊聊" onClick={poke}>
      <span className="mascot-halo" aria-hidden="true" />
      <span className="mascot-seat" aria-hidden="true" />
      {/* 画布由上面的 effect 按挂载创建并放进这里；舞台与宠物框同尺寸，场景按它的宽度换算留白 */}
      <span ref={stage} className="mascot-stage" aria-hidden="true" />
      {mode === 'flat' && <span className="mascot-flat" aria-hidden="true"><img src="/mascot.webp" alt="" draggable={false} /></span>}
      {/* 可点区域只到落座线，输入框上的小腿和透明区域不拦截点击。
          鼠标点击不让按钮拿焦点：不抢输入框的光标，之后按快捷键（如截图）也不会冒出键盘焦点框；Tab 键聚焦时照常显示 */}
      <span className="mascot-hit" aria-hidden="true" onMouseDown={(e) => e.preventDefault()}
        onPointerEnter={() => scene.current?.hover(true)} onPointerLeave={() => scene.current?.hover(false)} />
      <span className="mascot-twinkle t1" aria-hidden="true">✦</span>
      <span className="mascot-twinkle t2" aria-hidden="true">✧</span>
      <span className="mascot-twinkle t3" aria-hidden="true">✦</span>
      {bursts.map((b) => (
        <span key={b.id} className="mascot-burst" aria-hidden="true">
          {b.sparks.map((s, i) => (
            <i key={i} style={{ '--sx': `${s.x}px`, '--sy': `${s.y}px`, '--sr': `${s.r}deg`, animationDelay: `${s.d / 4}ms` } as React.CSSProperties}>{s.ch}</i>
          ))}
        </span>
      ))}
      {say && <span key={say.id} className="mascot-bubble" role="status">{say.text}</span>}
    </button>
  )
}
