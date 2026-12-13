import { useState } from 'react'
import { AlertTriangle, CheckCircle2, LoaderCircle, Plug, Plus, Search, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { capabilityCatalog, capabilitySpec, isMcpCapability, missingRecommendedRoles, normalizeCapabilityId } from '../../capabilities'
import type { CapabilityCatalogItem, ExternalCapabilityId, SkillCapability } from '../../types'
import './capability-bindings.css'

interface RoleSummary {
  id: string
  name: string
}

interface McpDiscoveryState {
  loading?: boolean
  error?: string
  tools?: { name: string; description?: string }[]
}

function McpCustomInput({
  existingIds,
  onAdd,
  disabled,
}: {
  existingIds: Set<string>
  onAdd: (id: ExternalCapabilityId) => void
  disabled?: boolean
}) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const submit = () => {
    const normalized = normalizeCapabilityId(text)
    if (!normalized || !isMcpCapability(normalized)) {
      setError('格式须为 mcp:服务ID 或 mcp:服务ID/工具名（仅限字母、数字、._-）')
      return
    }
    if (existingIds.has(normalized)) {
      setError('该 MCP 能力已添加')
      return
    }
    setError('')
    setText('')
    onAdd(normalized)
  }
  return <div className="capability-custom-mcp">
    <div className="capability-custom-mcp-row">
      <input
        disabled={disabled}
        maxLength={180}
        value={text}
        placeholder="手动绑定 MCP：如 mcp:suno-api 或 mcp:suno-api/generate_song"
        aria-label="手动输入 MCP 能力标识"
        onChange={event => { setText(event.target.value); if (error) setError('') }}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); submit() } }}
      />
      <button type="button" className="btn small" disabled={disabled || !text.trim()} onClick={submit}>
        <Plus size={13}/>添加 MCP
      </button>
    </div>
    {error && <small className="capability-inline-error">{error}</small>}
  </div>
}

interface SkillCapabilityPickerProps {
  value: SkillCapability[]
  onChange: (next: SkillCapability[]) => void
  catalog?: CapabilityCatalogItem[] | null
  selectedRoles: string[]
  availableRoles: RoleSummary[]
  onAddRoles?: (roleIds: string[]) => void
  disabled?: boolean
}

