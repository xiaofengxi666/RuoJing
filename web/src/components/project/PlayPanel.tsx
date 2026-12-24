import { useEffect, useRef, useState } from 'react'
import { ChevronDown, Circle, ClipboardCheck, Code2, Columns3, ExternalLink, Gamepad2, History, LoaderCircle, Maximize2, Orbit, PanelRightOpen, RotateCw, Settings2, Square, Wrench, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { DeliveryStatus, PlaytestRegression, Project, IterationDraft, ExampleTuningPreview, GameTuning } from '../../types'
import IterationPanel from './IterationPanel'
import NativePlayPanel from './NativePlayPanel'
import PlaytestRegressionDialog from './PlaytestRegressionDialog'
import BallSpeedPanel from './BallSpeedPanel'
import GameTuningPanel from './GameTuningPanel'
import PlayAnnotation from './PlayAnnotation'
import PlayTimeMachine from './PlayTimeMachine'
import DemoLockPanel from './DemoLockPanel'
import WorldModelDialog from './WorldModelDialog'
import type { DemoLock } from '../../parallel-play'
import { editablePreview } from '../../play-annotation'
import type { Tab } from '../../ui'
import { wechatPreviewHint } from '../../toolchains'
import { fixRequest, MAX_ISSUES } from '../../preview-issues'
import { usePreviewIssues } from '../../preview-frame'
import { experimentFrame, previewCommand } from '../../preview-command'
import { regressionSummary } from '../../playtest-regression'
import { buildTextExpectation, formatRecordedEvent, MAX_TIMELINE_EVENTS, MAX_TIMELINE_MS, summarizeStateDiff, usePreviewRecorder } from '../../playtest-recorder'
import { baselineCapacity } from '../../playtest-recorder-utils'
import { metricExpectation, recordedMetrics } from '../../recording-metrics'
import { RuntimeTraceDetails, RuntimeTraceToggle, useRuntimeEntityTrace, type SourceLocation } from '../canvas/RuntimeEntityTrace'
import './play-issues.css'

export type PlayAction = 'machine' | 'regression' | 'tuning' | { lock: DemoLock }

type Props = { project: Project; initialAction?: PlayAction; active?: boolean; versionSignal?: string; onRefresh: () => void; onOpenTab: (tab: Tab) => void;
  onOpenCanvasNode: (id?: string) => void; onOpenSource: (source: SourceLocation) => void;
  onAskFix?: (text: string) => void; onIterationDraft?: (draft: IterationDraft) => void; onPrototype: (child: Project) => void }

export default function PlayPanel({ project, initialAction, active = false, versionSignal, onRefresh, onOpenTab, onOpenCanvasNode, onOpenSource, onAskFix, onIterationDraft, onPrototype }: Props) {
  const [nonce, setNonce] = useState(0)
  const frame = useRef<HTMLIFrameElement>(null)
  const [src, setSrc] = useState('')
  const [previewRevision, setPreviewRevision] = useState('')
  const [sourceRevision, setSourceRevision] = useState<string>()
  const [error, setError] = useState('')
  const [tuningOpen, setTuningOpen] = useState(initialAction === 'tuning' || typeof initialAction === 'object')
  const [pendingLock, setPendingLock] = useState(typeof initialAction === 'object' ? initialAction.lock : undefined)
  const [gameTuning, setGameTuning] = useState<GameTuning | null>(null)
  const [tuningDraft, setTuningDraft] = useState(false)
  const [tuningPreview, setTuningPreview] = useState<ExampleTuningPreview | null>(null)
  const visibleSrc = tuningPreview?.url || src
  const [issues, setIssues] = usePreviewIssues(project.id, visibleSrc, nonce, frame)
  const [showIssues, setShowIssues] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [loading, setLoading] = useState(false)
  const [latestRevision, setLatestRevision] = useState('')
  const [delivery, setDelivery] = useState<DeliveryStatus | null>(null)
  const [loadedNonce, setLoadedNonce] = useState(0)
  const [loadedFrameSrc, setLoadedFrameSrc] = useState('')
  const [recordsOpen, setRecordsOpen] = useState(true)
  const [regressionOpen, setRegressionOpen] = useState(initialAction === 'regression')
  const [regression, setRegression] = useState<PlaytestRegression | null>(null)
  const recorder = usePreviewRecorder(visibleSrc, nonce, frame)
  const [machineOpen, setMachineOpen] = useState(initialAction === 'machine')
  const [worldOpen, setWorldOpen] = useState<'world' | 'parallel' | false>(false)
  const [take, setTake] = useState({ id: 0, url: '', seed: 123 })
  const [startingTake, setStartingTake] = useState(false)
  const [recordName, setRecordName] = useState('真人录制路线')
  const [recordExpectText, setRecordExpectText] = useState('')
  const [metricPath, setMetricPath] = useState('')
  const [margin, setMargin] = useState('')
  const [recordSaving, setRecordSaving] = useState(false)
  const [recordError, setRecordError] = useState('')
  const [recordSaved, setRecordSaved] = useState('')
  const sep = visibleSrc.includes('?') ? '&' : '?'
  const supportsRegression = project.engine === 'web' || project.engine === 'dsl'
  const previewSrc = loadedNonce ? visibleSrc + sep + '_r=' + loadedNonce : visibleSrc
  const recordingSeed = take.id && take.url === previewSrc && !tuningPreview ? take.seed : undefined
  const editable = supportsRegression && !tuningPreview ? editablePreview(previewSrc) : previewSrc
  const frameSrc = recordingSeed === undefined ? editable
    : editable + '&__ruojing_timeline=record&__ruojing_coplay=' + recordingSeed + '&__ruojing_take=' + take.id
  const trace = useRuntimeEntityTrace({ pid: project.id, frame, src: project.engine === 'dsl' ? frameSrc : '',
    sourceRevision, sourceSignal: latestRevision })
  const regressionLabel = regressionSummary(regression, latestRevision)
  const tuningOrigin = src ? new URL(src, window.location.href).origin : ''
  const capacity = baselineCapacity(recorder.events)
  const baselineIncomplete = recorder.clipped || recorder.precise.length > capacity
  const lastInput = recorder.precise.at(-1)
  const autoStateDiff = summarizeStateDiff(recorder.initialState, recorder.finalState)
  const metrics = recorder.recording ? [] : recordedMetrics(recorder.finalState)
  const metric = metrics.find(item => item.path === metricPath)
  const metricCheck = metricExpectation(metric, margin)
  const hasExpectation = metricPath ? !!metricCheck : !!(autoStateDiff || recordExpectText.trim())
  const canRecordBaseline = supportsRegression && !!src && loadedFrameSrc === frameSrc && !tuningPreview && !tuningDraft && !active && !loading && !!previewRevision && (!latestRevision || previewRevision === latestRevision)

  // load can fire before the game has finished fetching its levels or tuning.
  // Don't advance the recording clock until the same readiness check as replay passes.
  useEffect(() => {
    if (!startingTake) return
    const stop = (message: string) => {
      setStartingTake(false); setMachineOpen(false); setRecordError(message)
      setTake({ id: 0, url: '', seed: 123 })
    }
    if (recordingSeed === undefined || active || loading || tuningDraft || !previewRevision ||
      latestRevision && previewRevision !== latestRevision) {
      stop('试玩版本已变化，未开始录制。')
      return
    }
    const controller = new AbortController()
    const timeout = window.setTimeout(() => {
      controller.abort()
      stop('载入录制副本超时，请检查游戏资源后重试。')
    }, 15000)
    if (frame.current && loadedFrameSrc === frameSrc) {
      void previewCommand(frame.current, { action: 'ready' }, controller.signal).then(() => {
        if (controller.signal.aborted) return
        window.clearTimeout(timeout)
        setStartingTake(false)
        setMetricPath('')
        recorder.start()
      }).catch(reason => {
        if (!controller.signal.aborted) stop('未开始录制。' + errMsg(reason))
      })
    }
    return () => { window.clearTimeout(timeout); controller.abort() }
  }, [startingTake, recordingSeed, active, loading, tuningDraft, previewRevision, latestRevision, loadedFrameSrc, frameSrc, recorder.start])

  const baselineSaved = (message: string) => {
    setRecordSaved(message)
    void api.playtestRegression(project.id).then(setRegression).catch(() => {})
  }

  const tuningSaved = (result: GameTuning, lock?: DemoLock) => {
    setPendingLock(lock)
    setGameTuning(result)
    setAccepted(false)
    setLatestRevision(result.current_revision)
    setNonce(value => value + 1)
  }

  const saveRecordedBaseline = async () => {
    if (!previewRevision || !recorder.events.length || recordSaving || baselineIncomplete || !hasExpectation) return
    setRecordSaving(true)
    setRecordError('')
    setRecordSaved('')
    try {
      const response = await api.recordBaseline(project.id, {
        name: recordName.trim() || '真人录制路线',
        expected_revision: previewRevision,
        device: 'desktop',
        width: recorder.viewport.width,
        height: recorder.viewport.height,
        events: recorder.events,
        initial_state: recorder.initialState,
        final_state: recorder.finalState,
        expect: metricCheck ?? buildTextExpectation(recordExpectText) ?? null,
      })
      baselineSaved(`已通过浏览器重放验证并冻结为回归基线：${response.item.scenario.name}（${response.verification.detail}）`)
      recorder.clear()
      setRecordExpectText('')
    } catch (failure) {
      setRecordError(errMsg(failure))
    } finally {
      setRecordSaving(false)
    }
  }

  useEffect(() => {
    let current = true
    if (project.engine === 'web' && project.preview_url && !active) {
      void api.gameTuning(project.id).then(result => {
        if (current) setGameTuning(known => known?.current_revision === result?.current_revision ? known : result)
      }).catch(() => { if (current) setGameTuning(null) })
    }
    return () => { current = false }
  }, [project.id, project.engine, project.preview_url, latestRevision, active])

  useEffect(() => {
    let current = true
    setError('')
    if (active) setLoading(false)
    if (project.preview_url && !active && (!src || nonce !== loadedNonce)) {
      setLoading(true)
      void api.preview(project.id, true).then(result => {
        if (current) {
          setSrc(result.url); setPreviewRevision(result.revision ?? ''); setSourceRevision(result.source_revision)
          setLatestRevision(result.revision ?? ''); setAccepted(!!result.accepted); setLoadedNonce(nonce)
        }
      }).catch(e => { if (current) setError(errMsg(e)) }).finally(() => { if (current) setLoading(false) })
    }
    return () => { current = false }
    // A run changing the source does not replace an already loaded build.
  }, [project.id, project.preview_url, nonce, active])

  useEffect(() => {
    let current = true
    if (!active && project.preview_url) void api.delivery(project.id).then(result => {
      if (current) {
        setDelivery(result)
        setLatestRevision(result.current_revision)
        setAccepted(result.accepted && result.current_revision === previewRevision)
      }
    }).catch(() => {})
    return () => { current = false }
  }, [project.id, project.updated_at, versionSignal, active, previewRevision])

  useEffect(() => {
    let current = true
    if (supportsRegression && project.preview_url && !active) {
      void api.playtestRegression(project.id).then(result => { if (current) setRegression(result) }).catch(() => {})
    }
    return () => { current = false }
  }, [project.id, project.preview_url, supportsRegression, latestRevision, versionSignal, active])

  // 每次重新加载都从干净的错误列表开始。
  useEffect(() => { setShowIssues(false) }, [visibleSrc, nonce])

  useEffect(() => {
    if (tuningPreview && (active || latestRevision && tuningPreview.base_revision !== latestRevision)) setTuningPreview(null)
  }, [active, latestRevision, tuningPreview])

  // Pick up a preview_url that may have appeared since the project was loaded.
  useEffect(() => {
    onRefresh()
  }, [onRefresh])

  if (!project.preview_url) {
    if (project.engine === 'unreal') return (
      <NativePlayPanel key={project.id} project={project} active={active} onRefresh={onRefresh} onOpenWorkspace={() => onOpenTab('workspace')} />
    )
    return (
      <div className="viewport">
        <div className="empty-viewport">
          <div className="orbital">
            <Gamepad2 size={34} strokeWidth={1.6} />
            <span />
            <span />
          </div>
          <h2>{project.engine === 'wechat' ? '微信扫码预览' : '做好之后，就在这里试玩。'}</h2>
          <p>
            {project.engine === 'web'
              ? '网页小游戏会在网页工程师完成后自动生成预览。'
              : project.engine === 'wechat' ? wechatPreviewHint
              : project.engine === 'dsl' ? '这个 DSL 项目还没有可试玩的网页版本。'
              : '请在工程页运行或导出 Web 版本，导出后即可在这里试玩。'}
          </p>
          <div className="empty-actions">
            <button className="secondary" onClick={onRefresh}>
              <RotateCw size={14} /> 重新检查
            </button>
            {project.engine !== 'web' && project.engine !== 'dsl' && (
              <button className="primary" onClick={() => onOpenTab('workspace')}>
                <Code2 size={14} /> 去工程页导出
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="play-panel">
      <div className={'play-layout' + (recordsOpen ? '' : ' records-collapsed')}>
        <section className="play-preview-column" aria-label="游戏试玩">
          <div className="panel-toolbar">
            <span className={'status-chip ' + (accepted && !tuningPreview && !tuningDraft ? 'good' : 'warn')}>
              <i />
              {tuningPreview || tuningDraft ? '未保存的调参预览' : accepted ? '所选范围验证通过' : delivery?.state === 'stale' ? '验证已失效' : '尚未验证通过'}
            </span>
            <span className="toolbar-hint ellipsis">{previewRevision ? `版本 ${previewRevision.slice(0, 8)}` : '准备预览'}</span>
            <span className="grow" />
            <PlayAnnotation key={frameSrc} project={project} frame={frame} src={frameSrc} revision={previewRevision}
              disabled={active || loading || !!tuningPreview || tuningDraft || recorder.recording || previewRevision !== latestRevision}
              onStarted={onRefresh} />
            {(gameTuning || project.example_id === 'neon-breakout') && <button type="button" className="text-button" aria-expanded={tuningOpen}
              onClick={() => { setTuningOpen(value => !value); setTuningPreview(null) }}>
              <Settings2 size={13} /> 调参数
            </button>}
            {supportsRegression && !recorder.recording && <button type="button" className="text-button" disabled={!canRecordBaseline || recordSaving || startingTake}
              onClick={() => setMachineOpen(true)}><History size={13}/> 时光机</button>}
            {supportsRegression && !recorder.recording && <button type="button" className="text-button" disabled={!canRecordBaseline || recordSaving || startingTake}
              onClick={() => setWorldOpen('world')}><Orbit size={14}/> 世界模型</button>}
            {gameTuning && !recorder.recording && <button type="button" className="text-button play-parallel-open"
              disabled={!canRecordBaseline || recordSaving || startingTake || previewRevision !== gameTuning.current_revision}
              onClick={() => setWorldOpen('parallel')}><Columns3 size={14}/> 平行宇宙</button>}
            {supportsRegression && <button type="button" className="text-button" disabled={recordSaving || startingTake || recorder.finishing || (!canRecordBaseline && !recorder.recording)}
              onClick={() => {
                setRecordError(''); setRecordSaved('')
                if (recorder.recording) recorder.stop()
                else { setMetricPath(''); recorder.start() }
              }}>
              {recorder.recording ? <Square size={13} /> : <Circle size={13} />}
              {recorder.recording ? `停止录制（${recorder.precise.length}）` : '录制基线'}
            </button>}
            {supportsRegression && <button type="button" className="text-button" disabled={!!tuningPreview} onClick={() => setRegressionOpen(true)}>
              <ClipboardCheck size={13} /> 运行回归
            </button>}
            {project.engine === 'dsl' && <RuntimeTraceToggle trace={trace} className="text-button">检视实体</RuntimeTraceToggle>}
            <button className="text-button" disabled={active || loading} onClick={() => { setTuningPreview(null); setNonce((n) => n + 1) }}>
              <RotateCw size={13} /> {loading ? '加载中…' : '重新加载'}
            </button>
            <button className="text-button" onClick={() => frame.current?.requestFullscreen?.()}>
              <Maximize2 size={13} /> 全屏
            </button>
            {visibleSrc && <a className="secondary small" href={visibleSrc} target="_blank" rel="noreferrer">
              <ExternalLink size={13} /> 新窗口打开
            </a>}
          </div>
          {regressionLabel && !tuningPreview && <p className="preview-build-note" role="status">{regressionLabel}{previewRevision !== latestRevision && ' · 对应当前工程版本'}</p>}
          {gameTuning && <div hidden={!tuningOpen}>
            <GameTuningPanel key={project.id + gameTuning.current_revision + loadedNonce} pid={project.id}
              frame={frame} tuning={gameTuning} origin={tuningOrigin} onDraft={setTuningDraft}
              disabled={active || loading || recordSaving || !src || previewRevision !== gameTuning.current_revision || latestRevision !== previewRevision}
              onSaved={tuningSaved} />
          </div>}
          {pendingLock && pendingLock.revision === previewRevision && previewRevision === latestRevision &&
            <DemoLockPanel pid={project.id} lock={pendingLock} disabled={!canRecordBaseline || recorder.recording || startingTake}
              onBusy={setRecordSaving} onDismiss={() => setPendingLock(undefined)}
              onSaved={name => { setPendingLock(undefined); baselineSaved('平行试玩已独立复验并锁定：' + name) }}/>}
          {tuningOpen && !gameTuning && project.example_id === 'neon-breakout' && <BallSpeedPanel key={project.id} pid={project.id} active={active} revision={latestRevision}
            preview={tuningPreview} onPreview={setTuningPreview} onSaved={result => {
              setAccepted(false)
              setLatestRevision(result.current_revision)
              setTuningPreview(null)
              setNonce(value => value + 1)
            }} />}
          {active && <p className="preview-build-note">正在制作新版本。{src ? '这里保留已加载的游戏，完成后可切换。' : '首个稳定版本准备好后即可试玩。'}</p>}
          {!active && src && !tuningPreview && latestRevision && previewRevision !== latestRevision && <div className="preview-build-note" role="status">已有新版本，当前试玩进度保持不变。<button type="button" className="primary small" disabled={loading} onClick={() => setNonce(value => value + 1)}>试玩新版本</button></div>}
          {error && src && <p role="alert" className="preview-error">{error}</p>}
          {recordSaved && <p className="preview-build-note play-recorder-msg" role="status">{recordSaved}</p>}
          {startingTake && <p className="preview-build-note" role="status">正在等待游戏准备就绪，录制尚未开始…</p>}
          {recordError && !recorder.events.length && <p role="alert" className="play-recorder-err">{recordError}</p>}
          {(recorder.recording || recorder.events.length > 0) && !tuningPreview && (
            <div className={'play-recorder' + (recorder.recording ? ' active' : '')} role="region" aria-label="试玩录制">
              {recorder.recording ? (
                <div className="play-recorder-bar">
                  <span className="play-recorder-dot" aria-hidden="true" />
                  <strong>正在录制操作（{recorder.precise.length} 步）{recorder.fromStart && ' · ' + Math.floor(recorder.elapsed / 1000) + ' 秒'}</strong>
                  <span className="play-recorder-meta">
                    {recorder.clipped || recorder.fromStart && (recorder.elapsed >= MAX_TIMELINE_MS || recorder.precise.length === MAX_TIMELINE_EVENTS)
                      ? '已达可恢复上限，请停止录制。'
                      : baselineIncomplete ? '含等待已超出回归上限，仍可按毫秒恢复和推演。'
                      : lastInput ? '最近操作 · ' + formatRecordedEvent(lastInput) : '在下方游戏画面操作键鼠，完成后点「停止录制」'}
                  </span>
                  <span className="grow" />
                  <button type="button" className="primary small" disabled={recorder.finishing} onClick={recorder.stop}><Square size={12} /> {recorder.finishing ? '正在核对录制…' : '停止录制'}</button>
                  <button type="button" className="text-button" onClick={() => { setMachineOpen(false); recorder.clear() }}>取消</button>
                </div>
              ) : (
                <>
                  <div className="play-recorder-bar">
                    <strong>已录制 {recorder.precise.length} 步操作</strong>
                    <span className="play-recorder-meta">
                      {recorder.clipped ? '录制不完整，无法直接冻结为回归基线。'
                        : baselineIncomplete ? '含等待超出 40 步或 60 秒。可在「对比路线」选取前 ' + capacity + ' 次输入以内的片段。'
                        : metric ? `复测末步 · ${metric.path} = ${metric.value} ± ${metricCheck?.tolerance ?? '待填写'}`
                        : autoStateDiff ? '自动识别状态变化 · ' + autoStateDiff : '未检测到只读状态变化，请填写预期页面文本作为断言'}
                    </span>
                    <span className="grow" />
                    <button type="button" className="secondary small" disabled={recordSaving || !canRecordBaseline} onClick={() => setMachineOpen(true)}><History size={13}/> 对比路线</button>
                    <button type="button" className="text-button" disabled={recordSaving} onClick={() => { recorder.clear(); setRecordError('') }}>放弃</button>
                  </div>
                  {!baselineIncomplete && <div className="play-recorder-form">
                    <input value={recordName} onChange={e => setRecordName(e.target.value)} placeholder="回归基线名称" maxLength={120} aria-label="回归基线名称" disabled={recordSaving} />
                    {metrics.length > 0 && <select aria-label="复测指标" value={metricPath} disabled={recordSaving} onChange={event => {
                      const next = metrics.find(item => item.path === event.target.value)
                      setMetricPath(next?.path ?? '')
                      setMargin(next?.suggested ? String(next.suggested) : '')
                    }}>
                      <option value="">自动识别或页面文本</option>
                      {metrics.map(item => <option key={item.path} value={item.path}>{item.kind} · {item.path} = {item.value}</option>)}
                    </select>}
                    {metric ? <label>绝对容差 ± <input type="number" step="any" min="0" required value={margin}
                      disabled={recordSaving} aria-invalid={!metricCheck} aria-label="绝对容差"
                      onChange={event => setMargin(event.target.value)} /></label>
                    : <input value={recordExpectText} onChange={e => setRecordExpectText(e.target.value)}
                      placeholder={autoStateDiff ? '可选：覆盖为预期页面文本' : '必填：预期页面包含文本（如 得分/通关）'}
                      maxLength={120} aria-label="预期页面文本" disabled={recordSaving} />}
                    <button type="button" className="primary small" disabled={recordSaving || !canRecordBaseline || !hasExpectation}
                      onClick={() => void saveRecordedBaseline()}>
                      {recordSaving ? <LoaderCircle size={13} className="spin" /> : <ClipboardCheck size={13} />}
                      {recordSaving ? '浏览器验证中…' : '验证并冻结为回归基线'}
                    </button>
                    {metric && <small className="play-recorder-meta play-metric-note">
                      {metricCheck ? '默认建议为录制末值绝对值的 5%，可按游戏中该字段的单位调整。' : '请填写大于 0 的有限数值。'}
                      仅检查回放末步的数值，手感和节奏仍需真人试玩确认。
                    </small>}
                  </div>}
                  {recordError && <p role="alert" className="play-recorder-err">{recordError}</p>}
                </>
              )}
            </div>
          )}
          {issues.length > 0 && (
            <div className="play-issues" role="alert">
              <div className="play-issues-bar">
                <span className="play-issues-count">{issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : issues.length} 个运行错误</span>
                <span className="play-issues-first ellipsis">{issues[0].message}</span>
                <button type="button" className="text-button" aria-expanded={showIssues} onClick={() => setShowIssues((v) => !v)}>
                  详情<ChevronDown size={13} className={showIssues ? 'flip' : ''} />
                </button>
                {onAskFix && !tuningPreview && <button type="button" className="primary small" onClick={() => onAskFix(fixRequest(issues))}>
                  <Wrench size={13} />让专家修复
                </button>}
                <button type="button" className="icon-button" aria-label="清除错误" onClick={() => setIssues([])}><X size={14} /></button>
              </div>
              {showIssues && <ol className="play-issues-list">
                {issues.map((issue) => (
                  <li key={`${issue.message}|${issue.source}|${issue.line}`}>
                    <code>{issue.message}</code>
                    {issue.source && <small>{issue.source}{issue.line ? `:${issue.line}` : ''}{issue.count > 1 ? ` · ${issue.count} 次` : ''}</small>}
                  </li>
                ))}
              </ol>}
            </div>
          )}
          <RuntimeTraceDetails trace={trace} onLocateNode={onOpenCanvasNode} onOpenSource={onOpenSource} />
          <div className="play-stage">
            {visibleSrc ? <iframe
              ref={frame}
              {...(recordingSeed === undefined ? { referrerPolicy: 'no-referrer' as const } : experimentFrame)}
              key={tuningPreview?.url || `${loadedNonce}:${take.id}`}
              className="play-frame"
              src={frameSrc}
              inert={startingTake}
              onLoad={() => {
                setLoadedFrameSrc(frameSrc)
                trace.onLoad()
              }}
              title="试玩"
              sandbox="allow-scripts allow-same-origin allow-pointer-lock"
              allow="autoplay; fullscreen; gamepad; cross-origin-isolated"
              allowFullScreen
            /> : <p role="status">{error || (active ? '制作完成后加载稳定版本…' : '正在准备试玩…')}</p>}
          </div>
          {onAskFix && <div className="preview-actions" aria-label="继续修改游戏">
            <button type="button" className="secondary small" onClick={() => onAskFix('请降低当前游戏的难度，保留已有玩法和画面风格。')}>降低难度</button>
            <button type="button" className="secondary small" onClick={() => onAskFix('请改善手机触屏操作，保留当前游戏规则和桌面操作。')}>优化触屏</button>
            <button type="button" className="secondary small" onClick={() => onOpenTab('team')}>继续提修改意见</button>
          </div>}
        </section>
        <aside className={'playtest-sidebar' + (recordsOpen ? '' : ' collapsed')} aria-label="真人试玩记录">
          {recordsOpen
            ? <IterationPanel key={project.id} project={project} revision={tuningPreview || tuningDraft ? '' : previewRevision} onDraft={onIterationDraft} initiallyOpen onCollapse={() => setRecordsOpen(false)} />
            : <button type="button" className="playtest-expand icon-button" title="展开试玩记录" aria-label="展开真人试玩记录" onClick={() => setRecordsOpen(true)}><PanelRightOpen size={17}/></button>}
        </aside>
      </div>
      {supportsRegression && machineOpen && previewRevision && loadedFrameSrc === frameSrc && !startingTake && !recorder.recording && <PlayTimeMachine
        key={`${project.id}:${previewRevision}:${recorder.events.length}`} pid={project.id} revision={previewRevision}
        events={recorder.events} precise={recorder.precise} clipped={recorder.clipped} marks={recorder.clock} recordingSeed={recorder.fromStart ? recordingSeed : undefined} sampleId={recorder.sampleId} elapsed={recorder.elapsed} viewport={recorder.viewport} disabled={!canRecordBaseline} onClose={() => setMachineOpen(false)}
        tuning={project.engine === 'web' ? gameTuning : null}
        onAdopted={(result, lock) => {
          setMachineOpen(false); recorder.clear(); setRecordSaved(''); setTuningOpen(true); tuningSaved(result, lock)
        }}
        onRecord={seed => {
          setRecordError(''); setRecordSaved(''); recorder.clear()
          setStartingTake(true); setTake(value => ({ id: value.id + 1, url: previewSrc, seed }))
        }}
        onSaved={name => baselineSaved(`时光机已复验并锁定：${name}`)} onAskFix={onAskFix}
        onRegression={() => { setMachineOpen(false); setRegressionOpen(true) }} />}
      {supportsRegression && worldOpen && <WorldModelDialog key={project.id} pid={project.id} revision={previewRevision} initialTool={worldOpen}
        onIterationDraft={onIterationDraft}
        disabled={!canRecordBaseline} onClose={() => setWorldOpen(false)} onAskFix={onAskFix} onCanvas={onOpenCanvasNode}
        onOpenSource={project.engine === 'web' || project.engine === 'dsl' ? onOpenSource : undefined}
        tuning={project.engine === 'web' ? gameTuning : null} allowTuning={project.engine === 'web'} onPrototype={onPrototype}
        onAdopted={(result, lock) => { setWorldOpen(false); setTuningOpen(true); tuningSaved(result, lock) }}
        onSaved={name => baselineSaved(`已独立复验并锁定：${name}`)}
        onRecord={() => { setWorldOpen(false); setMachineOpen(true) }}
        onRegression={() => { setWorldOpen(false); setRegressionOpen(true) }} />}
      {supportsRegression && regressionOpen && <PlaytestRegressionDialog key={project.id} pid={project.id} active={active}
        versionSignal={versionSignal} onClose={() => setRegressionOpen(false)} onHistory={() => onOpenTab('history')}
        onRecord={canRecordBaseline && !recordSaving && !startingTake && !recorder.recording
          ? () => { setRegressionOpen(false); setMachineOpen(true) } : undefined}
        onReport={setRegression} onAskFix={onAskFix} onOpenSource={onOpenSource}/>}
    </div>
  )
}
