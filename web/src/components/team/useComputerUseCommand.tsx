import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import { Box, Check, ChevronDown, MonitorCog, Plug, RefreshCw, Settings2, Sparkles, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { computerUseRoute, serverTarget, type ComputerUseCatalog } from '../../computer-use'
import { changeComputerUseApp, computerUseQuery, computerUseRequest } from '../../intent'
import { workspaceHref } from '../../workspace-routes'
import type { AgentRuntime, PermissionMode } from '../../types'
import type { PlusEntry, PlusOption } from './ComposerPlusMenu'
import './computer-use.css'

type Options = { permissionMode: PermissionMode; runtime: AgentRuntime; disabled: boolean; onConfigure: () => void }

function ConnectionCheck({ serverId, disabled }: { serverId?: string; disabled: boolean }) {
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState('')
  const [failed, setFailed] = useState(false)
  const check = async () => {
    setChecking(true)
    setFailed(false)
    setResult('')
    try {
      if (serverId) {
        const { tools, truncated } = await api.testMcp(serverId)
        const names = tools.slice(0, 5).map(tool => tool.name).join('、')
        setResult(names ? `发现 ${tools.length}${truncated ? '+' : ''} 个工具：${names}${tools.length > 5 || truncated ? '…' : ''}`
          : '连接成功，服务没有返回可用工具。')
      } else {
        setResult((await api.testBlenderRt()).summary)
      }
    } catch (reason) {
      setFailed(true)
      setResult(`检测失败：${errMsg(reason)}`)
    } finally {
      setChecking(false)
    }
  }
  return <>
    <button type="button" className="text-button" onClick={check} disabled={disabled || checking}
      title={serverId ? '连接 MCP 服务并读取工具目录，不执行应用任务' : '只检测 Blender 实时通道，不启动窗口'}>
      {checking ? '检测中…' : '检测连接'}
    </button>
    {result && <small role="status" className={'computer-check' + (failed ? ' warning' : '')}>{result}</small>}
  </>
}

export function useComputerUseCommand(
  prompt: string,
  change: (value: string) => void,
  input: RefObject<HTMLTextAreaElement | null>,
  options: Options,
) {
  const request = computerUseRequest(prompt)
  const active = request !== null
  const app = request?.app ?? ''
  const fullAccess = options.permissionMode === 'full'
  const [catalog, setCatalog] = useState<ComputerUseCatalog | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const version = useRef(0)
  const listId = useId()
  const [picker, setPicker] = useState<{ index: number; query: string } | null>(null)
  const interested = active || picker !== null

  const refresh = useCallback(() => {
    const current = ++version.current
    setError('')
    setLoading(true)
    api.computerUseCatalog().then(result => {
      if (current === version.current) setCatalog(result)
    }).catch(reason => {
      if (current !== version.current) return
      setCatalog(null)
      setError(errMsg(reason))
    }).finally(() => {
      if (current === version.current) setLoading(false)
    })
  }, [])

  useEffect(() => {
    if (!interested) return
    refresh()
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [interested, refresh])

  const servers = catalog?.servers ?? []
  const route = catalog && computerUseRoute(catalog, app, fullAccess)
  const isBlender = route?.kind === 'blender'
  const unsupported = !isBlender && (options.runtime === 'jiuwenswarm' || options.runtime === 'deepseek_harness')
  const blocked = active ? loading || !route || unsupported || !!request.invalidApp || !request.task
    || route.kind === 'missing' || route.kind === 'unavailable' || route.kind === 'ambiguous'
    : computerUseQuery(prompt) !== null
  const label = route?.kind === 'mcp' ? route.server.name : app || '自动选择'

  const apply = (target: string | null) => {
    const next = changeComputerUseApp(prompt, target)
    if (options.disabled || next.length > 8000) return
    change(next)
    input.current?.focus()
    setPicker(null)
  }
  const choice = (target: string, option: Omit<PlusOption, 'onSelect'>): PlusOption => ({
    ...option, disabled: options.disabled || changeComputerUseApp(prompt, target).length > 8000,
    onSelect: () => apply(target),
  })
  const automatic = choice('', {
    id: 'computer-use-auto', label: '自动选择应用', icon: Sparkles,
    description: '根据任务选择本轮可用的应用工具', checked: active && !app && !request.invalidApp,
  })
  const blender = choice('Blender', {
    id: 'computer-use-blender', label: 'Blender', icon: Box,
    description: '在可见窗口中建模，实时通道关闭时可使用 Blender MCP',
    badge: catalog?.blender_enabled ? '实时通道' : undefined, checked: active && isBlender,
  })
  const connections = servers.map(server => {
    const target = serverTarget(server, servers)
    return choice(target, {
      id: `computer-use-mcp-${server.id}`, label: server.name, icon: Plug, badge: 'MCP',
      description: target === server.name ? server.description : `${server.id} · ${server.description}`,
      checked: active && route?.kind === 'mcp' && route.server.id === server.id,
    })
  })
  const submenu: PlusEntry = {
    kind: 'submenu', id: 'computer-use', label: '@Computer use', icon: MonitorCog,
    value: active ? label : undefined, searchPlaceholder: '搜索应用或 MCP 服务…',
    groups: [{ title: '选择应用', options: [automatic, blender] }, { title: '已启用的连接', options: connections }],
    note: error ? `读取应用工具失败：${error}` : loading ? '正在读取应用工具…'
      : !servers.length && !catalog?.blender_enabled && !fullAccess ? '请先在「我的扩展」启用 MCP 服务或 Blender 实时通道。' : undefined,
    warning: !!error,
    actions: [
      ...(error ? [{ label: '重新加载应用', icon: RefreshCw, onClick: refresh }] : []),
      { label: '配置应用工具与扩展', icon: Settings2, onClick: options.onConfigure },
    ],
  }

  const suggest = (value: string) => {
    const query = computerUseQuery(value)
    setPicker(query === null ? null : { query, index: 0 })
  }
  const query = picker?.query ?? ''
  const choices = !picker || options.disabled ? [] : [automatic, blender, ...connections].filter(option =>
    !option.disabled && (!query || `${option.label} ${option.description} ${option.id}`.toLowerCase().includes(query)))
  const index = Math.min(picker?.index ?? 0, choices.length - 1)
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    if (!picker || event.nativeEvent.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return false
    if (event.key === 'Escape') setPicker(null)
    else if (!choices.length) return false
    else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const next = (index + (event.key === 'ArrowDown' ? 1 : -1) + choices.length) % choices.length
      setPicker({ ...picker, index: next })
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' })
    } else if (event.key === 'Enter' || event.key === 'Tab') choices[index].onSelect()
    else return false
    event.preventDefault()
    return true
  }
  const suggestions = choices.length > 0 && <div id={listId} role="listbox" aria-label="选择操作应用" className="computer-options">
    {choices.map((option, position) => {
      const Icon = option.icon ?? MonitorCog
      return <button key={option.id} type="button" role="option" id={`${listId}-${position}`} aria-selected={position === index}
        tabIndex={-1} onMouseDown={event => event.preventDefault()} onClick={option.onSelect} title={option.description}>
        <Icon size={15}/><strong>{!active && option === automatic ? '@Computer use' : option.label}</strong>
        <small>{!active && option === automatic ? option.label : option.description}</small>
        {option.badge && <span>{option.badge}</span>}{option.checked && <Check size={14}/>}
      </button>
    })}
  </div>

  const message = request?.invalidApp ? '请补全 [应用名]，或从列表选择应用。'
    : error ? `读取应用工具失败：${error}`
    : loading || !route ? '正在检查已启用的应用工具…'
    : unsupported ? '当前运行时不接入应用工具，请选若境 Agent、Codex CLI 或 Claude Code CLI。'
    : route.kind === 'ambiguous' ? `匹配到 ${route.matches.length} 个 MCP 服务，请切换到具体连接。`
    : route.kind === 'unavailable' ? '指定的 MCP 连接已停用或不存在，请重新选择。'
    : route.kind === 'missing' ? app.toLowerCase() === 'blender' ? '请先启用 Blender 实时通道或 Blender MCP。'
      : app ? '未找到匹配的 MCP 服务。' : '请启用应用 MCP 服务或 Blender 实时通道。'
    : !request?.task ? '请填写要执行的任务。'
    : isBlender ? '发送后将打开或连接 Blender 窗口，由 3D 建模师制作。'
    : route.kind === 'host' ? '没有匹配的 MCP，使用完全访问下的本机文件和终端工具。'
    : `${route.kind === 'mcp' ? `MCP · ${route.server.id}` : '本轮自动选择应用'}${fullAccess ? ' · 含本机完全访问' : ''}，按当前权限审批，不更改共享设置。`
  const feedback = active && <div className="computer-feedback">
    <div className="computer-target">
      <button type="button" disabled={options.disabled} aria-label={`切换操作应用：${label}`} title={label}
        onMouseDown={event => event.preventDefault()} onClick={() => {
          input.current?.focus()
          setPicker(picker ? null : { query: '', index: 0 })
        }}><MonitorCog size={14}/><span>{label}</span><ChevronDown size={13}/></button>
      <button type="button" disabled={options.disabled} aria-label="退出应用操作，保留任务正文" onClick={() => apply(null)}><X size={13}/></button>
    </div>
    <span role="status" className={blocked && !loading && request.task ? 'warning' : ''}>{message}</span>
    {error && <button type="button" className="text-button" onClick={refresh}>重试</button>}
    {!loading && !unsupported && (route?.kind === 'mcp' || route?.kind === 'blender') &&
      <ConnectionCheck key={route.kind === 'mcp' ? `mcp:${route.server.id}` : 'blender'}
        serverId={route.kind === 'mcp' ? route.server.id : undefined} disabled={options.disabled}/>}
    {route?.kind === 'missing' && !request.invalidApp && <a className="text-button" href={workspaceHref({ kind: 'extensions',
      section: app.toLowerCase() === 'blender' ? 'builtins' : 'connections' })}>配置应用工具</a>}
  </div>
  return {
    active, isBlender, blocked, entries: [submenu], refresh, feedback, suggestions, suggest, onKeyDown,
    inputProps: {
      onFocus: () => suggest(prompt), onBlur: () => setPicker(null),
      'aria-controls': choices.length ? listId : undefined,
      'aria-activedescendant': choices.length ? `${listId}-${index}` : undefined,
    },
  }
}
