import { useEffect, useRef, useState } from 'react'
import { createMascotScene, type MascotScene } from '../mascot-scene'
import './Mascot.css'

/**
 * 首页桌面宠物：坐在输入框上沿的月亮星灵（身体在输入框后、小腿垂在前面）。
 * WebGL 按深度图做 2.5D 视差与光影（见 mascot-scene.ts），转向并被指针"照亮"；待机呼吸，指针静止时缓缓环顾。
 * 点击会说话并撒星星，连点会转晕。不支持 WebGL 时退回静态图片。
 */

const reduceMotion = () => document.documentElement.dataset.reduceMotion === 'true' || window.matchMedia('(prefers-reduced-motion: reduce)').matches

const LINES = [
  '今天想做什么游戏？告诉我吧～',
  '水晶球里……我看见了一个好玩的世界！',
  '星星说，你的创意会发光 ✦',
  '卡住了？试试从一个 Skill 开始～',
  '专家团已经待命啦，随时开工！',
  '要不要来点像素风？还是 3D？',
  '先写一句话就好，剩下的交给我们～',
]
const DIZZY_LINE = '晕、晕了……别再戳啦～'
const SPARKS = ['✦', '✧', '★', '⋆', '✦', '✧', '♥', '✦']

function greeting() {
  const h = new Date().getHours()
  if (h < 6) return '夜深了，做完这个就休息吧～'
  if (h < 11) return '早上好！今天也来造个世界吧～'
  if (h < 14) return '中午好，吃饱了才有灵感哦～'
  if (h < 18) return '下午好！灵感正在发光 ✦'
  return '晚上好，星星都出来陪你啦～'
}

type Burst = { id: number; sparks: { x: number; y: number; r: number; d: number; ch: string }[] }

export default function Mascot() {
  const root = useRef<HTMLButtonElement>(null)
  const stage = useRef<HTMLSpanElement>(null)
  const scene = useRef<MascotScene | null>(null)
  const [mode, setMode] = useState<'loading' | 'gl' | 'flat'>('loading')
  const [say, setSay] = useState<{ id: number; text: string } | null>(null)
  const [mood, setMood] = useState<'idle' | 'happy' | 'dizzy'>('idle')
  const [bursts, setBursts] = useState<Burst[]>([])
  const clicks = useRef<number[]>([])
  const lineIndex = useRef(Math.floor(Math.random() * LINES.length))
  const seq = useRef(0)
  const timers = useRef<number[]>([])

  const later = (fn: () => void, ms: number) => { timers.current.push(window.setTimeout(fn, ms)) }

  const speak = (text: string, ms = 4000) => {
    const id = ++seq.current
    setSay({ id, text })
    later(() => setSay((cur) => (cur?.id === id ? null : cur)), ms)
  }

  // 打招呼一次，并在卸载时清理所有计时器
  useEffect(() => {
    later(() => speak(greeting()), 700)
    const pending = timers.current
    return () => pending.forEach(clearTimeout)
  }, [])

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
    later(() => setMood((m) => (m === 'happy' ? 'idle' : m)), 650)
    lineIndex.current = (lineIndex.current + 1) % LINES.length
    speak(LINES[lineIndex.current])
  }

  return (
    <button ref={root} type="button" className={`mascot is-${mood} is-${mode}`} aria-label="若境星灵，点我聊聊" onClick={poke}>
      <span className="mascot-halo" aria-hidden="true" />
      <span className="mascot-seat" aria-hidden="true" />
      {/* 画布由上面的 effect 按挂载创建并放进这里；舞台与宠物框同尺寸，场景按它的宽度换算留白 */}
      <span ref={stage} className="mascot-stage" aria-hidden="true" />
      {mode === 'flat' && <span className="mascot-flat" aria-hidden="true"><img src="/mascot.webp" alt="" draggable={false} /></span>}
      {/* 可点区域只到落座线，输入框上的小腿和透明区域不拦截点击 */}
      <span className="mascot-hit" aria-hidden="true" onPointerEnter={() => scene.current?.hover(true)} onPointerLeave={() => scene.current?.hover(false)} />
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
