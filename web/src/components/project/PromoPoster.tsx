import { useEffect, useState } from 'react'
import { Download, ImagePlus, LoaderCircle } from 'lucide-react'
import type { CoverChoice, PromoInfo, PromoTemplate } from '../../types'
import { errMsg } from '../../api'
import { renderPoster } from '../../publishing'
import './PromoPoster.css'

type Values = Record<string, string | number | boolean>
const defaults = (template: PromoTemplate | undefined): Values =>
  Object.fromEntries((template?.params ?? []).map(param => [param.key, param.default]))

/** 用所选封面画面和内置模板生成宣传图；只下载到本机，不写入工程或部署包。 */
export default function PromoPoster({ pid, info, cover, title: initialTitle, disabled = false }: {
  pid: string; info: PromoInfo; cover: CoverChoice | null; title: string; disabled?: boolean
}) {
  const [templateId, setTemplateId] = useState(info.templates[0]?.id ?? '')
  const template = info.templates.find(item => item.id === templateId)
  const [values, setValues] = useState<Values>(() => defaults(template))
  const [title, setTitle] = useState(initialTitle)
  // 项目描述是内部创作需求，不默认放进公开宣传图。
  const [tagline, setTagline] = useState('')
  const [preview, setPreview] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])
  // 预览只对应生成时的封面，换封面后需要重新生成。
  useEffect(() => setPreview(''), [cover?.source_id, cover?.file])

  const choose = (next: PromoTemplate) => { setTemplateId(next.id); setValues(defaults(next)); setPreview(''); setError('') }
  const generate = async () => {
    if (!cover || !template || !title.trim()) return
    setBusy(true)
    setError('')
    try {
      const blob = await renderPoster(pid, { expected_revision: info.revision, cover, template: template.id,
        title: title.trim(), tagline: tagline.trim(), params: values })
      setPreview(URL.createObjectURL(blob))
    } catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }
  const locked = disabled || busy
  return <div className="promo-poster">
    <p className="cover-help">用所选封面画面生成分享图，适合发到群聊、朋友圈或作品页。宣传图只下载到本机，不放进部署包。</p>
    <fieldset className="promo-templates" disabled={locked}><legend>版式</legend>
      {info.templates.map(item => <label key={item.id} className={item.id === templateId ? 'selected' : ''}>
        <input type="radio" className="sr-only" name={`promo-template-${pid}`} checked={item.id === templateId} onChange={() => choose(item)}/>
        <span className="promo-frame" style={{ aspectRatio: `${item.width} / ${item.height}` }}/>
        <span>{item.label}</span><small>{item.width}×{item.height}</small>
      </label>)}
    </fieldset>
    <fieldset className="promo-fields" disabled={locked}>
      <label>标题<input value={title} maxLength={80} onChange={event => { setTitle(event.target.value); setPreview('') }}/></label>
      <label>一句话介绍<input value={tagline} maxLength={120} placeholder="告诉朋友怎么玩、有什么乐趣" onChange={event => { setTagline(event.target.value); setPreview('') }}/></label>
      {template?.params.map(param => {
        const update = (value: string | number | boolean) => { setValues(previous => ({ ...previous, [param.key]: value })); setPreview('') }
        const value = values[param.key] ?? param.default
        if (param.type === 'bool') return <label key={param.key} className="promo-check"><input type="checkbox" checked={value === true} onChange={event => update(event.target.checked)}/>{param.label}</label>
        if (param.type === 'color') return <label key={param.key} className="promo-color">{param.label}<input type="color" value={String(value)} onChange={event => update(event.target.value)}/></label>
        if (param.type === 'number') return <label key={param.key}>{param.label}<input type="number" step="0.05" value={Number(value)} onChange={event => update(Number(event.target.value))}/></label>
        return <label key={param.key}>{param.label}<input value={String(value)} maxLength={60} onChange={event => update(event.target.value)}/></label>
      })}
    </fieldset>
    <div className="promo-actions">
      <button type="button" className="secondary" disabled={locked || !cover || !template || !title.trim()} onClick={() => void generate()}>
        {busy ? <LoaderCircle size={15} className="spin"/> : <ImagePlus size={15}/>}{busy ? '正在渲染…' : '生成宣传图'}
      </button>
      {!cover && <span className="cover-help">先在上方选择一张封面画面。</span>}
      {preview && template && <a className="secondary" href={preview} download={`${pid}-${template.id}.png`}><Download size={15}/>下载 PNG</a>}
    </div>
    {error && <p role="alert" className="job-error">{error}</p>}
    {preview && template && <img className="promo-preview" src={preview} alt={`${template.label}预览`} style={{ aspectRatio: `${template.width} / ${template.height}` }}/>}
  </div>
}
