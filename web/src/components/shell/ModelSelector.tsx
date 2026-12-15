import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, ChevronRight, Cpu, Infinity as InfinityIcon, Info, LoaderCircle, RefreshCw, Search, Settings2, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { useToast } from '../../ui'
import { formatModelPrice, modelDetails, modelFamily, type ReasoningEffort } from '../../model-picker'
import './model-selector.css'

type Props = { compact?: boolean; disabled?: boolean; onSettings: () => void }
type PickerMode = 'list' | 'custom'

function ModelMark({ model }: { model: string }) {
  const family = modelFamily(model)
  return <span className={`model-picker-model-icon model-family-${family.id}`} aria-hidden="true">{family.mark || <Cpu size={17} />}</span>
}

export default function ModelSelector({ compact = false, disabled = false, onSettings }: Props) {
  const { llm, cloudModel, setCloudModel, settings, changingModel, changeModel } = useMeta()
  const notify = useToast()
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState<PickerMode>('list')
  const [query, setQuery] = useState('')
  const [customName, setCustomName] = useState('')
  const [models, setModels] = useState<string[]>([])
  const [preview, setPreview] = useState('')
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [savedPreference, setSavedPreference] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [position, setPosition] = useState<CSSProperties>({})
  const [detailPosition, setDetailPosition] = useState<CSSProperties>({})
  const [detailSide, setDetailSide] = useState<'left' | 'right' | 'inline'>('inline')
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const detail = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const saving = useRef(false)
  const id = useId()
  const current = llm?.model || ''
  const managed = cloudModel?.active === true
  const activeEffort = !managed && llm?.configured && settings && modelDetails(current, settings.llm).effort
  const modeLabel = activeEffort === 'persistent' ? '持续推理' : activeEffort === 'ultra' ? 'Ultra' : ''
  const offers = managed ? cloudModel.offers ?? [] : []
  const titleFor = (model: string) => offers.find(offer => offer.model === model)?.label || model
  const choices = [...new Set([current, ...(managed ? offers.map(offer => offer.model) : models)].filter(Boolean))]
  const searchTerm = query.trim().toLowerCase()
  const matching = choices.filter(model => [model, titleFor(model)].some(value => value.toLowerCase().includes(searchTerm)))
  const previewModel = matching.includes(preview) ? preview : matching.includes(current) ? current : matching[0]
  const info = !managed && settings && previewModel ? modelDetails(previewModel, settings.llm) : null
  const previewOffer = offers.find(offer => offer.model === previewModel)
  const firstVisionOffer = offers.find(offer => offer.vision)
  const busy = disabled || changingModel
  let host = ''
  if (managed) host = '华为云 MaaS'
  else try { host = new URL(settings?.llm.base_url || '').hostname } catch { /* Settings not loaded. */ }

  const close = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) requestAnimationFrame(() => trigger.current?.focus())
  }
  const openPicker = () => {
    setQuery(''); setCustomName(''); setMode('list'); setPreview(current); setSaveError(''); setSavedPreference(''); setOpen(true)
  }

  useEffect(() => {
    if (!open || !llm?.configured) return
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    setLoadError('')
    setModels([])
    const load = managed
      ? api.cloudModel(true, signal).then(status => { if (!signal.aborted) setCloudModel(status) })
      : api.models().then(result => { if (!signal.aborted) setModels(result.models) })
    load.catch(error => {
      if (!signal.aborted) setLoadError(errMsg(error))
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [managed, open, refresh, llm?.configured, setCloudModel, settings?.llm.base_url, settings?.llm.api_key])

  useLayoutEffect(() => {
    if (!open) return
    const place = () => {
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const width = Math.min(388, window.innerWidth - 24)
      const left = Math.max(12, Math.min(anchor.right - width, window.innerWidth - width - 12))
      const below = window.innerHeight - anchor.bottom - 20
      const above = anchor.top - 20
      const upwards = below < 480 && above > below
      setDetailSide(left >= 346 ? 'left' : window.innerWidth - left - width >= 346 ? 'right' : 'inline')
      setPosition({ width, left,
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

  useLayoutEffect(() => {
    if (!open || !detail.current || !panel.current || detailSide === 'inline') return
    const bounds = panel.current.getBoundingClientRect()
    const row = Array.from(panel.current.querySelectorAll<HTMLElement>('[data-model]')).find(item => item.dataset.model === previewModel)
    const rowTop = row?.getBoundingClientRect().top ?? bounds.top + 110
    const height = Math.min(detail.current.offsetHeight, window.innerHeight - 24)
    setDetailPosition({ left: detailSide === 'left' ? bounds.left - 334 : bounds.right + 14,
      top: Math.max(12, Math.min(Math.max(bounds.top, rowTop), window.innerHeight - height - 12)),
      maxHeight: window.innerHeight - 24,
    })
  }, [open, position, detailSide, previewModel, mode, settings, choices.length])

  useEffect(() => {
    if (open) (search.current ?? panel.current)?.focus({ preventScroll: true })
  }, [open])

  const choose = async (model: string, effort?: ReasoningEffort) => {
    const name = model.trim()
    if (busy || (managed && loading) || saving.current || !name || !llm?.configured) return
    saving.current = true
    setSaveError('')
    setSavedPreference('')
    try {
      await changeModel(name, effort)
      if (effort !== undefined) setSavedPreference(name)
      if (panel.current && effort === undefined) close(true)
    } catch (error) {
      setSaveError(errMsg(error))
      if (!panel.current) notify(errMsg(error))
    } finally { saving.current = false }
  }

  const keyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape') { event.stopPropagation(); close(true); return }
    if ((event.target as HTMLElement).closest('[role="tablist"], .model-picker-detail')) return
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    if (event.target === search.current && ['Home', 'End'].includes(event.key)) return
    const items = Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role="option"]:not(:disabled)') ?? [])
    if (!items.length) return
    event.preventDefault()
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : event.key === 'ArrowDown' ? (index + 1) % items.length : (index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length)
    items[next]?.focus()
  }

  if (managed && !cloudModel?.signed_in) return <button type="button" className={'model-picker-trigger ' + (compact ? 'model-picker-compact' : 'pill model-pill')}
    aria-label="若境云模型与积分" title={current || '若境云模型与积分'} disabled={disabled} onClick={onSettings}>
    <Cpu size={14}/><span className="model-picker-name">若境云模型</span>
    {!compact && <b className={llm?.configured ? '' : 'off'}>{llm?.configured ? '积分' : '请登录'}</b>}
  </button>

  return <>
    <button ref={trigger} type="button" className={'model-picker-trigger ' + (compact ? 'model-picker-compact' : 'pill model-pill')}
      aria-label={`${compact ? '创作模型' : '大语言模型'}：${current || '未配置'}${modeLabel ? ' · ' + modeLabel : ''}`} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined}
      disabled={busy || !settings} title="选择大语言模型" onClick={() => open ? close() : openPicker()}
      onKeyDown={event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); openPicker() }
        if (event.key === 'Escape') close()
      }}>
      {changingModel ? <LoaderCircle size={14} className="spin" /> : <Cpu size={14} />}
      <span className="model-picker-name">{titleFor(current) || '选择模型'}</span>
      {modeLabel ? <b>{modeLabel}</b> : !compact && <b className={llm?.configured ? '' : 'off'}>{managed ? '云模型' : llm?.configured ? '已配置' : '未配置'}</b>}
      <ChevronDown size={13} className={open ? 'model-picker-chevron open' : 'model-picker-chevron'} />
    </button>
    {open && createPortal(
      <div ref={panel} id={id} className="model-picker-panel" role="dialog" aria-label="选择大语言模型" tabIndex={-1} style={position} onKeyDown={keyboard}>
        <div className={'model-picker-status' + (llm?.configured ? ' configured' : '')}>
          {llm?.configured ? <Check size={15} /> : <Cpu size={15} />}
          <strong>{managed ? '若境云模型' : llm?.configured ? '模型服务已配置' : '尚未配置模型服务'}</strong>
          <small title={host}>{host}</small>
          <button type="button" className="icon-button tiny" aria-label="关闭模型选择" onClick={() => close(true)}><X size={15} /></button>
        </div>
        {llm?.configured ? <>
          {!managed && <div className="model-picker-tabs" role="tablist" aria-label="模型来源" onKeyDown={event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
            event.preventDefault(); event.stopPropagation()
            const next = event.key === 'Home' ? 'list' : event.key === 'End' ? 'custom' : mode === 'list' ? 'custom' : 'list'
            setMode(next)
            document.getElementById(`${id}-tab-${next}`)?.focus()
          }}>
            {([['list', '可用模型'], ['custom', '自定义']] as const).map(([value, label]) => <button key={value} id={`${id}-tab-${value}`} type="button" role="tab" aria-selected={mode === value} aria-controls={`${id}-content-${value}`} tabIndex={mode === value ? 0 : -1} onClick={() => setMode(value)}>{label}</button>)}
          </div>}
          <div className="model-picker-content" id={`${id}-content-${mode}`} role={managed ? undefined : 'tabpanel'} aria-labelledby={managed ? undefined : `${id}-tab-${mode}`}>
            {managed || mode === 'list' ? <>
              <label className="model-picker-search">
                <Search size={15} />
                <input ref={search} aria-label="搜索服务模型" placeholder="搜索模型…" maxLength={200} value={query} disabled={busy} onChange={event => setQuery(event.target.value)} onKeyDown={event => {
                  if (event.nativeEvent.isComposing || event.key !== 'Enter') return
                  event.preventDefault(); event.stopPropagation()
                  const exact = matching.find(model => model.toLowerCase() === searchTerm || titleFor(model).toLowerCase() === searchTerm)
                  if (exact || matching.length === 1) void choose(exact || matching[0])
                }} />
                <button type="button" className="model-picker-refresh" aria-label="刷新模型列表" title="刷新模型列表" disabled={loading || busy} onClick={() => setRefresh(value => value + 1)}><RefreshCw size={14} className={loading ? 'spin' : ''} /></button>
              </label>
              <div className="model-picker-list" role="listbox" aria-label="服务模型" aria-busy={loading || changingModel}>
                {matching.map(model => {
                  const price = !managed && settings && modelDetails(model, settings.llm).price
                  const offer = offers.find(item => item.model === model)
                  return <button type="button" role="option" aria-selected={model === current} aria-describedby={model === previewModel ? `${id}-detail-title` : undefined}
                    key={model} data-model={model} disabled={busy || (managed && loading)} title={model} className={model === previewModel ? 'previewed' : ''}
                    onPointerEnter={event => { if (event.pointerType !== 'touch') setPreview(model) }} onFocus={() => setPreview(model)} onClick={() => void choose(model)}>
                    <ModelMark model={model}/><span className="model-picker-model-name">{titleFor(model)}</span>
                    {model === current && <small className="model-picker-current">当前</small>}
                    {price && <small className="model-picker-rate" title="已配置输入 / 输出单价，每百万 Token">{formatModelPrice(price.input, price.currency)} / {formatModelPrice(price.output, price.currency)}</small>}
                    {offer && <small className="model-picker-rate">{offer.vision ? '支持图片' : '仅文本'}</small>}
                    {model === current ? <Check size={15} /> : <ChevronRight size={13} className="model-picker-row-arrow" />}
                  </button>
                })}
              </div>
              {loading && <p className="model-picker-note" role="status"><LoaderCircle size={13} className="spin" />正在获取服务模型…</p>}
              {!loading && loadError && <div className="model-picker-notice" role="status"><p>{loadError}</p><button type="button" disabled={busy} onClick={() => setRefresh(value => value + 1)}><RefreshCw size={12} />重试</button></div>}
              {!managed && !loading && !loadError && !models.length && <p className="model-picker-note">服务未返回模型，可在「自定义」中输入名称。</p>}
              {!loading && searchTerm && !matching.length && <div className="model-picker-no-results"><Search size={20}/><strong>没有找到匹配的模型</strong>{!managed && <><p>已知模型 ID？可以直接手动添加。</p><button type="button" onClick={() => { setCustomName(query.trim()); setMode('custom') }}>使用自定义模型<ChevronRight size={13}/></button></>}</div>}
              {!managed && <p className="model-picker-hint">选择后立即保存 · 主模型需支持工具调用</p>}
            </> : <div className="model-picker-custom-pane">
              <label htmlFor={`${id}-custom`} className="model-picker-field-label">模型名称</label>
              <label className="model-picker-search"><Cpu size={15}/><input id={`${id}-custom`} ref={search} aria-label="输入自定义模型名称" placeholder="输入服务支持的模型 ID" maxLength={200} value={customName} disabled={busy} onChange={event => setCustomName(event.target.value)} onKeyDown={event => {
                if (event.nativeEvent.isComposing || event.key !== 'Enter') return
                event.preventDefault(); event.stopPropagation(); void choose(customName)
              }}/></label>
              <p>使用当前服务地址和密钥，模型名称需与服务商提供的 ID 一致。</p>
              <button type="button" className="model-picker-apply" disabled={!customName.trim() || busy} onClick={() => void choose(customName)}><Check size={15}/>使用此模型</button>
            </div>}
          </div>
          {previewOffer && <div ref={detail} className={`model-picker-detail ${detailSide === 'inline' ? 'inline' : 'floating'}`} style={detailSide === 'inline' ? undefined : detailPosition} aria-label="云模型详情">
            <div className="model-picker-detail-heading"><ModelMark model={previewOffer.model}/><div><strong id={`${id}-detail-title`}>{titleFor(previewOffer.model)}</strong><small>{previewOffer.model}</small></div></div>
            <div className="model-picker-capabilities"><span>支持工具调用</span><span>{previewOffer.vision ? '支持图片输入' : '仅文本输入'}</span></div>
            <div className="model-picker-pricing"><span>积分单价<small>每千 Token</small></span><dl>
              <div><dt>输入</dt><dd>{previewOffer.input_points_per_1k.toLocaleString('zh-CN')}</dd></div>
              <div><dt>缓存命中</dt><dd>{previewOffer.cached_points_per_1k.toLocaleString('zh-CN')}</dd></div>
              <div><dt>输出</dt><dd>{previewOffer.output_points_per_1k.toLocaleString('zh-CN')}</dd></div>
            </dl></div>
            {!previewOffer.vision && firstVisionOffer && <p className="model-picker-detail-note">含图请求使用 {titleFor(firstVisionOffer.model)} 及其积分单价。</p>}
          </div>}
          {mode === 'list' && info && previewModel && settings && <div ref={detail} className={`model-picker-detail ${detailSide === 'inline' ? 'inline' : 'floating'}`} style={detailSide === 'inline' ? undefined : detailPosition} aria-label="模型详情">
            <div className="model-picker-detail-heading"><ModelMark model={previewModel}/><div><strong id={`${id}-detail-title`}>{previewModel}</strong><small>{info.family.name}</small></div></div>
            <p className="model-picker-description">{previewModel === current ? '当前创作主模型。' : '选择后将作为创作主模型。'}已单独指定模型的专家沿用各自设置。</p>
            {info.limit && <div className="model-picker-capabilities" aria-label="已配置的模型能力">
              <span>上下文 {info.limit.context_window.toLocaleString()} tokens</span><span>最大输出 {info.limit.max_output.toLocaleString()} tokens</span>
              {info.limit.tools != null && <span className={info.limit.tools ? '' : 'unsupported'}>{info.limit.tools ? '支持工具调用' : '不支持工具调用'}</span>}
              {info.limit.vision != null && <span>{info.limit.vision ? '支持图片输入' : '仅文本输入'}</span>}
            </div>}
            {info.price && <div className="model-picker-pricing"><span>已配置单价<small>每百万 Token · {info.price.currency}</small></span><dl><div><dt>输入</dt><dd>{formatModelPrice(info.price.input, info.price.currency)}</dd></div><div><dt>输出</dt><dd>{formatModelPrice(info.price.output, info.price.currency)}</dd></div>{info.price.cache_read != null && <div><dt>缓存命中</dt><dd>{formatModelPrice(info.price.cache_read, info.price.currency)}</dd></div>}{info.price.cache_write != null && <div><dt>缓存写入</dt><dd>{formatModelPrice(info.price.cache_write, info.price.currency)}</dd></div>}</dl></div>}
            {info.reasoning ? <div className="model-picker-reasoning">
              <span>思考强度<Info size={13} aria-label="全局思考偏好，选择强度同时应用此模型"/>{savedPreference === previewModel && <small className="model-picker-saved" role="status">已保存</small>}</span>
              <div className="model-picker-efforts" role="group" aria-label="思考强度">
                {info.efforts.map(option => <button key={option.value} type="button" aria-pressed={previewModel === current && info.effort === option.value}
                  disabled={busy} onClick={() => void choose(previewModel, option.value)}>
                  {option.value === 'persistent' && <InfinityIcon aria-hidden="true" size={14}/>}{option.label}
                </button>)}
              </div>
              {info.reasoningHint && <small>{info.reasoningHint}</small>}
              <small>选择强度将应用此模型，并保存为全局思考偏好。</small>
            </div> : <p className="model-picker-detail-note">{info.reasoningHint || (info.limit?.reasoning === false ? '已配置为不支持思考强度调节。' : '当前接口暂未接入思考强度调节。')}</p>}
            {!info.limit && !info.price && <p className="model-picker-detail-note">可在模型管理中补充能力与单价。</p>}
          </div>}
        </> : <div className="model-picker-empty"><Cpu size={26}/><strong>先连接一个模型服务</strong><p>配置服务地址和 API Key 后，即可在这里选择模型。</p></div>}
        {saveError && <p className="model-picker-error" role="alert">{saveError}</p>}
        {changingModel && <p className="model-picker-note" role="status"><LoaderCircle size={13} className="spin"/>正在保存模型…</p>}
        <button type="button" className="model-picker-settings" disabled={busy} onClick={() => { close(); onSettings() }}><Settings2 size={16}/>{managed ? '积分与充值' : '模型管理'}<span>{managed ? '余额、扣费与订单' : '连接、能力与单价'}</span><ChevronRight size={14}/></button>
      </div>, document.body,
    )}
  </>
}
