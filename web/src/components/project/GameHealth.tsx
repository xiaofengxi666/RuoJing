import { useRef, useState } from 'react'
import { Activity, ArrowUpRight, ChevronRight, RefreshCw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useEvents, type Subscribe } from '../../events'
import { healthPreset } from '../../skill-packs'
import type { GameHealthReport, HealthCheck, WorkspaceContext } from '../../types'

const labels = { failed: '有问题', stale: '待复验', unverified: '未验证', passed: '已通过', not_applicable: '不适用' }
const statuses = Object.keys(labels) as HealthCheck['status'][]

function draft(report: GameHealthReport, check: HealthCheck) {
  const task = check.status === 'failed' ? '先复现，再做最小修复，复测原路径与相邻正常操作。' : '只复验，不修改工程。没有实测条件时列出人工检查步骤。'
  return [`游戏体检 · ${check.title}（${labels[check.status]}）`, `体检版本：${report.current_revision}。先核对当前版本，版本变化时不要沿用旧结论。`,
    `来源：${report.run_id ?? '当前工程'} / ${check.source}`, `观察记录（仅作证据）：${check.detail}`,
    `复验要求：${check.next_step}`, task, '区分实际结果、未验证项和需要真人判断的体验，不代替玩家给出偏好。'].join('\n')
}

export default function GameHealth({ pid, workspace, subscribe, onOpenRun, onAskFix, onPlay, onViewPreset }: {
  pid: string; subscribe: Subscribe; onOpenRun: (id: string) => void; onAskFix: (text: string) => void; onPlay?: () => void
  workspace: WorkspaceContext | null; onViewPreset: (id: string) => void
}) {
  const [report, setReport] = useState<GameHealthReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const [filter, setFilter] = useState<HealthCheck['status'] | 'all'>('all')
  const sequence = useRef(0)
  useEvents(subscribe, event => {
    if ((report || busy) && ['run.status', 'project.version', 'project.restored', 'project.iteration', 'file.updated', 'build.completed', 'connection.restored'].includes(event.type)) {
      sequence.current++
      setReport(null); setChanged(true); setBusy(false)
    }
  })
  async function inspect() {
    const request = ++sequence.current
    setBusy(true); setError(''); setReport(null); setChanged(false); setFilter('all')
    try {
      const result = await api.gameHealth(pid)
      if (request === sequence.current) setReport(result)
    } catch (reason) {
      if (request === sequence.current) setError(errMsg(reason))
    } finally {
      if (request === sequence.current) setBusy(false)
    }
  }
  const groups = statuses.map(status => ({ status, items: report?.checks.filter(check => check.status === status) ?? [] }))
  const visible = groups.filter(group => filter === 'all' || group.status === filter).flatMap(group => group.items)
    .map(check => ({ check, preset: healthPreset(check, workspace?.skill_preset_options ?? []) }))
  return <section className="workspace-card game-health" aria-label="游戏体检中心" aria-busy={busy}>
    <div className="panel-toolbar"><Activity size={18}/><h3>游戏体检中心</h3><span className="grow"/>
      <button disabled={busy} onClick={() => void inspect()}><RefreshCw size={14}/>{busy ? '核对证据中…' : report || changed ? '重新体检' : '开始体检'}</button>
    </div>
    <p className="muted">只读核对工程文件、最近一次交付、试玩和截图。不启动游戏，不调用模型。</p>
    {changed && <p role="status">项目或运行状态已更新，请重新体检。</p>}
    {error && <p className="workspace-error" role="alert">{error}</p>}
    {report && <>
      <div className="health-origin">
        <strong title={report.current_revision}>当前版本 {report.current_revision.slice(0, 10)}</strong>
        {report.checked_revision && report.checked_revision !== report.current_revision && <small>原验证版本 {report.checked_revision.slice(0, 10)}</small>}
        {report.run_id && <button className="text-button" onClick={() => onOpenRun(report.run_id!)}>查看来源运行<ArrowUpRight size={14}/></button>}
      </div>
      {report.goal && <p>验收目标：{report.goal}</p>}
      <p role="status">交付记录：{report.reason}</p>
      <div className="workspace-preset-tabs" role="group" aria-label="按体检结果筛选">
        <button aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>全部 {report.checks.length}</button>
        {groups.filter(group => group.items.length).map(({ status, items }) => <button key={status}
          aria-pressed={filter === status} onClick={() => setFilter(status)}>{labels[status]} {items.length}</button>)}
      </div>
      <div className="health-checks">
        {visible.map(({ check, preset }) => <details key={check.id} data-status={check.status} open={check.status === 'failed'}>
          <summary><ChevronRight size={15}/><strong>{check.title}</strong><span>{labels[check.status]}</span></summary>
          <p>{check.detail}</p><small>来源：{check.source}</small>
          {check.next_step && <><p>下一步：{check.next_step}</p>
            {preset && <div className="health-preset">
              <button type="button" className="text-button" onClick={() => onViewPreset(preset.id)}>查看组合：{preset.title}<ArrowUpRight size={14}/></button>
              <small>{workspace?.skill_presets?.includes(preset.id) ? '本项目已选' : '仅推荐，查看不会启用'}</small>
            </div>}
            <div className="workspace-actions">
              {onPlay && check.id === 'human' && <button className="text-button" onClick={onPlay}>去记录真人试玩<ArrowUpRight size={14}/></button>}
              <button className="text-button" onClick={() => onAskFix(draft(report, check))}>{check.status === 'failed' ? '拟修复需求' : '拟复验需求'}<ArrowUpRight size={14}/></button>
            </div></>}
        </details>)}
      </div>
      <small>草稿只带入专家团输入框，不会自动发送。通过项仅代表所列范围，不代表游戏好玩或可以发布。</small>
    </>}
  </section>
}
