import { useEffect, useState } from 'react'
import { api, errMsg, type WechatPreview } from '../../api'
import type { BuildResult } from '../../types'
import { ResourceImage } from '../shared/Resource'
import './wechat-device-review.css'

export default function WechatDeviceReview({ pid, refresh, result }: {
  pid: string; refresh: number; result: BuildResult | null
}) {
  const [preview, setPreview] = useState<WechatPreview | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let active = true
    api.wechatPreview(pid).then(value => {
      if (active) {
        setPreview(current => current?.review && current.preview_id === value?.preview_id && !value.review ? current : value)
        setError('')
      }
    }).catch(e => {
      if (active) { setPreview(null); setError(errMsg(e)) }
    })
    return () => { active = false }
  }, [pid, refresh, result, retry])
  if (error) return <p role="alert">{error} <button type="button" onClick={() => setRetry(n => n + 1)}>重新读取真机记录</button></p>
  if (!preview) return null
  return <ReviewForm key={preview.preview_id} pid={pid} preview={preview}
    onSaved={saved => setPreview(current => current?.preview_id === saved.preview_id ? saved : current)}
    reload={() => setRetry(n => n + 1)} />
}

function ReviewForm({ pid, preview, onSaved, reload }: {
  pid: string; preview: WechatPreview; onSaved: (value: WechatPreview) => void; reload: () => void
}) {
  const [device, setDevice] = useState('')
  const [steps, setSteps] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  async function submit(passed: boolean) {
    setSaving(true)
    setError('')
    try {
      const saved = await api.reviewWechatPreview(pid, {
        preview_id: preview.preview_id, revision: preview.revision, device, steps, passed,
      })
      onSaved(saved)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setSaving(false)
    }
  }
  const review = preview.review
  const disabled = saving || !device.trim() || steps.trim().length < 2
  return <section className="wechat-device-review" aria-label="微信真机验收">
    <header><strong>微信真机验收</strong> <small title={preview.revision}>工程版本 {preview.revision.slice(0, 12)}</small></header>
    {review ? <>
      <p role="status">{review.passed ? '真机通过' : '真机未通过'} · {review.device}</p>
      <p>{review.steps}</p>
    </> : <>
      <ResourceImage src={preview.qr_url} width={160} height={160} alt="微信小游戏真机预览二维码" />
      <p>请用微信扫码，按本次验收要求试玩后填写结果。</p>
      <label>测试设备<input value={device} onChange={e => setDevice(e.target.value)} maxLength={120} placeholder="机型、系统及微信版本" /></label>
      <label>实测步骤与结果<textarea value={steps} onChange={e => setSteps(e.target.value)} maxLength={1200} rows={2}
        placeholder="记录首次触控、结算和重来时观察到的结果" /></label>
      <div className="review-actions">
        <button type="button" className="secondary small" disabled={disabled} onClick={() => void submit(false)}>记录未通过</button>
        <button type="button" className="primary small" disabled={disabled} onClick={() => void submit(true)}>记录通过</button>
      </div>
    </>}
    {error && <p role="alert">{error} <button type="button" onClick={reload}>刷新预览</button></p>}
  </section>
}
