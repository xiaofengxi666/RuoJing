import { useEffect, useRef, useState } from 'react'
import type { CoPlayVariants, RecordedPlayEvent } from '../../types'
import { actionSelector, demoTiming, nextInput, readSample, slots, stageSize, type LiveTrace, type Reading, type StageReplay } from '../../parallel-play'
import { pickedPoint, type PickedPoint, type TargetInfo } from '../../parallel-inspection'
import { previewCommand } from '../../preview-command'
import { errMsg } from '../../api'

type Control = { label: string; selector: string }
type Reply = TargetInfo & { state?: unknown; text?: string; controls?: Control[]; selector?: string; paused?: boolean; canPause?: boolean; available?: boolean }
type Command = { action: 'ready' | 'pause' | 'resume' } | { action: 'step' | 'check'; input: RecordedPlayEvent }
  | { action: 'locate' | 'pick'; x: number; y: number }
type Input = Partial<RecordedPlayEvent> & { kind: 'key' | 'click' }
type Lane = LiveTrace & { controls: Control[]; canPause: boolean }

function observe(data: Reply, previous?: Lane, input?: RecordedPlayEvent): Lane {
  const controls = Array.isArray(data.controls) ? data.controls.slice(0, 8)
    .filter(item => typeof item?.label === 'string' && typeof item.selector === 'string' && actionSelector.test(item.selector))
    .map(item => ({ label: item.label.slice(0, 24), selector: item.selector })) : []
  return { controls, canPause: data.canPause === true,
    events: previous && input ? [...previous.events, input] : [],
    samples: [...(previous?.samples ?? []), readSample(data)] }
}

