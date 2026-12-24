import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CheckCircle2, ChevronDown, ClipboardCheck, Hammer, RefreshCw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { areas, changeMethod, harnessVerification, matchesVerificationTarget, methods, ruleError } from '../../acceptance'
import { useEvents, type Subscribe } from '../../events'
import type { AcceptanceContract, DeliveryStatus, Project, Run } from '../../types'
import AcceptanceDetails from '../team/AcceptanceDetails'
import AcceptanceRuleFields from './AcceptanceRuleFields'
import Modal from '../shared/Modal'
import './verification.css'

const labels = { unverified: '尚未验证', checking: '验证中', passed: '所选范围验证通过', failed: '验证未通过', incomplete: '验证未完成', stale: '验证已失效' }
const scopes = { presentation: '网页展示 / 原型', increment: '已有项目修改', game: '完整游戏', asset: '资产展示' }

function initialContract(project: Project, delivery: DeliveryStatus): AcceptanceContract {
  if (delivery.acceptance) {
    const contract = structuredClone(delivery.acceptance)
    contract.web_coverage ??= { devices: ['desktop', 'mobile'], areas: ['layout', 'feedback'] }
    return contract
  }
  return { goal: project.description || '检查当前 Web 原型的主要交互与布局', scope: 'presentation',
    criteria: [
      { id: 'validate', description: '工程校验通过', method: 'engine_validate', procedure: '执行当前版本的工程校验并核对错误。', required: true, regression: false },
      { id: 'run', description: '页面可以实际启动', method: 'engine_run', procedure: '在浏览器运行当前页面并检查运行时错误。', required: true, regression: false },
    ], web_coverage: { devices: ['desktop', 'mobile'], areas: ['layout', 'feedback'] } }
}

