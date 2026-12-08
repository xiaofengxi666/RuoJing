import { useEffect, useState } from 'react'
import { Camera, ImageOff, LoaderCircle } from 'lucide-react'
import type { CoverChoice, PromoInfo } from '../../types'
import { errMsg } from '../../api'
import { capturePromo, promoInfo } from '../../publishing'
import { ResourceImage } from '../shared/Resource'
import './CoverPicker.css'

const same = (a: CoverChoice | null | undefined, b: CoverChoice) => !!a && a.source_id === b.source_id && a.file === b.file

/**
 * 作品封面选择：候选画面只来自当前版本的试玩截图或首屏拍摄。
 * value 为 undefined 表示尚未决定，加载后默认选第一张；null 表示明确不用封面。
 */
export default function CoverPicker({ pid, name, revision, value, onChange, onInfo, disabled = false, compact = false }: {
  pid: string; name: string; revision: string; value: CoverChoice | null | undefined
  onChange: (cover: CoverChoice | null, automatic?: boolean) => void; onInfo?: (info: PromoInfo) => void; disabled?: boolean; compact?: boolean
}) {
  const [info, setInfo] = useState<PromoInfo | null>(null)
  const [error, setError] = useState('')
  const [capturing, setCapturing] = useState<'' | 'desktop' | 'mobile'>('')
  const [attempt, setAttempt] = useState(0)
  const receive = (next: PromoInfo) => { setInfo(next); onInfo?.(next) }

  useEffect(() => {
    let current = true
    setInfo(null)
    setError('')
    void promoInfo(pid).then(next => { if (current) receive(next) }).catch(error => { if (current) setError(errMsg(error)) })
    return () => { current = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在项目、版本或手动重试时重新读取
  }, [pid, revision, attempt])

  const stale = !!info && info.revision !== revision
  useEffect(() => {
    if (info && !stale && value === undefined) onChange(info.candidates[0] ?? null, true)
  }, [info, stale, value, onChange])

  const capture = async (device: 'desktop' | 'mobile') => {
    setCapturing(device)
    setError('')
    try {
      const result = await capturePromo(pid, device, revision)
      receive(result)
      const shots = result.capture.screenshots
      if (shots.length) onChange({ source_id: result.capture.id, file: shots[shots.length - 1].file })
      if (result.capture.errors.length) setError('拍摄时页面有报错，画面可能不完整：' + result.capture.errors[0])
    } catch (error) { setError(errMsg(error)) }
    finally { setCapturing('') }
  }

  const locked = disabled || !!capturing
  return <fieldset className={'cover-picker' + (compact ? ' compact' : '')} disabled={locked}>
    <legend>{compact ? '作品封面' : '作品封面（选填）'}</legend>
    {!compact && <p className="cover-help">从当前版本的真实画面中选一张，部署后显示在作品卡片上，玩家点击封面后开始游戏。</p>}
    {!info && !error && <p role="status" className="cover-help">正在读取当前版本的画面…</p>}
    {stale && <p role="alert" className="job-error">工程版本已改变，请重新检查后再选择封面。</p>}
    {info && !stale && <div className="cover-grid" role="radiogroup" aria-label={`${name}的封面`}>
      <label className={'cover-option cover-none' + (value === null ? ' selected' : '')}>
        <input type="radio" className="sr-only" name={`cover-${pid}`} checked={value === null} onChange={() => onChange(null)}/>
        <span className="cover-thumb"><ImageOff size={20}/></span><span>不使用封面</span>
      </label>
      {info.candidates.map(item => <label key={item.source_id + item.file} className={'cover-option' + (same(value, item) ? ' selected' : '')}>
        <input type="radio" className="sr-only" name={`cover-${pid}`} checked={same(value, item)} onChange={() => onChange({ source_id: item.source_id, file: item.file })}/>
        <span className="cover-thumb"><ResourceImage src={item.url} alt="" loading="lazy"/></span>
        <span>{item.source === 'capture' ? '首屏' : '试玩'} · {item.label || '画面'}</span>
        <small>{item.device === 'mobile' ? '手机' : '桌面'}{item.note && ' · ' + item.note}</small>
      </label>)}
    </div>}
    {info && !stale && !info.candidates.length && <p className="cover-help">当前版本还没有可用画面。拍一张首屏，或在验证当前版本后从试玩截图中挑选。</p>}
    <div className="cover-actions">
      <span>拍摄当前版本首屏：</span>
      {(['desktop', 'mobile'] as const).map(device => <button key={device} type="button" className="secondary" disabled={locked || !info || stale} onClick={() => void capture(device)}>
        {capturing === device ? <LoaderCircle size={14} className="spin"/> : <Camera size={14}/>}{device === 'desktop' ? '桌面' : '手机'}
      </button>)}
      {capturing && <span role="status">正在隔离浏览器中打开游戏…</span>}
    </div>
    {error && <div role="alert"><p className="job-error">{error}</p>{!info && <button type="button" className="text-button" onClick={() => setAttempt(n => n + 1)}>重新读取</button>}</div>}
  </fieldset>
}