export function useParallelPlay(build: CoPlayVariants, replay: StageReplay) {
  const frames = useRef<HTMLIFrameElement[]>([])
  const ready = useRef(new Map<number, Lane>())
  const session = useRef(new AbortController())
  const running = useRef(false)
  const [lanes, setLanes] = useState<Lane[]>([])
  const [independent, setIndependent] = useState(replay.routes.length > 1)
  const [snapshot, setSnapshot] = useState<Reading[]>()
  const [point, setPoint] = useState<PickedPoint>()
  const paused = !!snapshot
  const [pending, setPending] = useState('正在加载各个版本…')
  const [error, setError] = useState('')
  const [cursor, setCursor] = useState(replay.cursor)
  const [active, setActive] = useState(replay.active)
  const [candidate, setCandidate] = useState(replay.candidate)
  const [note, setNote] = useState('')

  useEffect(() => {
    if (session.current.signal.aborted) session.current = new AbortController()
    const controller = session.current
    const timer = window.setTimeout(() => {
      if (ready.current.size < build.versions.length) fail(Error('版本加载超时。'))
    }, 18000)
    return () => { clearTimeout(timer); controller.abort() }
  }, [build])

  function fail(reason: unknown) {
    if (session.current.signal.aborted) return
    session.current.abort()
    setError(errMsg(reason) + ' 为避免把未同步的操作算入对照，请重新开始。')
    setPending('')
  }

  async function send(index: number, payload: Command) {
    try { return await previewCommand<Reply>(frames.current[index], payload, session.current.signal) }
    catch (reason) { throw Error(slots[index] + ' 版 · ' + errMsg(reason)) }
  }

  async function setPaused(current: Lane[], pause: boolean) {
    const results = await Promise.all(current.map((_, i) => send(i, { action: pause ? 'pause' : 'resume' })))
    if (results.some(data => data.paused !== pause)) throw Error('部分版本无法一起暂停或继续。')
    setPoint(undefined)
    setSnapshot(pause ? results.map(readSample) : undefined)
  }

  async function advance(current: Lane[], events: (RecordedPlayEvent | undefined)[], replayIndex?: number) {
    // A branch may have reached a different screen. Avoid sending a partial click
    // to the other pages, and keep the last complete measurements available.
    if (events.some(event => event?.kind === 'click')) {
      const missing = await Promise.all(events.map(async (input, index) =>
        input?.kind === 'click' && (await send(index, { action: 'check', input })).available !== true ? slots[index] : null))
      if (missing.some(Boolean)) {
        const prefix = replayIndex === undefined ? '' : `回放停在第 ${replayIndex + 1} 步之前。`
        const hint = independent ? '请换一个操作。' : '可切到「分开试玩」继续。'
        setNote(`${prefix}${missing.filter(Boolean).join('、')} 版没有可用的点击目标，本步未发送。${hint}`)
        return null
      }
    }
    return Promise.all(current.map(async (lane, index) => {
      const input = events[index]
      return input ? observe(await send(index, { action: 'step', input }), lane, input) : lane
    }))
  }

  async function loaded(index: number) {
    if (ready.current.has(index)) return fail(Error(slots[index] + ' 版页面已重新加载。'))
    try {
      const data = await send(index, { action: 'ready' })
      ready.current.set(index, observe(data))
      if (ready.current.size !== build.versions.length) return
      let current = build.versions.map((_, i) => ready.current.get(i)!)
      const length = Math.max(...replay.routes.map(route => route.length))
      for (let i = 0; i < length; i++) {
        setPending(`正在回放第 ${i + 1} / ${length} 步…`)
        const next = await advance(current, current.map((_, slot) => replay.routes[independent ? slot : 0][i]), i)
        if (!next) { setCursor(null); break }
        current = next
      }
      if (replay.paused) await setPaused(current, true)
      if (!session.current.signal.aborted) { setLanes(current); setPending('') }
    } catch (reason) { fail(reason) }
  }

  const busy = !!pending || !!error || !lanes.length
  const stopped = busy || paused || cursor !== null
  const action = async (input: Input, index = active) => {
    if (stopped || running.current) return
    const events = lanes[index].events
    if (events.length >= 40 || demoTiming([...events, nextInput(events, input)]).ms > 60000) {
      setNote('已到达 40 步或 60 秒操作上限。可以回放到较早一步，或重新开始。')
      return
    }
    running.current = true
    setPending('正在试玩…'); setNote('')
    try {
      if (input.kind === 'click' && input.selector === undefined) {
        const result = await send(index, { action: 'locate', x: input.x!, y: input.y! })
        input.selector = result.selector && actionSelector.test(result.selector) ? result.selector : ''
      }
      const next = await advance(lanes, lanes.map((lane, slot) => independent && slot !== index
        ? undefined : nextInput(lane.events, input)))
      if (next && !session.current.signal.aborted) {
        setActive(index)
        if (index > 0) setCandidate(index)
        setLanes(next)
      }
    } catch (reason) { fail(reason) }
    finally { running.current = false; setPending('') }
  }

  async function togglePause() {
    if (busy || running.current) return
    running.current = true
    setPending(paused ? '继续试玩…' : '正在暂停…')
    try {
      await setPaused(lanes, !paused)
    } catch (reason) { fail(reason) }
    finally { running.current = false; setPending('') }
  }

  async function pick(lane: number, x: number, y: number) {
    if (!paused || busy || running.current || cursor !== null) return
    running.current = true
    setPending('正在读取暂停位置…'); setNote('')
    try {
      const hit = await send(lane, { action: 'pick', x: x / stageSize.width, y: y / stageSize.height })
      if (!session.current.signal.aborted) setPoint(pickedPoint(lane, x, y, hit))
    } catch (reason) {
      if (!session.current.signal.aborted) {
        setPoint(pickedPoint(lane, x, y, {}))
        setNote(errMsg(reason) + ' 已保留坐标。')
      }
    } finally { running.current = false; setPending('') }
  }

  return { frames, loaded, lanes, busy, stopped, error, pending, note, action, togglePause, paused, snapshot, pick, point,
    cursor, setCursor, independent, setIndependent, active, setActive, candidate, setCandidate }
}