export function SkillCapabilityPicker({
  value,
  onChange,
  catalog,
  selectedRoles,
  availableRoles,
  onAddRoles,
  disabled,
}: SkillCapabilityPickerProps) {
  const [discovery, setDiscovery] = useState<Record<string, McpDiscoveryState>>({})
  const items = capabilityCatalog(catalog)
  const builtins = items.filter(item => item.source !== 'mcp' && !isMcpCapability(item.id))
  const mcpServers = items.filter(item => item.source === 'mcp' || isMcpCapability(item.id))
  const knownIds = new Set<string>(items.map(item => item.id))
  const customEntries = value.filter(entry => !knownIds.has(entry.id))
  const selectedById = new Map(value.map(entry => [entry.id, entry]))
  const roleLabel = (id: string) => availableRoles.find(role => role.id === id)?.name ?? id
  const missingRoles = selectedRoles.length > 0
    ? missingRecommendedRoles(value.map(entry => entry.id), selectedRoles, availableRoles.map(r => r.id), catalog)
    : []

  const toggleId = (id: ExternalCapabilityId, checked: boolean) => {
    if (checked) {
      if (selectedById.has(id)) return
      onChange([...value, { id, required: false, fallback: capabilitySpec(id, catalog).fallback }])
    } else {
      onChange(value.filter(entry => entry.id !== id))
    }
  }
  const update = (id: ExternalCapabilityId, patch: Partial<SkillCapability>) => {
    onChange(value.map(entry => entry.id === id ? { ...entry, ...patch } : entry))
  }
  const probeTools = async (serverId: string) => {
    setDiscovery(prev => ({ ...prev, [serverId]: { loading: true } }))
    try {
      const result = await api.testMcp(serverId)
      setDiscovery(prev => ({ ...prev, [serverId]: { tools: result.tools } }))
    } catch (failure) {
      setDiscovery(prev => ({ ...prev, [serverId]: { error: errMsg(failure) } }))
    }
  }

  const renderEntryCard = (spec: CapabilityCatalogItem, entry: SkillCapability | undefined, removable = false) => {
    const serverId = spec.server_id
    const probe = serverId ? discovery[serverId] : undefined
    return <div key={spec.id} className={`capability-binding-item${entry ? ' is-selected' : ''}`}>
      <div className="capability-binding-head-row">
        <label className="capability-binding-head">
          <input type="checkbox" disabled={disabled} checked={!!entry}
            onChange={event => toggleId(spec.id, event.target.checked)}/>
          <span className="capability-binding-title">
            <strong>{spec.label}</strong>
            <small>{spec.roles.length ? spec.roles.map(roleLabel).join(' / ') : '全部专家'} · {spec.tools.slice(0, 2).join(', ') || spec.id}</small>
          </span>
          {catalog && <span className={`capability-state-pill ${spec.configured ? 'ok' : 'idle'}`}>
            {spec.configured ? (spec.source === 'mcp' ? '已启用' : '已配置') : (spec.source === 'mcp' ? '未启用' : '未配置')}
          </span>}
        </label>
        {serverId && spec.configured && <button type="button" className="btn small capability-probe-btn"
          disabled={disabled || probe?.loading} title="连接此 MCP 探测可选工具"
          onClick={() => void probeTools(serverId)}>
          {probe?.loading ? <LoaderCircle size={12} className="spin"/> : <Search size={12}/>}工具
        </button>}
        {removable && <button type="button" className="btn small capability-probe-btn" disabled={disabled}
          aria-label={`移除 ${spec.label}`} onClick={() => toggleId(spec.id, false)}><X size={12}/></button>}
      </div>
      {probe?.error && <small className="capability-inline-error">{probe.error}</small>}
      {probe?.tools && probe.tools.length > 0 && <div className="capability-mcp-tools">
        {probe.tools.slice(0, 12).map(tool => {
          const toolCap = `mcp:${serverId}/${tool.name}` as ExternalCapabilityId
          const active = selectedById.has(toolCap)
          return <button key={tool.name} type="button" disabled={disabled}
            className={`capability-tool-chip${active ? ' is-active' : ''}`}
            title={tool.description || toolCap}
            onClick={() => toggleId(toolCap, !active)}>
            {active ? <CheckCircle2 size={11}/> : <Plus size={11}/>}{tool.name}
          </button>
        })}
      </div>}
      {entry && <div className="capability-binding-detail">
        <div className="capability-binding-controls">
          <label className="capability-required-toggle">
            <input type="checkbox" disabled={disabled} checked={entry.required}
              onChange={event => update(spec.id, { required: event.target.checked })}/>
            <span>设为必需 API</span>
          </label>
          <small>{entry.required ? '未配置时将提示缺口，不静默替代' : '未配置时按降级方案继续'}</small>
        </div>
        <input maxLength={240} disabled={disabled} value={entry.fallback ?? ''}
          aria-label={`${spec.label}未配置时的降级方案`}
          placeholder={`未配置时的降级方案（默认：${spec.fallback}）`}
          onChange={event => update(spec.id, { fallback: event.target.value })}/>
      </div>}
    </div>
  }

  return <div className="capability-binding-list">
    <div className="capability-binding-grid">
      {builtins.map(spec => renderEntryCard(spec, selectedById.get(spec.id)))}
    </div>
    <div className="capability-mcp-section">
      <div className="capability-mcp-head">
        <strong><Plug size={13}/>自定义 MCP / 外部 API</strong>
        <small>{mcpServers.length ? '可绑定整套 MCP 服务，或点「工具」精确绑定单个工具（运行时仍遵循项目共享 MCP 与信任审批）' : '在「我的扩展 → MCP 服务」接入自定义 HTTP/Stdio API 后将出现在这里，也可直接手填标识'}</small>
      </div>
      {(mcpServers.length > 0 || customEntries.length > 0) && <div className="capability-binding-grid">
        {mcpServers.map(spec => renderEntryCard(spec, selectedById.get(spec.id)))}
        {customEntries.map(entry => renderEntryCard(capabilitySpec(entry.id, catalog), entry, true))}
      </div>}
      <McpCustomInput existingIds={new Set(selectedById.keys())} onAdd={id => toggleId(id, true)} disabled={disabled}/>
    </div>
    {missingRoles.length > 0 && onAddRoles && <div className="capability-role-hint">
      <span><AlertTriangle size={14}/>所选 API 推荐搭配专家：{missingRoles.map(roleLabel).join('、')}</span>
      <button type="button" className="btn small" disabled={disabled} onClick={() => onAddRoles(missingRoles)}>
        <Plus size={13}/>补充推荐专家
      </button>
    </div>}
  </div>
}

