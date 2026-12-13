import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent, type RefObject } from 'react'
import {
  Brush, Check, Circle, Eye, EyeOff, List, LoaderCircle, MessageSquarePlus, MousePointerSquareDashed,
  PanelRightClose, PanelRightOpen, Pause, PencilLine, Play, Redo2, Scan, Sparkles, Square, Trash2, Undo2,
} from 'lucide-react'
import { api, errMsg } from '../../api'
import { MARK_COLORS, annotationPrompt, markBadge, markBounds, markCrop, paintMarks, type Mark, type Point } from '../../play-annotation'
import { engineerFor, useToast } from '../../ui'
import type { Project, Run } from '../../types'
import Modal from '../shared/Modal'
import './play-annotation.css'

type Props = {
  project: Project
  frame: RefObject<HTMLIFrameElement | null>
  src: string
  revision?: string
  disabled?: boolean
  onStarted?: (run: Run) => void
  placement?: 'sidebar' | 'stage'
}
type Captured = { blob: Blob; url: string; width: number; height: number; paused: boolean; canPick: boolean }
type Connection = { id: string; target: Window; origin: string }
type MarkDetails = Pick<Mark, 'comment' | 'entity'>

const tools = [
  { id: 'brush', label: '画笔', Icon: Brush },
  { id: 'rect', label: '方框', Icon: Square },
  { id: 'ellipse', label: '椭圆', Icon: Circle },
  { id: 'pin', label: '批注', Icon: MessageSquarePlus },
] as const

export default function PlayAnnotation(props: Props) {
  const [open, setOpen] = useState(false)
  const supported = props.project.engine === 'web' || props.project.engine === 'dsl'
  if (!supported) return null
  function returnToPlay() {
    setOpen(false)
    requestAnimationFrame(() => props.frame.current?.focus({ preventScroll: true }))
  }
  return <>
    <button type="button" className={props.placement === 'sidebar' ? 'cv-icon' : props.placement === 'stage' ? '' : 'text-button'}
      title={props.src && !props.revision ? '标注需要可固定版本的试玩画面' : '标注修改'} aria-label="标注修改"
      disabled={!props.src || !props.revision || props.disabled} onClick={() => setOpen(true)}>
      <PencilLine size={props.placement === 'stage' ? 18 : 14} />
      {props.placement !== 'sidebar' && <span>{props.placement === 'stage' ? '标注' : '标注修改'}</span>}
    </button>
    {open && props.revision && <AnnotationEditor {...props} revision={props.revision} close={returnToPlay} />}
  </>
}