export default function VerificationPanel({ project, latest, actions, subscribe, signal, active, compact = false, onRun, onAskFix, onBuilt }: {
  project: Project; subscribe: Subscribe; signal: string; active: boolean
  latest: Run | null
  actions?: HTMLDivElement | null
  compact?: boolean
  onRun: (id: string) => void; onAskFix: (text: string) => void
  onBuilt: () => Promise<void>
}) {
  const [delivery, setDelivery] = useState<DeliveryStatus | null>(null)
  const [contract, setContract] = useState<AcceptanceContract | null>(null)
  const [target, setTarget] = useState<{ revision: string; source: string | null; harness: boolean } | null>(null)
  const [budget, setBudget] = useState(20000)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const sequence = useRef(0)
  const attempt = useRef<{ fingerprint: string; id: string } | null>(null)
  const refresh = useCallback(async () => {
    const ticket = ++sequence.current
    try {
      const result = await api.delivery(project.id)
      if (ticket === sequence.current) { setDelivery(result); setError('') }
    } catch (e) { if (ticket === sequence.current) setError(errMsg(e)) }
  }, [project.id])
  useEffect(() => { void refresh(); return () => { sequence.current++ } }, [refresh, signal])
  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => void refresh(), 3000)
    return () => window.clearInterval(timer)
  }, [active, refresh])
  useEvents(subscribe, event => {
    if (['run.status', 'project.version', 'project.restored', 'file.updated', 'build.completed', 'connection.restored'].includes(event.type)) void refresh()
  })
  const prepare = async () => {
    if (busy || active) return
    setBusy(true); setError('')
    try {
      const result = await api.build(project.id, 'validate')
      if (!result.ok) throw new Error(result.log || '生成网页失败')
      await onBuilt(); await refresh()
    } catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const harness = harnessVerification(latest, delivery)
  const changed = target && !matchesVerificationTarget(target, delivery)
  const openVerification = () => {
    if (!delivery) return
    setError('')
    setTarget({ revision: delivery.current_revision, source: delivery.run_id, harness })
    setContract(initialContract(project, delivery))
  }
  const verify = async () => {
    if (!contract || !target || busy || active || !valid) return
    const body = { expected_revision: target.revision, source_run_id: target.source ?? undefined,
      acceptance: contract, max_run_tokens: budget }
    const fingerprint = JSON.stringify(body)
    if (attempt.current?.fingerprint !== fingerprint) attempt.current = { fingerprint, id: crypto.randomUUID() }
    setBusy(true); setError('')
    try {
      const result = await api.verifyProject(project.id, { ...body, request_id: attempt.current.id })
      attempt.current = null; setContract(null); onRun(result.id); void refresh()
    } catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const valid = !!contract && !changed && contract.goal.trim().length >= 2 && budget >= 1 && budget <= 100_000_000 && Number.isInteger(budget)
    && !!contract.web_coverage?.devices.length && !!contract.web_coverage?.areas.length
    && contract.criteria.some(c => c.required) && contract.criteria.every(c => c.description.trim().length >= 2 && c.procedure.trim().length >= 2 && !ruleError(c))
  const title = project.engine === 'dsl' ? '网页交付验证' : '交付验证'
  const verifyButton = <button type="button" className="secondary small" disabled={!delivery || active || busy} onClick={openVerification}>
    <CheckCircle2 size={14}/>{harness ? '验证 Harness 成果' : '验证当前版本'}
  </button>
  return <section className={'verification-panel' + (compact ? ' verification-compact' : '')} aria-label="当前版本交付验证">
    {harness && actions && !delivery?.build_issue && createPortal(verifyButton, actions)}
    <div className="verification-heading">
      {compact ? <button type="button" className="text-button verification-toggle" aria-expanded={showDetails} onClick={() => setShowDetails(!showDetails)}>
        <ClipboardCheck size={15} aria-hidden="true"/><strong>{title}</strong><ChevronDown size={13} aria-hidden="true"/>
      </button> : <><ClipboardCheck size={16}/><strong>{title}</strong></>}
      <span className={'status-chip ' + (delivery?.accepted ? 'good' : 'warn')}>{delivery ? labels[delivery.state] : '读取中…'}</span>
      <span className="grow"/>
      <button type="button" className="text-button" aria-label="刷新验证状态" onClick={() => void refresh()}><RefreshCw size={14}/></button>
      {delivery?.build_issue ? <button type="button" className="secondary small" disabled={active || busy} onClick={() => void prepare()}><Hammer size={14}/>{busy ? '正在生成…' : '生成网页版本'}</button> : verifyButton}
    </div>
    {delivery && (!compact || showDetails) && <>
      <p>{delivery.build_issue || delivery.reason} {delivery.current_revision && <small>{delivery.target === 'web' ? 'Web 版本' : '当前版本'} {delivery.current_revision.slice(0, 10)}</small>}</p>
      {delivery.acceptance && <button type="button" className="text-button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{expanded ? '收起' : '查看'}验证范围与结果</button>}
      {delivery.run_id && <button type="button" className="text-button" onClick={() => onRun(delivery.run_id!)}>查看运行与证据</button>}
      {delivery.repair_draft && <button type="button" className="text-button" onClick={() => onAskFix(delivery.repair_draft!)}>生成可编辑修复需求</button>}
      {expanded && <div className="verification-results"><p className="muted">{delivery.contract_origin === 'post_creation' ? '这份清单在创作后固定，结果仅覆盖列出的要求。' : '本次创作记录的验收范围。'}</p>
        <AcceptanceDetails contract={delivery.acceptance} results={delivery.results}/>
        {delivery.issues.map((issue, i) => <p key={i}>{issue.detail}</p>)}</div>}
    </>}
    {error && <p role="alert" className="job-error">{error}</p>}
    {contract && <Modal wide portal title="固定版本验证" onClose={() => { if (!busy) setContract(null) }} footer={<>
      <button type="button" disabled={busy} onClick={() => setContract(null)}>取消</button>
      <button type="button" className="primary" disabled={busy || active || !valid} onClick={() => void verify()}>{busy ? '正在提交…' : '固定清单并开始验证'}</button>
    </>}>
      <form className="verification-form" onSubmit={event => { event.preventDefault(); void verify() }}>
        {target?.harness && <p>已带入 DeepSeek Harness 的原始验收清单。若境将另开只读任务，由体验官和 QA 检查这个版本，原运行结果保留。</p>}
        <p>试玩和截图评审会调用模型，单独使用本次预算。额度不足时会暂停并保留进度，可追加预算继续或结束验证。</p>
        <p className="muted">事后验证清单 · {target?.revision.slice(0, 12)} · 通过仅表示所选范围通过。</p>
        {changed && <p role="alert" className="job-error">工程版本或来源运行已变化，请关闭后重新核对验证清单。</p>}
        <fieldset disabled={busy || active || !!changed}>
          <label>本次 Token 总预算<input type="number" min={1} max={100000000} step={1} value={budget} onChange={e => setBudget(Number(e.target.value))}/></label>
          <label>要验证的结果<textarea required minLength={2} maxLength={2000} value={contract.goal} onChange={e => setContract({ ...contract, goal: e.target.value })}/></label>
          <label>验证范围<select value={contract.scope} onChange={e => {
            const scope = e.target.value as AcceptanceContract['scope']
            setContract({ ...contract, scope, web_coverage: { ...contract.web_coverage!, areas: scope === 'game' || scope === 'increment' ? Object.keys(areas) as (keyof typeof areas)[] : ['layout', 'feedback'] } })
          }}>{Object.entries(scopes).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
          <div className="verification-options">{(['desktop', 'mobile'] as const).map(device => <label key={device}><input type="checkbox" checked={contract.web_coverage!.devices.includes(device)} onChange={e => setContract({ ...contract, web_coverage: { ...contract.web_coverage!, devices: e.target.checked ? [...contract.web_coverage!.devices, device] : contract.web_coverage!.devices.filter(d => d !== device) } })}/>{device === 'desktop' ? '桌面浏览器' : '手机浏览器'}</label>)}</div>
          <div className="verification-options">{Object.entries(areas).map(([area, text]) => <label key={area}><input type="checkbox" checked={contract.web_coverage!.areas.includes(area as keyof typeof areas)} onChange={e => setContract({ ...contract, web_coverage: { ...contract.web_coverage!, areas: e.target.checked ? [...contract.web_coverage!.areas, area as keyof typeof areas] : contract.web_coverage!.areas.filter(a => a !== area) } })}/>{text}</label>)}</div>
          <p className="muted">原型或局部修改请选择实际适用的流程；需要验证具体行为时添加“实际试玩”项并写清操作与预期。</p>
          {contract.criteria.map((criterion, index) => <div className="verification-criterion" key={criterion.id}>
            <label>检查项 {index + 1}<input required minLength={2} maxLength={600} value={criterion.description} onChange={e => setContract({ ...contract, criteria: contract.criteria.map((c, i) => i === index ? { ...c, description: e.target.value } : c) })}/></label>
            <label>验证方法<select value={criterion.method} onChange={e => setContract({ ...contract, criteria: contract.criteria.map((c, i) => i === index ? changeMethod(c, e.target.value as typeof c.method) : c), visual_targets: contract.visual_targets?.filter(t => t.criterion_id !== criterion.id) })}>{Object.entries(methods)
              .filter(([value]) => (value !== 'visual_review' || criterion.method === 'visual_review') && (value !== 'simulate' || project.engine === 'web'))
              .map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
            <AcceptanceRuleFields criterion={criterion} update={change => setContract({ ...contract,
              criteria: contract.criteria.map((item, position) => position === index ? { ...item, ...change } : item) })}/>
            <label>操作步骤与可观察的预期<textarea required minLength={2} maxLength={1000} value={criterion.procedure} onChange={e => setContract({ ...contract, criteria: contract.criteria.map((c, i) => i === index ? { ...c, procedure: e.target.value } : c) })}/></label>
            <div className="verification-options"><label><input type="checkbox" checked={criterion.required} onChange={e => setContract({ ...contract, criteria: contract.criteria.map((c, i) => i === index ? { ...c, required: e.target.checked } : c) })}/>必需通过</label><label><input type="checkbox" checked={criterion.regression} onChange={e => setContract({ ...contract, criteria: contract.criteria.map((c, i) => i === index ? { ...c, regression: e.target.checked } : c) })}/>保留已有行为</label>
              <button type="button" disabled={contract.criteria.length <= 1} onClick={() => setContract({ ...contract, criteria: contract.criteria.filter((_, i) => i !== index), visual_targets: contract.visual_targets?.filter(t => t.criterion_id !== criterion.id) })}>移除</button></div>
          </div>)}
          <button type="button" disabled={contract.criteria.length >= 24} onClick={() => setContract({ ...contract, criteria: [...contract.criteria, { id: 'check_' + crypto.randomUUID().replaceAll('-', '').slice(0, 12), description: '', method: 'playtest', procedure: '', required: true, regression: false }] })}>添加检查项</button>
        </fieldset>
        {active && <p role="status">请先结束本项目正在进行的运行。</p>}
        {error && <p role="alert" className="job-error">{error}</p>}
      </form>
    </Modal>}
  </section>
}