interface TeamCapabilityPickerProps {
  value: ExternalCapabilityId[]
  onChange: (next: ExternalCapabilityId[]) => void
  catalog?: CapabilityCatalogItem[] | null
  memberRoles: string[]
  availableRoles: RoleSummary[]
  onAddRoles?: (roleIds: string[]) => void
  disabled?: boolean
}

export function TeamCapabilityPicker({
  value,
  onChange,
  catalog,
  memberRoles,
  availableRoles,
  onAddRoles,
  disabled,
}: TeamCapabilityPickerProps) {
  const [discovery, setDiscovery] = useState<Record<string, McpDiscoveryState>>({})
  const items = capabilityCatalog(catalog)
  const builtins = items.filter(item => item.source !== 'mcp' && !isMcpCapability(item.id))
  const mcpServers = items.filter(item => item.source === 'mcp' || isMcpCapability(item.id))
  const knownIds = new Set<string>(items.map(item => item.id))
  const customIds = value.filter(id => !knownIds.has(id))
  const roleLabel = (id: string) => availableRoles.find(role => role.id === id)?.name ?? id
  const missingRoles = missingRecommendedRoles(value, memberRoles, availableRoles.map(r => r.id), catalog)

  const toggle = (id: ExternalCapabilityId, checked: boolean) => {
    onChange(checked ? (value.includes(id) ? value : [...value, id]) : value.filter(item => item !== id))
  }
  const probeTools = async (serverId: string) => {
    setDiscovery(prev => ({ ...prev, [serverId]: { loading: true } }))
    try {
      const result = await api.testMcp(serverId)
      setDiscovery(prev => ({ ...prev, [serverId]: { tools: result.tools } }))
    } catch (failure) {
      setDiscovery(prev => ({ ...prev, [serverId]: { error: errMsg(failure) } }))
    }
  }

  return <div className="capability-binding-list">
    <div className="capability-binding-grid compact">
      {builtins.map(spec => {
        const checked = value.includes(spec.id)
        return <label key={spec.id} className={`capability-binding-chip${checked ? ' is-selected' : ''}`}>
          <input type="checkbox" disabled={disabled} checked={checked}
            onChange={event => toggle(spec.id, event.target.checked)}/>
          <span className="capability-binding-title">
            <strong>{spec.label}</strong>
            <small>{spec.roles.map(roleLabel).join(' / ')} · {spec.tools[0]}</small>
          </span>
          {catalog && <span className={`capability-state-pill ${spec.configured ? 'ok' : 'idle'}`}>
            {spec.configured ? '已配置' : '未配置'}
          </span>}
        </label>
      })}
    </div>
    <div className="capability-mcp-section">
      <div className="capability-mcp-head">
        <strong><Plug size={13}/>自定义 MCP / 外部 API</strong>
        <small>{mcpServers.length ? '勾选团队融合的 MCP 服务或点击「工具」精确绑定单个工具' : '在「我的扩展 → MCP 服务」添加外部 API 后可勾选，或直接手填 mcp:服务ID'}</small>
      </div>
      {mcpServers.length > 0 && <div className="capability-binding-grid compact">
        {mcpServers.map(spec => {
          const checked = value.includes(spec.id)
          const serverId = spec.server_id
          const probe = serverId ? discovery[serverId] : undefined
          return <div key={spec.id} className={`capability-binding-item${checked ? ' is-selected' : ''}`}>
            <div className="capability-binding-head-row">
              <label className="capability-binding-head">
                <input type="checkbox" disabled={disabled} checked={checked}
                  onChange={event => toggle(spec.id, event.target.checked)}/>
                <span className="capability-binding-title">
                  <strong>{spec.label}</strong>
                  <small>{spec.roles.length ? spec.roles.map(roleLabel).join(' / ') : '全部专家'} · {spec.provider}</small>
                </span>
                {catalog && <span className={`capability-state-pill ${spec.configured ? 'ok' : 'idle'}`}>
                  {spec.configured ? '已启用' : '未启用'}
                </span>}
              </label>
              {serverId && spec.configured && <button type="button" className="btn small capability-probe-btn"
                disabled={disabled || probe?.loading} onClick={() => void probeTools(serverId)}>
                {probe?.loading ? <LoaderCircle size={12} className="spin"/> : <Search size={12}/>}工具
              </button>}
            </div>
            {probe?.error && <small className="capability-inline-error">{probe.error}</small>}
            {probe?.tools && probe.tools.length > 0 && <div className="capability-mcp-tools">
              {probe.tools.slice(0, 12).map(tool => {
                const toolCap = `mcp:${serverId}/${tool.name}` as ExternalCapabilityId
                const active = value.includes(toolCap)
                return <button key={tool.name} type="button" disabled={disabled}
                  className={`capability-tool-chip${active ? ' is-active' : ''}`}
                  title={tool.description || toolCap}
                  onClick={() => toggle(toolCap, !active)}>
                  {active ? <CheckCircle2 size={11}/> : <Plus size={11}/>}{tool.name}
                </button>
              })}
            </div>}
          </div>
        })}
      </div>}
      {customIds.length > 0 && <div className="capability-mcp-tools">
        {customIds.map(id => {
          const spec = capabilitySpec(id, catalog)
          return <button key={id} type="button" disabled={disabled}
            className="capability-tool-chip is-active"
            title={`点击移除 ${id}`}
            onClick={() => toggle(id, false)}>
            <Plug size={11}/>{spec.label}<X size={11}/>
          </button>
        })}
      </div>}
      <McpCustomInput existingIds={new Set(value)} onAdd={id => toggle(id, true)} disabled={disabled}/>
    </div>
    {missingRoles.length > 0 && onAddRoles && <div className="capability-role-hint">
      <span><AlertTriangle size={14}/>团队尚未加入负责所选 API 的专家：{missingRoles.map(roleLabel).join('、')}</span>
      <button type="button" className="btn small" disabled={disabled} onClick={() => onAddRoles(missingRoles)}>
        <Plus size={13}/>加入专家
      </button>
    </div>}
  </div>
}

interface CapabilityBadgesProps {
  capabilities: (ExternalCapabilityId | SkillCapability)[]
  catalog?: CapabilityCatalogItem[] | null
}

export function CapabilityBadges({ capabilities, catalog }: CapabilityBadgesProps) {
  if (!capabilities.length) return null
  return <div className="capability-badge-row" aria-label="融合的外部 API">
    {capabilities.map(entry => {
      const id = typeof entry === 'string' ? entry : entry.id
      const required = typeof entry === 'string' ? false : entry.required
      const spec = capabilitySpec(id, catalog)
      const known = !!catalog
      const tone = !known ? '' : spec.configured ? ' ok' : required ? ' warn' : ' idle'
      return <span key={id} className={`capability-badge${tone}`} title={`${spec.label}（${spec.tools.join(', ') || id}）`}>
        {known ? spec.configured ? <CheckCircle2 size={11}/> : <AlertTriangle size={11}/> : <Plug size={11}/>}
        {spec.label}{required ? ' · 必需' : ''}
      </span>
    })}
  </div>
}
