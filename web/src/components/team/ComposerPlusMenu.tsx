import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronRight, Plus, Search, X, type LucideIcon } from 'lucide-react'
import './composer-plus.css'

export type PlusOption = { id: string; label: string; description?: string; icon?: LucideIcon; badge?: string; checked?: boolean; disabled?: boolean; onSelect: () => void }
export type PlusAction = { label: string; icon: LucideIcon; onClick: () => void; disabled?: boolean }
export type PlusEntry =
  | { kind: 'submenu'; id: string; label: string; icon: LucideIcon; value?: string; searchPlaceholder?: string; groups: { title?: string; options: PlusOption[] }[]; note?: string; warning?: boolean; actions?: PlusAction[] }
  | { kind: 'toggle'; id: string; label: string; description?: string; icon: LucideIcon; checked: boolean; disabled?: boolean; onChange: (next: boolean) => void }
  | { kind: 'action'; id: string; label: string; description?: string; icon: LucideIcon; disabled?: boolean; onClick: () => void }
  | { kind: 'divider'; id: string }

const ITEMS = '[role^="menuitem"]:not(:disabled)'
const FLYOUT_WIDTH = 320

const moveFocus = (root: HTMLElement | null, key: string) => {
  const items = Array.from(root?.querySelectorAll<HTMLElement>(ITEMS) ?? [])
  if (!items.length) return
  const index = items.indexOf(document.activeElement as HTMLElement)
  const next = key === 'Home' ? 0 : key === 'End' ? items.length - 1
    : key === 'ArrowDown' ? (index + 1) % items.length : index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length
  items[next]?.focus()
}

