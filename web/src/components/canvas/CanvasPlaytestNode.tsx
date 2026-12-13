import { useEffect, useState } from 'react'
import { Check, ClipboardCheck, LoaderCircle, RotateCw, Smartphone, Monitor, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import Modal from '../shared/Modal'
import { useEvents, type Subscribe } from '../../events'
import type { CanvasNode, CanvasPlaytestInput, CanvasPlaytestState } from '../../types'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { regressionIsStale } from '../../playtest-regression'
import { useMediaNode } from './useCanvasMedia'

const statusLabels = { passed: '通过', failed: '失败', unverified: '未完成' }
const deviceLabel = (device: string) => device === 'mobile' ? '手机' : '桌面'

export default function CanvasPlaytestNode({ node, game, subscribe, versionSignal, active, close, onExperience }: {
  node: Extract<CanvasNode, { type: 'playtest' }>
  game?: CanvasNode
  subscribe: Subscribe
  versionSignal: string
  active: boolean
  close: () => void
  onExperience: () => void
}) {
  const media = useMediaNode(node.id)
  const pid = media?.pid
  const [state, setState] = useState<CanvasPlaytestState | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<CanvasPlaytestInput['action'] | ''>('')
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const flush = media?.flush

  useEvents(subscribe, event => {
    if (event.type === 'project.baselines' || event.type === 'project.updated') setRefresh(count => count + 1)
  })

  useEffect(() => {
    if (!pid || !flush || busy) return
    let live = true
    setLoading(true)
    setLoadError('')
    void (async () => {
      try {
        await flush()
        const value = await api.canvasPlaytest(pid, node.id)
        if (live) setState(value)
      } catch (failure) {
        if (live) setLoadError(errMsg(failure))
      } finally {
        if (live) setLoading(false)
      }
    })()
    return () => { live = false }
  }, [pid, node.id, versionSignal, refresh, busy, flush])

  const run = async (action: CanvasPlaytestInput['action']) => {
    if (!media || !game || !state || loading || busy || active) return
    setBusy(action); setError('')
    try {
      const saved = await media.flush()
      if (!saved.revision) throw Error('请先保存画布。')
      const next = await api.runCanvasPlaytest(media.pid, node.id, {
        expected_revision: saved.revision, game_revision: state.current_revision, action,
      })
      setState(next)
    } catch (failure) { setError(errMsg(failure)) }
    finally { setBusy('') }
  }

  const selected = node.data.baseline_id
  const items = selected ? state?.items.filter(item => item.id === selected) ?? [] : state?.items ?? []
  const report = state?.report
  const reportStale = !!report && (report.game_node_id !== game?.id || report.baseline_id !== selected
    || regressionIsStale({ current_revision: state.current_revision, items, report }))
  const ruleReport = state?.rules_report
  const rulesStale = !!ruleReport && (ruleReport.revision !== state.current_revision || ruleReport.game_node_id !== game?.id)
  const blocked = !!busy || loading || !!loadError || active || !game

  return <Modal title={node.name} wide onClose={close} footer={<>
    <button type="button" className="btn" disabled={loading || !!busy} onClick={() => setRefresh(n => n + 1)}>刷新状态</button>
    {state?.experience_supported && <button type="button" className="btn" onClick={onExperience}>体验曲线</button>}
    <button type="button" className="btn primary" onClick={close}>关闭</button>
  </>}>
  <div className="cv-playtest" aria-busy={!!busy || active}>
    {game && <p className="cv-playtest-game">验收对象 · {game.name}</p>}
    {!game && <p className="cv-generation-error" role="alert">请从游戏节点拖出验收连线连接到此节点。</p>}
    {active && <p className="cv-hint" role="status">游戏制作进行中，完成后可以运行验收。</p>}
    {loading && <p className="cv-hint" role="status">正在读取场景与当前游戏版本…</p>}
    {error && <p className="cv-generation-error" role="alert">{error}</p>}
    {loadError && <p className="cv-generation-error" role="alert">{loadError}</p>}
    {state && <>
      <p className="cv-playtest-revision">当前游戏版本 <code>{state.current_revision.slice(0, 12)}</code></p>
      {state.items.length > 0 && <label className="cv-generation-reference"><span>试玩场景</span>
        <select aria-label="试玩场景" value={selected ?? ''} disabled={!!busy}
          onChange={event => media?.set(node.id, { baseline_id: event.target.value || null }, 'baseline_id')}>
          <option value="">全部项目场景 · {state.items.length}</option>
          {state.items.map(item => <option key={item.id} value={item.id}>{item.scenario.name} · {deviceLabel(item.scenario.device)}</option>)}
        </select>
      </label>}
      {!state.items.length && state.replay_supported && <p className="cv-hint">尚无试玩场景。请从版本历史中保留已通过的桌面和手机试玩记录。</p>}
      {state.replay_supported && <button className="btn primary cv-playtest-run" disabled={blocked || !items.length}
        onClick={() => void run('replay')}>
        {busy === 'replay' ? <LoaderCircle size={14} className="spin" /> : <ClipboardCheck size={14} />}
        {busy === 'replay' ? '正在重放…' : selected ? '运行所选场景' :
          items.some(item => item.scenario.device === 'desktop') && items.some(item => item.scenario.device === 'mobile')
            ? '运行桌面与手机场景' : `运行项目场景 · ${items.length}`}
      </button>}
      {!state.replay_supported && <p className="cv-hint">网页回放支持 Web 游戏与已导出 Web 版的 DSL 工程。</p>}
      {state.rules_supported && <button className="btn cv-playtest-secondary" disabled={blocked}
        onClick={() => void run('rules')}>
        {busy === 'rules' ? <LoaderCircle size={13} className="spin" /> : <RotateCw size={13} />}
        {busy === 'rules' ? '正在回放规则…' : '回放规则路线'}
      </button>}
      {report && <section className="cv-playtest-report" aria-label="最近一次试玩结果">
        <h4>{reportStale ? '历史试玩报告 · 请重新验收' : '最近一次试玩结果'}</h4>
        <small>测试版本 {report.revision.slice(0, 12)}</small>
        {report.results.map(result => {
          const evidence = result.evidence
          const failed = evidence?.checks.find(check => !check.passed)
          const shot = evidence?.screenshots.find(frame => failed && frame.step_index === failed.step)
            ?? evidence?.screenshots.at(-1)
          return <details key={result.baseline_id} open={result.status !== 'passed'}>
            <summary>{result.device === 'mobile' ? <Smartphone size={12} /> : <Monitor size={12} />}
              {result.name} · {statusLabels[result.status]}</summary>
            <p>{result.detail}</p>
            {failed && <p>失败步骤 {failed.step == null ? '' : failed.step + 1} · {failed.label} · 实际值 {JSON.stringify(failed.actual)}</p>}
            {shot && <ResourceLink href={shot.url} target="_blank" rel="noreferrer">
              <ResourceImage src={shot.url} alt={shot.label} loading="lazy" /><span>{shot.label}</span>
            </ResourceLink>}
            {evidence && <ResourceLink href={evidence.report_url + '?download=true'} target="_blank" rel="noreferrer">下载完整报告</ResourceLink>}
          </details>
        })}
      </section>}
      {ruleReport && <section className={'cv-playtest-rule-report' + (ruleReport.ok ? ' passed' : ' failed')}>
        {ruleReport.ok ? <Check size={13} /> : <X size={13} />}
        <span>{rulesStale ? '历史规则报告 · 请重新验收' : '规则回放'} · {ruleReport.routes.filter(route => route.passed).length}/{ruleReport.routes.length} 条路线通过</span>
        <small>{ruleReport.revision.slice(0, 12)}</small>
        {ruleReport.routes.flatMap(route => (route.checks ?? []).filter(check => !check.passed).map(check =>
          <p key={route.name + check.path}>{route.name} · {check.path} 期望 {JSON.stringify(check.expected)}，实际 {JSON.stringify(check.actual) ?? '缺失'}</p>))}
        {ruleReport.routes.filter(route => route.error).map(route => <p key={route.name + route.error}>{route.name} · {route.error}</p>)}
      </section>}
      {selected && !items.length && state.items.length > 0 && <p className="cv-generation-error">所选场景已移除，请重新选择。</p>}
    </>}
  </div>
  </Modal>
}
