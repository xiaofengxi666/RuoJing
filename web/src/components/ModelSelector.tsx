import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, Cpu, LoaderCircle, RefreshCw, Search, Settings2, X } from 'lucide-react'
import { api, errMsg } from '../api'
import { useMeta } from '../meta'
import { useToast } from '../ui'
import './model-selector.css'

type Props = { compact?: boolean; disabled?: boolean; onSettings: () => void }

export default function ModelSelector({ compact = false, disabled = false, onSettings }: Props) {
  const { llm, settings, changingModel, changeModel } = useMeta()
  const notify = useToast()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [models, setModels] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [position, setPosition] = useState<CSSProperties>({})
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const id = useId()
  const current = llm?.model || ''
  const choices = [...new Set([current, ...models].filter(Boolean))]
  const matching = choices.filter(model => model.toLowerCase().includes(query.trim().toLowerCase()))
  const custom = query.trim()
  const exact = choices.find(model => model.toLowerCase() === custom.toLowerCase())
  let host = ''
  try { host = new URL(settings?.llm.base_url || '').hostname } catch { /* settings not loaded */ }

  const close = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) requestAnimationFrame(() => trigger.current?.focus())
  }

  useEffect(() => {
    if (!open || !llm?.configured) return
    let cancelled = false
    setLoading(true)
    setLoadError('')
    setModels([])
    api.models().then(result => {
      if (!cancelled) setModels(result.models)
    }).catch(error => {
      if (!cancelled) setLoadError(errMsg(error))
    }).finally(() => {
      if (!cancelled) setLoading(false)
    })
    return () => { cancelled = true }
  }, [open, refresh, llm?.configured, settings?.llm.base_url, settings?.llm.api_key])

  useLayoutEffect(() => {
    if (!open) return
    const place = () => {
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const width = Math.min(340, window.innerWidth - 24)
      const below = window.innerHeight - anchor.bottom - 20
      const above = anchor.top - 20
      const upwards = below < 390 && above > below
      setPosition({ width,
        left: Math.max(12, Math.min(anchor.right - width, window.innerWidth - width - 12)),
        top: upwards ? undefined : anchor.bottom + 8,
        bottom: upwards ? window.innerHeight - anchor.top + 8 : undefined,
        maxHeight: Math.max(100, upwards ? above : below),
      })
    }
    place()
    const outside = (event: PointerEvent | FocusEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !trigger.current?.contains(target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open])

  useEffect(() => {
    if (open) (search.current ?? panel.current)?.focus({ preventScroll: true })
  }, [open])

  const choose = async (model: string) => {
    if (changingModel || !model || !llm?.configured) return
    setSaveError('')
    try {
      await changeModel(model)
      if (panel.current) close(true)
    } catch (error) {
      setSaveError(errMsg(error))
      if (!panel.current) notify(errMsg(error))
    }
  }

  const keyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape') { event.stopPropagation(); close(true); return }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    if (event.target === search.current && ['Home', 'End'].includes(event.key)) return
    const items = Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role="option"]:not(:disabled)') ?? [])
    if (!items.length) return
    event.preventDefault()
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : event.key === 'ArrowDown' ? (index + 1) % items.length : (index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length)
    items[next]?.focus()
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={'model-picker-trigger ' + (compact ? 'model-picker-compact' : 'pill model-pill')}
        aria-label={`${compact ? '创作模型' : '大语言模型'}：${current || '未配置'}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        disabled={disabled || !settings || changingModel}
        title="选择大语言模型"
        onClick={() => { setQuery(''); setSaveError(''); setOpen(value => !value) }}
        onKeyDown={event => {
          if (event.key === 'ArrowDown') { event.preventDefault(); setOpen(true) }
          if (event.key === 'Escape') close()
        }}
      >
        {changingModel ? <LoaderCircle size={14} className="spin" /> : <Cpu size={14} />}
        <span className="model-picker-name">{current || '选择模型'}</span>
        {!compact && <b className={llm?.configured ? '' : 'off'}>{llm?.configured ? '已配置' : '未配置'}</b>}
        <ChevronDown size={13} className={open ? 'model-picker-chevron open' : 'model-picker-chevron'} />
      </button>
      {open && createPortal(
        <div ref={panel} id={id} className="model-picker-panel" role="dialog" aria-label="选择大语言模型" tabIndex={-1} style={position} onKeyDown={keyboard}>
          <div className="model-picker-heading">
            <span className="model-picker-icon"><Cpu size={17} /></span>
            <div><strong>选择模型</strong><small title={host}>{host || '尚未配置服务'}</small></div>
            <button type="button" className="icon-button tiny" aria-label="关闭模型选择" onClick={() => close(true)}><X size={15} /></button>
          </div>
          {llm?.configured ? <>
            <label className="model-picker-search">
              <Search size={15} />
              <input ref={search} aria-label="搜索或输入模型名称" placeholder="搜索或输入模型名称…" maxLength={200} value={query} disabled={changingModel} onChange={event => setQuery(event.target.value)} onKeyDown={event => {
                if (event.nativeEvent.isComposing) return
                if (event.key === 'Enter') {
                  event.preventDefault(); event.stopPropagation()
                  if (custom) void choose(exact || custom)
                }
              }} />
            </label>
            <div className="model-picker-list" role="listbox" aria-label="服务模型" aria-busy={loading || changingModel}>
              {matching.map(model => (
                <button type="button" role="option" aria-selected={model === current} key={model} title={model} disabled={changingModel} onClick={() => void choose(model)}>
                  <span>{model}</span>{model === current && <><small>当前</small><Check size={15} /></>}
                </button>
              ))}
            </div>
            {loading && <p className="model-picker-note" role="status"><LoaderCircle size={13} className="spin" />正在获取服务模型…</p>}
            {!loading && loadError && <div className="model-picker-notice"><p>{loadError}</p><button type="button" disabled={changingModel} onClick={() => setRefresh(value => value + 1)}><RefreshCw size={12} />重试</button></div>}
            {!loading && !loadError && !models.length && <p className="model-picker-note">服务未返回其他模型，可在上方输入名称。</p>}
            {custom && !exact && <button type="button" className="model-picker-custom" disabled={changingModel} onClick={() => void choose(custom)}><Cpu size={14} /><span>使用「{custom}」</span></button>}
            <p className="model-picker-hint">切换后立即保存。请选择支持工具调用的模型。</p>
          </> : <div className="model-picker-empty"><strong>先连接一个模型服务</strong><p>配置服务地址和 API Key 后，即可在这里选择模型。</p></div>}
          {saveError && <p className="model-picker-error" role="alert">{saveError}</p>}
          {changingModel && <p className="model-picker-note" role="status"><LoaderCircle size={13} className="spin" />正在保存模型…</p>}
          <button type="button" className="model-picker-settings" disabled={changingModel} onClick={() => { close(); onSettings() }}><Settings2 size={14} />模型连接设置<span>服务地址与密钥</span></button>
        </div>, document.body,
      )}
    </>
  )
}