/** 输入框左下角的「+」菜单：上传附件，二级面板选择文件/产物/技能/专家，开关切换计划与目标模式。 */
export default function ComposerPlusMenu({ entries, disabled, onOpen, label = '技能、专家与运行模式' }: { entries: PlusEntry[]; disabled?: boolean; onOpen?: () => void; label?: string }) {
  const [open, setOpen] = useState(false)
  const [sub, setSub] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [position, setPosition] = useState<CSSProperties>({})
  const [flip, setFlip] = useState(false)
  const [flyoutTop, setFlyoutTop] = useState<number>()
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const flyout = useRef<HTMLDivElement>(null)
  const focusSub = useRef(false)

  const close = (restoreFocus = false) => {
    setOpen(false)
    setSub(null)
    if (restoreFocus) trigger.current?.focus({ preventScroll: true })
  }
  const focusFlyout = () => {
    const target = flyout.current?.querySelector<HTMLElement>('input') ?? flyout.current?.querySelector<HTMLElement>(ITEMS)
    target?.focus({ preventScroll: true })
  }
  const openSub = (id: string | null, focus = false) => {
    if (focus && id === sub) {
      focusFlyout()
      return
    }
    focusSub.current = focus
    setQuery('')
    setSub(id)
  }

  useEffect(() => { if (disabled) close() }, [disabled])
  useEffect(() => { if (open) onOpen?.() }, [open])

  useLayoutEffect(() => {
    if (!open) return
    // 优先在按钮下方展开；下方放不下才翻到上方；两侧都放不下时贴视口底部，顶部至少留 12px
    const place = () => {
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const height = panel.current?.offsetHeight ?? 0
      const below = anchor.bottom + 8
      const above = anchor.top - 8 - height
      const top = below + height <= window.innerHeight - 12 ? below
        : above >= 12 ? above
        : Math.max(12, window.innerHeight - 12 - height)
      const left = Math.max(12, Math.min(anchor.left, window.innerWidth - 260 - 12))
      setFlip(left + 260 + FLYOUT_WIDTH + 20 > window.innerWidth)
      setPosition({ left, top })
    }
    place()
    // 条目变化（如附件列表刷新）会改变菜单高度，需要重新定位
    const resize = new ResizeObserver(place)
    if (panel.current) resize.observe(panel.current)
    const composer = trigger.current?.closest('.hero-composer')
    if (composer) resize.observe(composer)
    const outside = (event: PointerEvent | FocusEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !trigger.current?.contains(target)) close()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      resize.disconnect()
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open])

  useEffect(() => {
    if (open && !sub) panel.current?.querySelector<HTMLElement>(ITEMS)?.focus({ preventScroll: true })
  }, [open])

  // 二级面板默认与条目顶边对齐向下展开；超出视口底部时整体上移，但顶部至少留 12px 边距
  useLayoutEffect(() => {
    if (!sub) return
    const fit = () => {
      const box = flyout.current
      const anchor = box?.parentElement?.getBoundingClientRect()
      if (!box || !anchor) return
      const top = Math.max(12, Math.min(anchor.top - 6, window.innerHeight - 12 - box.offsetHeight))
      setFlyoutTop(top - anchor.top)
    }
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [sub, position])

  useEffect(() => {
    if (sub && focusSub.current) focusFlyout()
  }, [sub])

  const rootKeys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return }
    if (event.key === 'Tab') { close(true); return }
    if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) { event.preventDefault(); moveFocus(panel.current?.querySelector('.plus-menu-root') as HTMLElement, event.key) }
  }

  const subKeys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    event.stopPropagation()
    const back = () => panel.current?.querySelector<HTMLElement>(`[data-plus-sub="${sub}"]`)?.focus()
    if (event.key === 'Escape' || (event.key === 'ArrowLeft' && !(event.target instanceof HTMLInputElement))) { event.preventDefault(); setSub(null); back(); return }
    if (event.key === 'Tab') { close(true); return }
    if (['ArrowDown', 'ArrowUp'].includes(event.key) || (['Home', 'End'].includes(event.key) && !(event.target instanceof HTMLInputElement))) { event.preventDefault(); moveFocus(flyout.current, event.key) }
  }

  return <>
    <button ref={trigger} type="button" className={'plus-trigger' + (open ? ' open' : '')} aria-label={`更多：${label}`} title={label}
      aria-haspopup="menu" aria-expanded={open} disabled={disabled}
      onClick={() => (open ? close() : setOpen(true))}
      onKeyDown={event => { if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); setOpen(true) } }}>
      <Plus size={17}/>
    </button>
    {open && createPortal(<div ref={panel} className={'plus-menu' + (flip ? ' flip' : '')} style={position} onKeyDown={rootKeys}>
      <div className="plus-menu-root" role="menu" aria-label="技能、专家与运行模式">
        {entries.map(entry => {
          if (entry.kind === 'divider') return <div key={entry.id} className="plus-menu-divider" role="separator"/>
          if (entry.kind === 'action') return <button key={entry.id} type="button" role="menuitem" disabled={entry.disabled} tabIndex={-1}
            className="plus-menu-item" title={entry.description} onMouseEnter={() => openSub(null)} onClick={() => { close(true); entry.onClick() }}>
            <entry.icon size={16}/><span className="plus-menu-label"><strong>{entry.label}</strong>{entry.description && <small>{entry.description}</small>}</span>
          </button>
          if (entry.kind === 'toggle') return <button key={entry.id} type="button" role="menuitemcheckbox" aria-checked={entry.checked} disabled={entry.disabled} tabIndex={-1}
            className="plus-menu-item" title={entry.description} onMouseEnter={() => openSub(null)} onClick={() => entry.onChange(!entry.checked)}>
            <entry.icon size={16}/><span className="plus-menu-label"><strong>{entry.label}</strong>{entry.description && <small>{entry.description}</small>}</span>
            <span className={'plus-switch' + (entry.checked ? ' on' : '')} aria-hidden="true"><i/></span>
          </button>
          const active = sub === entry.id
          const term = active ? query.trim().toLocaleLowerCase() : ''
          const groups = entry.groups.map(group => ({ ...group, options: group.options.filter(option => !term || `${option.label} ${option.description ?? ''}`.toLocaleLowerCase().includes(term)) })).filter(group => group.options.length)
          return <div key={entry.id} className="plus-menu-anchor" onMouseEnter={() => !active && openSub(entry.id)}>
            <button type="button" role="menuitem" aria-haspopup="menu" aria-expanded={active} tabIndex={-1} data-plus-sub={entry.id}
              className={'plus-menu-item' + (active ? ' active' : '')} onClick={() => openSub(entry.id, true)}
              onKeyDown={event => { if (event.key === 'ArrowRight' || event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openSub(entry.id, true) } }}>
              <entry.icon size={16}/><span className="plus-menu-label"><strong>{entry.label}</strong></span>
              {entry.value && <span className="plus-menu-value">{entry.value}</span>}
              <ChevronRight size={15} className="plus-menu-chevron"/>
            </button>
            {active && <div ref={flyout} className="plus-flyout" style={{ top: flyoutTop }} role="menu" aria-label={entry.label} onKeyDown={subKeys}>
              {entry.searchPlaceholder && <label className="plus-flyout-search"><Search size={14}/><input aria-label={entry.searchPlaceholder} placeholder={entry.searchPlaceholder} value={query} onChange={e => setQuery(e.target.value)}/></label>}
              <div className="plus-flyout-options">
                {groups.map((group, i) => <div key={group.title ?? i} role="group" aria-label={group.title}>
                  {group.title && <div className="plus-flyout-group">{group.title}</div>}
                  {group.options.map(option => {
                    const Icon = option.icon ?? entry.icon
                    return <button key={option.id} type="button" role="menuitemradio" aria-checked={!!option.checked} disabled={option.disabled} tabIndex={-1}
                      className="plus-flyout-option" title={option.description} onClick={() => { close(true); option.onSelect() }}>
                      <span className="plus-flyout-icon"><Icon size={15}/></span>
                      <span className="plus-menu-label"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>
                      {option.badge && <span className="plus-flyout-badge">{option.badge}</span>}
                      <span className="plus-flyout-check">{option.checked && <Check size={14}/>}</span>
                    </button>
                  })}
                </div>)}
                {!groups.length && !entry.note && <p className="plus-flyout-note">{query ? `没有匹配“${query}”的选项` : '暂无可选项'}</p>}
              </div>
              {entry.note && <p className={'plus-flyout-note' + (entry.warning ? ' warning' : '')} role={entry.warning ? 'alert' : 'status'}>{entry.note}</p>}
              {!!entry.actions?.length && <div className="plus-flyout-actions">{entry.actions.map(action => <button key={action.label} type="button" role="menuitem" tabIndex={-1} disabled={action.disabled}
                onClick={() => { close(true); action.onClick() }}><action.icon size={14}/>{action.label}</button>)}</div>}
            </div>}
          </div>
        })}
      </div>
    </div>, document.body)}
  </>
}

/** 输入框中已选的专家团、单个专家与运行模式，点 × 恢复默认。 */
export function ComposerChip({ icon: Icon, label, kind, warning, disabled, onRemove }: { icon: LucideIcon; label: string; kind?: string; warning?: boolean; disabled?: boolean; onRemove: () => void }) {
  return <span className={'composer-chip' + (warning ? ' warning' : '')}>
    <Icon size={13}/>{kind && <span className="composer-chip-kind">{kind}</span>}<span className="composer-chip-label">{label}</span>
    <button type="button" disabled={disabled} aria-label={`移除 ${label}`} onClick={onRemove}><X size={11}/></button>
  </span>
}
