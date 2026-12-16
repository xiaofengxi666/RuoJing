import { useEffect, useState } from 'react'
import { resourceBlob } from '../../api'
import type { PlayerObserver, PlayerObservation, PlayerPrediction, Task } from '../../types'
import { observationText, observerFrame, observerNote, observerQuestion, observerSummary, verifiedPixels } from '../../player-observer'
import './player-observer.css'

const units: Record<string, string> = {
  fuel: '燃料', position: '位置', moves: '步数', total: '总数', score: '得分', coins: '金币',
  energy: '能量', health: '生命值', lives: '生命次数', progress: '进度', remaining: '剩余量',
}

function OriginalFrame({ path, sha, onVerify }: { path: string; sha: string; onVerify: (identity: string) => void }) {
  const [source, setSource] = useState('')
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const request = new AbortController()
    let url = ''
    void resourceBlob(path, request.signal).then(async blob => {
      const valid = await verifiedPixels(blob, sha)
      if (request.signal.aborted) return
      if (!valid) return setFailed(true)
      url = URL.createObjectURL(blob)
      setSource(url)
    }).catch(() => { if (!request.signal.aborted) setFailed(true) })
    return () => {
      request.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [path, sha])
  if (failed) return <p role="status">无法核实这张截图。请重新展开记录或检查原始文件。</p>
  if (!source) return <p role="status">正在核对原始截图…</p>
  return <a href={source} target="_blank" rel="noopener noreferrer" title="打开原尺寸截图">
    <img src={source} alt="观察者看到的操作前画面，点击查看原图" onLoad={() => onVerify(path + sha)} onError={() => setFailed(true)}/>
  </a>
}

function inputLabel(item: PlayerPrediction | PlayerObservation) {
  if (item.key) return item.key
  if ('action' in item) return (item.action === 'touch' ? '触摸' : '点击') + '（' + item.point?.map(Math.round).join(', ') + ' 像素）'
  return '按钮位置（' + item.point?.map(n => Number((n / 10).toFixed(1)) + '%').join(', ') + '）'
}

function Comparison({ item, actual }: { item: PlayerPrediction; actual?: PlayerObservation }) {
  const number = item.number
  return <article className="observer-choice">
    <div><strong>{inputLabel(item)}</strong><span>{actual ? observationText(actual) : '缺少对应实测'}</span></div>
    <p><b>画面依据</b>　{item.cue}</p>
    <p><b>模型预期</b>　{item.effect}</p>
    {number && <p><b>数值预测</b>　{units[number.field] ?? number.field}（{number.field}） {number.before} → {number.after}</p>}
    {actual && <p title={actual.evidence_id}><b>实际操作</b>　{inputLabel(actual)}
      {actual.field && <> · {actual.field}　{actual.before} → {actual.after}</>}</p>}
  </article>
}

export function PlayerObserverReview({ audit, projectId, task, onReviewDraft }: {
  audit: PlayerObserver; projectId: string; task: Task; onReviewDraft?: (text: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [verified, setVerified] = useState('')
  if (audit.version !== 1 || audit.channel !== 'pixels') return null
  const { models, source, observations, usage } = audit
  const path = observerFrame(projectId, audit, task.playtests ?? [])
  const question = path && source && verified === path + source.sha256 ? observerQuestion(audit) : undefined
  return <details className="run-block observer-review" onToggle={event => {
    setOpen(event.currentTarget.open)
    if (!event.currentTarget.open) setVerified('')
  }}>
    <summary>玩家视角预测 · {observerSummary(audit)}</summary>
    {open && <>
      <p>{observerNote(audit)}</p>
      {source && <figure>
        {path ? <OriginalFrame key={path + source.sha256} path={path} sha={source.sha256} onVerify={setVerified}/> : <p>本记录没有可核对的原图。</p>}
        <figcaption>{source.device === 'mobile' ? '手机' : '桌面'} · 第 {source.step + 1} 步之前
          <span title={audit.revision}>版本 {audit.revision?.slice(0, 10)}</span></figcaption>
      </figure>}
      {audit.predictions?.map((item, index) => <Comparison key={index} item={item}
        actual={observations?.find(o => o.prediction === index)}/>)}
      {observations?.filter(o => o.prediction == null).map(o => <p key={o.evidence_id}>
        实际操作为 {inputLabel(o)}。{observationText(o)}。</p>)}
      {models && <p className="observer-origin">制作模型 {models.maker || '未记录'} · 观察模型 {models.observer}
        <br/>{models.relation === 'same' ? '模型名称显示可能同源，双方可能有相同盲点。'
          : models.relation === 'different_names' ? '模型家族名称不同，仍可能共享判断偏差。' : '无法根据名称判断模型是否同源。'}
      </p>}
      {usage && <p>本次预测使用的 Token　输入 {usage.prompt_tokens?.toLocaleString() ?? '未知'} · 输出 {usage.completion_tokens?.toLocaleString() ?? '未知'}</p>}
      <p className="muted">仅凭单张画面预测。没有真人参与这项判断，结果不影响验收。</p>
      {onReviewDraft && question && <button className="btn small" type="button" onClick={() => onReviewDraft(question)}
        title="追加到当前输入框，确认后可手动发送">把复核问题加入草稿</button>}
    </>}
  </details>
}