function AnnotationEditor({ project, frame, src, revision, disabled, close, onStarted }: Props & { revision: string; close: () => void }) {
  const toast = useToast()
  const [shot, setShot] = useState<Captured | null>(null)
  const [error, setError] = useState('')
  const [tool, setTool] = useState<Mark['tool']>('brush')
  const [color, setColor] = useState<NonNullable<Mark['color']>>(MARK_COLORS[0].value)
  const [comparing, setComparing] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [history, setHistory] = useState<Mark[][]>([[]])
  const [step, setStep] = useState(0)
  const [details, setDetails] = useState<Record<string, MarkDetails>>({})
  const [editing, setEditing] = useState<{ id: string; focus: boolean } | null>(null)
  const selectedChip = useRef<HTMLButtonElement>(null)
  const drawing = history[step]
  const marks = drawing.map(mark => ({ ...mark, ...details[mark.id] }))
  const selectedIndex = marks.findIndex(mark => mark.id === editing?.id)
  const selected = marks[selectedIndex]
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [pending, setPending] = useState<Mark | null>(null)
  const locked = busy || !!pending
  const gesture = useRef<{ pointer: number; mark: Mark } | null>(null)
  const sending = useRef(false)
  const overlay = useRef<HTMLCanvasElement>(null)
  const photo = useRef<HTMLImageElement>(null)
  const connection = useRef<Connection | null>(null)
  const lastUpload = useRef<{ drawing: string; id: string } | null>(null)

  function record(next: Mark[]) {
    const previous = history.slice(Math.max(0, step - 39), step + 1)
    setHistory([...previous, next])
    setStep(previous.length)
  }

  function updateDetails(id: string, change: MarkDetails) {
    setDetails(current => Object.hasOwn(current, id) ? { ...current, [id]: { ...current[id], ...change } } : current)
  }

  function finishComment() {
    const target = selectedChip.current?.getClientRects().length ? selectedChip.current : overlay.current
    target?.focus({ preventScroll: true })
    setEditing(null)
  }

  function selectStep(next: number) {
    setComparing(false)
    setEditing(null)
    setStep(next)
  }

  useLayoutEffect(() => {
    selectedChip.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [editing?.id, collapsed])

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (locked || event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)) return
      if (!(event.target instanceof HTMLElement) || !event.target.closest('.play-annotation') || event.target.matches('input,textarea')) return
      const key = event.key.toLowerCase()
      if (key !== 'z' && key !== 'y') return
      event.preventDefault()
      const next = step + (key === 'y' || event.shiftKey ? 1 : -1)
      if (next >= 0 && next < history.length) selectStep(next)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [locked, step, history.length])

  useEffect(() => {
    const element = frame.current
    const target = element?.contentWindow
    if (!element || !target) { setError('试玩窗口尚未就绪。'); return }
    const origin = new URL(src).origin
    const id = crypto.randomUUID()
    let url = '', waiting = true
    const release = () => target.postMessage({ type: 'ruojing.edit.release', id }, origin)
    const timer = window.setTimeout(() => {
      if (!waiting) return
      waiting = false
      release()
      setError('读取当前画面超时，请重试。')
    }, 15000)
    const receive = (event: MessageEvent) => {
      if (event.source !== target || event.origin !== origin || event.data?.id !== id) return
      const data = event.data
      if (data.type === 'ruojing.edit.picked') {
        if (typeof data.mark === 'string' && typeof data.entityType === 'string' && data.entityType.length > 0 && data.entityType.length <= 120 &&
            Number.isSafeInteger(data.entityId) && data.entityId > 0) {
          updateDetails(data.mark, { entity: { type: data.entityType, id: data.entityId } })
        }
        return
      }
      if (!waiting || !['ruojing.edit.frame', 'ruojing.edit.error'].includes(data.type)) return
      waiting = false
      window.clearTimeout(timer)
      if (data.type === 'ruojing.edit.error' || !(data.image instanceof Blob) || data.image.type !== 'image/png' ||
          !data.image.size || data.image.size > 12 * 1024 * 1024 ||
          ![data.width, data.height].every(n => Number.isInteger(n) && n > 0 && n <= 32768)) {
        release()
        setError('无法读取试玩画面。' + (typeof data.message === 'string' ? data.message.slice(0, 240) : '请重新定格。'))
        return
      }
      url = URL.createObjectURL(data.image)
      setShot({ blob: data.image, url, width: data.width, height: data.height, paused: data.paused === true, canPick: data.canPick === true })
    }
    connection.current = { id, origin, target }
    const capture = () => { if (waiting) target.postMessage({ type: 'ruojing.edit.capture', id }, origin) }
    window.addEventListener('message', receive)
    element.addEventListener('load', capture)
    capture()
    return () => {
      release()
      connection.current = null
      window.clearTimeout(timer)
      element.removeEventListener('load', capture)
      window.removeEventListener('message', receive)
      if (url) URL.revokeObjectURL(url)
    }
  }, [src, revision, frame, attempt])

  const [decoded, setDecoded] = useState(false)
  useLayoutEffect(() => {
    const ctx = overlay.current?.getContext('2d')
    if (ctx && decoded) paintMarks(ctx, pending ? [...drawing, pending] : drawing)
  }, [drawing, pending, decoded])

  function point(event: PointerEvent<HTMLCanvasElement>): Point {
    const rect = event.currentTarget.getBoundingClientRect()
    const unit = (value: number) => Math.max(0, Math.min(1, value))
    return { x: unit((event.clientX - rect.left) / rect.width), y: unit((event.clientY - rect.top) / rect.height) }
  }
  function start(event: PointerEvent<HTMLCanvasElement>) {
    if (busy || !decoded || gesture.current || event.button !== 0 || !event.isPrimary) return
    if (comparing) { setComparing(false); return }
    const position = point(event)
    const { width, height, clientWidth } = event.currentTarget
    const hit = [...drawing].reverse().find(mark => {
      const badge = markBadge(markBounds(mark), width, height)
      return Math.hypot(position.x * width - badge.x, position.y * height - badge.y) <= Math.max(badge.radius, 12 * width / clientWidth)
    })
    if (hit) { setEditing({ id: hit.id, focus: true }); return }
    if (marks.length >= 20) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const mark = { id: crypto.randomUUID(), tool, color, points: [position] }
    gesture.current = { pointer: event.pointerId, mark }
    setPending(mark)
  }
  function move(event: PointerEvent<HTMLCanvasElement>, finish = false) {
    const drag = gesture.current
    if (!drag || drag.pointer !== event.pointerId) return
    const { mark } = drag, next = point(event)
    const last = mark.points[mark.points.length - 1]
    if (mark.tool === 'rect' || mark.tool === 'ellipse') mark.points = [mark.points[0], next]
    if (mark.tool === 'brush' && mark.points.length < 2048 && (last.x !== next.x || last.y !== next.y)) mark.points.push(next)
    if (!finish) { setPending({ ...mark }); return }
    gesture.current = null
    setPending(null)
    record([...drawing, mark])
    setDetails(current => ({ ...current, [mark.id]: {} }))
    setEditing({ id: mark.id, focus: event.pointerType !== 'touch' })
    const link = connection.current
    if (shot?.canPick && link) {
      const b = markBounds(mark)
      link.target.postMessage({ type: 'ruojing.edit.pick', id: link.id, mark: mark.id,
        x: (b.left + b.right) / 2, y: (b.top + b.bottom) / 2 }, link.origin)
    }
  }
  const prompt = shot ? annotationPrompt(note, marks, revision, shot.width, shot.height) : ''
  const excess = Array.from(prompt).length - 8000
  const instructed = !!note.trim() || marks.some(mark => mark.comment?.trim())
  const ready = decoded && marks.length > 0 && instructed && excess <= 0 && !disabled && !locked
  async function submit() {
    const link = connection.current, img = photo.current, ink = overlay.current
    if (!ready || !shot || !link || !img || !ink || sending.current) return
    sending.current = true; setBusy(true); setError('')
    try {
      const composite = document.createElement('canvas')
      composite.width = ink.width; composite.height = ink.height
      const ctx = composite.getContext('2d')!
      ctx.drawImage(img, 0, 0, ink.width, ink.height)
      ctx.drawImage(ink, 0, 0)
      const drawing = composite.toDataURL('image/png').split(',')[1]
      if (lastUpload.current?.drawing !== drawing) lastUpload.current = { drawing, id: crypto.randomUUID() }
      const png = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result).split(',')[1])
        reader.onerror = () => reject(Error('无法读取原图。'))
        reader.readAsDataURL(shot.blob)
      })
      const label = revision.slice(0, 8)
      const original = await api.uploadAsset(project.id, '试玩原图-' + label + '.png', png, link.id)
      const annotated = await api.uploadAsset(project.id, '试玩标注-' + label + '.png', drawing, lastUpload.current.id)
      const conversation = await api.conversations(project.id)
      const run = await api.createRun(project.id, {
        mode: 'expert', role: engineerFor(project.engine), conversation_id: conversation.active_id, expected_game_revision: revision,
        prompt,
        attachments: [original, annotated].map(asset => ({ kind: 'asset', ref: asset.id })),
      })
      toast('已将画面标注交给专家修改。')
      onStarted?.(run)
      close()
    } catch (failure) {
      setError(errMsg(failure))
    } finally {
      sending.current = false; setBusy(false)
    }
  }

  const compareLabel = comparing ? '显示标注' : '查看原图'
  const panelLabel = collapsed ? '展开标注列表' : '收起标注列表'
  const warning = error || (disabled ? '试玩版本或任务状态已变化，请返回试玩并重新加载。'
    : excess > 0 ? `内容过长，请将批注或整体要求再精简 ${excess} 个字。` : '')
  return <Modal fullWindow wide className={'play-annotation' + (collapsed ? ' annotation-collapsed' : '')}
    title={<><span className="annotation-brand"><PencilLine size={19} /></span>试玩标注
      {shot && <span className="annotation-status" title={`试玩版本 ${revision.slice(0, 8)} · ${shot.width} × ${shot.height}`}>
        {shot.paused ? <><Pause size={12} fill="currentColor" />游戏已暂停</> : <><Scan size={14} />画面已定格<span>，游戏可能继续运行</span></>}
      </span>}
    </>}
    onClose={() => { if (!sending.current) close() }}
    headerActions={shot && <div className="annotation-view">
      <button type="button" aria-label={compareLabel} title={compareLabel} aria-pressed={comparing} disabled={locked || !marks.length}
        onClick={() => { setEditing(null); setComparing(!comparing) }}>
        {comparing ? <EyeOff size={17} /> : <Eye size={17} />}<span>{compareLabel}</span>
      </button>
      <button type="button" aria-label={panelLabel} title={panelLabel} aria-expanded={!collapsed} disabled={locked}
        onClick={() => setCollapsed(!collapsed)}>{collapsed ? <PanelRightOpen size={18} /> : <PanelRightClose size={18} />}</button>
    </div>}
    footer={<>
      <button type="button" className="secondary" aria-label="返回试玩" title="返回试玩 (Esc)" disabled={busy} onClick={close}>
        <Play size={15} />返回<span>试玩</span>
      </button>
      <button type="button" className="primary" aria-label="提交给 AI 修改" disabled={!ready} onClick={() => void submit()}>
        {busy ? <><LoaderCircle size={16} className="spin" />提交中</> : <><Sparkles size={16} />提交给 AI<span>修改</span></>}
      </button>
    </>}>
    {shot ? <>
      <section className="annotation-workspace" aria-label="试玩画面">
        <div className="annotation-stage">
          <div className="annotation-image" data-original={comparing} style={{ '--ratio': shot.width / shot.height } as CSSProperties}>
            <img ref={photo} src={shot.url} draggable={false} alt="当前试玩画面" onLoad={event => {
              if (!overlay.current) return
              overlay.current.width = event.currentTarget.naturalWidth
              overlay.current.height = event.currentTarget.naturalHeight
              setDecoded(true)
            }} onError={() => setError('画面解码失败，请返回试玩后重新定格。')} />
            <canvas ref={overlay} tabIndex={-1} aria-label="在试玩画面上标注" onPointerDown={start} onPointerMove={event => move(event)}
              onPointerUp={event => move(event, true)} onLostPointerCapture={event => {
                if (gesture.current?.pointer === event.pointerId) { gesture.current = null; setPending(null) }
              }} />
            {selected && editing && <MarkComment key={selected.id} mark={selected} number={selectedIndex + 1} focus={editing.focus}
              busy={busy} hidden={!!pending} onChange={comment => updateDetails(selected.id, { comment })} onDone={finishComment}
              onDelete={() => {
                record(drawing.filter(mark => mark.id !== selected.id))
                setEditing(null)
                overlay.current?.focus({ preventScroll: true })
              }} />}
          </div>
        </div>
        <div className="annotation-tools" role="toolbar" aria-label="画面标注工具">
          {tools.map(({ id, label, Icon }) =>
            <button type="button" key={id} title={label} aria-label={label} aria-pressed={tool === id && !comparing} disabled={locked}
              onClick={() => { setTool(id); setEditing(null); setComparing(false) }}>
              <Icon size={18} /><span>{label}</span>
            </button>)}
          <div className="annotation-palette" role="group" aria-label="新标记颜色">
            {MARK_COLORS.map(({ name, value }) => <button type="button" key={value} title={name} aria-label={name}
              aria-pressed={color === value} disabled={locked} onClick={() => { setColor(value); setEditing(null); setComparing(false) }}>
              <span style={{ background: value }}>{color === value && <Check size={13} strokeWidth={3} />}</span>
            </button>)}
          </div>
          <button type="button" aria-label="撤销标注" title="撤销标注 (Ctrl+Z)" disabled={locked || step === 0}
            onClick={() => selectStep(step - 1)}><Undo2 size={18} /></button>
          <button type="button" aria-label="重做标注" title="重做标注 (Ctrl+Shift+Z)" disabled={locked || step === history.length - 1}
            onClick={() => selectStep(step + 1)}><Redo2 size={18} /></button>
        </div>
      </section>
      <aside className="annotation-inspector" aria-label="修改要求">
        <div className="annotation-heading"><List size={17} />标注列表<small>{marks.length} / 20</small></div>
        <div className="annotation-list" aria-label="标注列表">
          {!marks.length && <div className="annotation-empty">
            <MousePointerSquareDashed size={30} strokeWidth={1.5} />
            <strong>圈出想改的地方</strong>
            <span>点选或圈画，再写下修改要求。</span>
          </div>}
          {marks.map((mark, index) => <button type="button" key={mark.id} ref={selected === mark ? selectedChip : undefined}
            disabled={locked} aria-expanded={selected === mark} title={mark.comment?.trim() || '添加批注'}
            onClick={() => { setComparing(false); setEditing(selected === mark ? null : { id: mark.id, focus: true }) }}>
            <MarkThumbnail shot={shot} mark={mark} />
            <span className="annotation-item">
              <span className="annotation-meta"><b style={{ background: mark.color }}>{index + 1}</b>
                {mark.entity ? <span className="annotation-entities">{mark.entity.type} #{mark.entity.id}</span>
                  : <span>{tools.find(item => item.id === mark.tool)?.label}</span>}
                <PencilLine size={14} />
              </span>
              <span className="annotation-text">{mark.comment?.trim() || '添加批注'}</span>
            </span>
          </button>)}
        </div>
        {marks.length === 20 && <small role="status">每张画面最多 20 个标记。</small>}
        <label className="annotation-note">
          <span>整体要求<small>{note ? `${note.length} / 2000` : '选填'}</small></span>
          <textarea value={note} rows={3} maxLength={2000} disabled={busy} placeholder="例如：保留关卡布局"
            onChange={event => setNote(event.target.value)} />
        </label>
      </aside>
    </> : !warning && <p className="annotation-loading" role="status"><LoaderCircle size={18} className="spin" /> 正在读取试玩画面…</p>}
    {warning && <p role="alert" className="annotation-error">{warning} {!shot && error && <button type="button" className="text-button"
      onClick={() => { setError(''); setAttempt(n => n + 1) }}>重试</button>}</p>}
  </Modal>
}

