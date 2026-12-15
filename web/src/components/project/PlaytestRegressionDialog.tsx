import { useEffect, useState } from 'react'
import { ClipboardCheck, History, LoaderCircle, LockKeyhole, Monitor, Smartphone } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { PlaytestRegression } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { regressionConditions, regressionIsStale, regressionRepair } from '../../playtest-regression'
import './experience.css'
import './playtest-regression.css'

const labels = { passed: '通过', failed: '失败', unverified: '未完成' }
const device = (value: string) => value === 'mobile' ? '手机' : '桌面'

function Baseline({ scenario, source }: PlaytestRegression['items'][number]) {
  const conditions = regressionConditions(scenario)
  const origin = source === 'example' ? '示例自带' : source === 'template' ? '模板自带'
    : source === 'recorded' ? '录制路线' : '试玩记录'
  return <li>
    <div className="regression-plan">
      <strong>{scenario.name}</strong>
      {conditions.length === 1 && <span>{conditions[0]}</span>}
      {conditions.length > 1 && <details>
        <summary>查看 {conditions.length} 项复验条件</summary>
        {conditions.map(line => <span key={line}>{line}</span>)}
      </details>}
    </div>
    <small>{origin}{scenario.seed != null && ` · 种子 ${scenario.seed}`}</small>
    <small>{scenario.device === 'mobile' ? <Smartphone size={14}/> : <Monitor size={14}/>}{device(scenario.device)}</small>
  </li>
}

export default function PlaytestRegressionDialog({ pid, active, versionSignal, onClose, onHistory, onRecord, onReport, onAskFix,
  onOpenSource }: {
  pid: string; active: boolean; versionSignal?: string; onClose: () => void; onHistory: () => void
  onReport: (report: PlaytestRegression) => void; onAskFix?: (text: string) => void
  onOpenSource: (source: SourceLocation) => void; onRecord?: () => void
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
  return <Modal title={<><LockKeyhole size={18}/> 体验锁与玩法回归</>} wide className="play-regression" onClose={() => { if (!busy) onClose() }} footer={<>
    <button type="button" className="secondary" disabled={busy} onClick={onClose}>关闭</button>
    <button type="button" className="primary" disabled={!info?.items.length || loading || busy || active} onClick={() => void run()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <ClipboardCheck size={15}/>}
      {busy ? '正在重放…' : '运行回归'}
    </button>
  </>}>
    <div className="experience-details" aria-busy={busy || loading}>
      <p>在本地浏览器重放每条路线，检查锁定的结果是否仍然成立。运行回归无需调用模型。</p>
      {loading && <p role="status">正在读取当前版本和基线…</p>}
      {active && <p role="status">项目正在制作，结束本轮后即可回归。</p>}
      {busy && <p role="status">正在执行 {info?.items.length} 个场景，每个场景使用独立浏览器页面。</p>}
      {error && <p role="alert" className="job-error">{error}</p>}
      {!loading && !info && <button type="button" className="text-button" onClick={() => { setError(''); setAttempt(value => value + 1) }}>重新读取</button>}
      {info && <>
        <div className="regression-heading">
          <strong>回归基线 · {info.items.length}</strong><small>当前版本 {info.current_revision.slice(0, 12)}</small>
        </div>
        {info.items.length ? <ul>{info.items.map(item => <Baseline key={item.id} {...item}/>)}</ul> : <div className="regression-empty">
          <strong>还没有需要复验的路线</strong>
          <p>用时光机录一段操作，选中要保留的结果并复验。也可以从版本历史中选取已通过的试玩记录。</p>
          {onRecord && <button type="button" className="secondary small regression-record" disabled={loading || busy || active} onClick={onRecord}>
            <History size={15}/> 去时光机</button>}
          <button type="button" className="text-button" onClick={() => { onClose(); onHistory() }}>查看版本历史</button>
        </div>}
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
            <summary>{device(row.device)} · {row.name} <strong data-status={row.status}>{labels[row.status]}</strong></summary>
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
