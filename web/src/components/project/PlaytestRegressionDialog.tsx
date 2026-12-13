import { useEffect, useState } from 'react'
import { ClipboardCheck, LoaderCircle } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { PlaytestRegression } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { regressionIsStale, regressionRepair } from '../../playtest-regression'
import './experience.css'

const labels = { passed: '通过', failed: '失败', unverified: '未完成' }
const device = (value: string) => value === 'mobile' ? '手机' : '桌面'

export default function PlaytestRegressionDialog({ pid, active, versionSignal, onClose, onHistory, onReport, onAskFix,
  onOpenSource }: {
  pid: string; active: boolean; versionSignal?: string; onClose: () => void; onHistory: () => void
  onReport: (report: PlaytestRegression) => void; onAskFix?: (text: string) => void
  onOpenSource: (source: SourceLocation) => void
}) {
  const [info, setInfo] = useState<PlaytestRegression | null>(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    setLoading(true)
    void api.playtestRegression(pid).then(result => {
      if (current) setInfo(result)
    }).catch(failure => {
      if (current) { setInfo(null); setError(errMsg(failure)) }
    }).finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [pid, versionSignal, attempt])

  const run = async () => {
    if (!info?.items.length || loading || busy || active) return
    setBusy(true)
    setError('')
    try {
      const result = await api.runPlaytestRegression(pid, info.current_revision)
      setInfo(result)
      onReport(result)
    } catch (failure) {
      setError(errMsg(failure))
      setAttempt(value => value + 1)
    } finally {
      setBusy(false)
    }
  }

  const report = info?.report
  const stale = !!info && regressionIsStale(info)
  const repair = info ? regressionRepair(info) : ''
  return <Modal title="玩法回归" wide onClose={() => { if (!busy) onClose() }} footer={<>
    <button type="button" className="secondary" disabled={busy} onClick={onClose}>关闭</button>
    <button type="button" className="primary" disabled={!info?.items.length || loading || busy || active} onClick={() => void run()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <ClipboardCheck size={15}/>}
      {busy ? '正在重放…' : '运行回归'}
    </button>
  </>}>
    <div className="experience-details" aria-busy={busy || loading}>
      <p>用本地浏览器执行示例和项目的玩法场景。全程无需调用模型。</p>
      {loading && <p role="status">正在读取当前版本和基线…</p>}
      {active && <p role="status">项目正在制作，结束本轮后即可回归。</p>}
      {busy && <p role="status">正在执行 {info?.items.length} 个场景，每个场景使用独立浏览器页面。</p>}
      {error && <p role="alert" className="job-error">{error}</p>}
      {!loading && !info && <button type="button" className="text-button" onClick={() => { setError(''); setAttempt(value => value + 1) }}>重新读取</button>}
      {info && <>
        <small className="muted">当前版本 {info.current_revision.slice(0, 12)}</small>
        {info.items.length ? <ul>{info.items.map(item => <li key={item.id}>{item.scenario.name} · {device(item.scenario.device)}{item.source === 'example' && ' · 示例自带'}{item.source === 'template' && ' · 模板自带'}{item.source === 'recorded' && ' · 真人录制'}</li>)}</ul> : <>
          <p>请先在版本历史中选取一条已通过的试玩记录，保留为回归基线。</p>
          <button type="button" className="secondary small" onClick={() => { onClose(); onHistory() }}>查看版本历史</button>
        </>}
      </>}
      {report && !busy && <section aria-label="最近一次回归">
        <h4>最近一次回归 · {report.revision.slice(0, 12)}</h4>
        {stale && <p className="muted" role="status">工程或基线已更新，请重新运行回归。</p>}
        {repair && onAskFix && <button type="button" className="secondary small" onClick={() => { onClose(); onAskFix(repair) }}>按回归结果生成修复草稿</button>}
        {report.results.map(row => {
          const evidence = row.evidence
          const failure = evidence?.checks.find(check => !check.passed)
          const shot = evidence?.screenshots.find(frame => failure && frame.step_index === failure.step)
            ?? evidence?.screenshots.at(-1)
          return <details key={row.baseline_id} className="playtest-record" open={row.status !== 'passed'}>
            <summary>{device(row.device)} · {row.name} · {labels[row.status]}</summary>
            {failure?.step != null && <p>失败步骤 {failure.step + 1} · {failure.label}</p>}
            {failure?.input_bindings?.flatMap(binding => [
              binding.registration, ...binding.callers.slice(0, 2),
            ]).map((location, index) => {
              const line = location.definition_line ?? location.line
              const label = location.symbol || location.path
              return <button key={`${location.path}:${line}:${index}`} type="button" className="text-button"
                aria-label={`打开 ${label} 的源码第 ${line} 行`}
                onClick={() => onOpenSource({
                  file: location.path, line, column: location.definition_line ? 1 : location.column,
                  symbol: location.symbol ?? '',
                })}>
                {label} · {location.path}:{line}
              </button>
            })}
            <p className="regression-detail">{row.detail}</p>
            {shot && <div className="playtest-shots"><ResourceLink href={shot.url} target="_blank" rel="noreferrer">
              <ResourceImage src={shot.url} alt={shot.label} loading="lazy"/><span>{shot.label}</span>
            </ResourceLink></div>}
            {evidence && <ResourceLink href={evidence.report_url + '?download=true'} target="_blank" rel="noreferrer">下载完整操作报告</ResourceLink>}
          </details>
        })}
      </section>}
    </div>
  </Modal>
}