function MarkThumbnail({ mark, shot }: { mark: Mark; shot: Captured }) {
  const crop = markCrop(mark, shot.width, shot.height)
  return <span className="annotation-thumbnail"><img alt="" draggable={false} src={shot.url} style={{
    width: shot.width / crop.size * 100 + '%', left: -crop.left / crop.size * 100 + '%', top: -crop.top / crop.size * 100 + '%',
  }} /></span>
}

type CommentProps = {
  mark: Mark
  number: number
  focus: boolean
  busy: boolean
  hidden: boolean
  onChange: (comment: string) => void
  onDelete: () => void
  onDone: () => void
}

function MarkComment({ mark, number, focus, busy, hidden, onChange, onDelete, onDone }: CommentProps) {
  const bounds = markBounds(mark)
  const placeLeft = bounds.left + bounds.right > 1
  const position = {
    '--anchor-x': (placeLeft ? 1 - bounds.left : bounds.right) * 100 + '%',
    '--anchor-y': (bounds.top + bounds.bottom) * 50 + '%',
    visibility: hidden ? 'hidden' : 'visible',
  } as CSSProperties
  return <div className="annotation-comment" data-side={placeLeft ? 'left' : 'right'} style={position}>
    <b style={{ background: mark.color }}>{number}</b>
    <input type="text" aria-label={`标记 ${number} 的批注`} autoFocus={focus} maxLength={300} disabled={busy}
      value={mark.comment ?? ''} placeholder="这里想怎么改？" onChange={event => onChange(event.target.value)}
      onKeyDown={event => {
        if (event.key !== 'Enter' && event.key !== 'Escape') return
        event.stopPropagation()
        if (!event.nativeEvent.isComposing) onDone()
      }} />
    <button type="button" aria-label="删除标记" title="删除标记" disabled={busy} onClick={onDelete}><Trash2 size={16} /></button>
    <button type="button" aria-label="完成批注" title="完成批注" disabled={busy} onClick={onDone}><Check size={17} /></button>
  </div>
}
