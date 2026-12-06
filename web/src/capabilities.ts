import type { DevelopmentArtifact, DevelopmentKind, DevelopmentPlugin } from './development'
import type { BuiltinCapabilityId, CapabilityCatalogItem, ExternalCapabilityId, GenerationOptions, SkillCapability, SkillFields, TeamFields } from './types'

export const MCP_CAPABILITY_RE = /^mcp:([A-Za-z0-9][A-Za-z0-9_.-]{0,63})(?:\/(\*|[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}))?$/

export const EXTERNAL_CAPABILITIES: readonly CapabilityCatalogItem[] = [
  {
    id: 'image',
    label: 'AI 图像生成',
    description: '生成原画、角色立绘、精灵、贴图、背景与 UI 图标。',
    configured: false,
    provider: null,
    tools: ['generate_image', 'prepare_sprite'],
    roles: ['artist'],
    settings_section: 'image',
    fallback: '内置 CC0 素材库或程序化绘制',
    source: 'builtin',
  },
  {
    id: 'model3d',
    label: 'AI 3D 生成',
    description: '从文字或参考原画生成带贴图的 3D 模型并支持云端绑骨动画。',
    configured: false,
    provider: null,
    tools: ['generate_3d_model', 'rig_and_animate'],
    roles: ['modeler'],
    settings_section: 'model3d',
    fallback: 'Blender 参数化建模或引擎原生网格',
    source: 'builtin',
  },
  {
    id: 'blender',
    label: 'Blender 建模',
    description: '使用本机 Blender 参数化或实时通道构建、质检并渲染 3D 模型与精灵图。',
    configured: false,
    provider: null,
    tools: ['build_parametric_model', 'render_sprites', 'review_model', 'review_animation'],
    roles: ['modeler'],
    settings_section: 'engines',
    fallback: '引擎原生网格或程序化几何体',
    source: 'builtin',
  },
  {
    id: 'sfx',
    label: 'AI 音效生成',
    description: '通过配置的音效生成服务生成游戏短音效（WAV/MP3/Ogg）。',
    configured: false,
    provider: null,
    tools: ['generate_game_audio'],
    roles: ['sound_designer'],
    settings_section: 'game_audio',
    fallback: 'WebAudio 或引擎程序化合成音效',
    source: 'builtin',
  },
  {
    id: 'music',
    label: 'AI 音乐生成',
    description: '通过配置的音乐生成服务生成循环背景音乐（WAV/MP3/Ogg）。',
    configured: false,
    provider: null,
    tools: ['generate_game_audio'],
    roles: ['sound_designer'],
    settings_section: 'game_audio',
    fallback: '内置音频素材或程序化配乐',
    source: 'builtin',
  },
  {
    id: 'tts',
    label: 'AI 语音合成',
    description: '使用配置的语音服务合成角色台词与旁白音频。',
    configured: false,
    provider: null,
    tools: ['generate_speech'],
    roles: ['sound_designer'],
    settings_section: 'tts',
    fallback: '界面文字提示与角色字幕',
    source: 'builtin',
  },
  {
    id: 'video',
    label: 'AI 视频生成',
    description: '文生或图生游戏过场短片、宣传镜头与动态分镜视频。',
    configured: false,
    provider: null,
    tools: ['generate_video'],
    roles: ['artist', 'motion_designer'],
    settings_section: 'video',
    fallback: '关键帧原画、引擎过场动画或静态分镜',
    source: 'builtin',
  },
]

const CAPABILITY_BY_ID = new Map<BuiltinCapabilityId, CapabilityCatalogItem>(
  EXTERNAL_CAPABILITIES.map(item => [item.id as BuiltinCapabilityId, item]),
)

export function parseMcpCapability(id: string): { serverId: string; tool: string | null } | null {
  const match = MCP_CAPABILITY_RE.exec(id)
  if (!match) return null
  const serverId = match[1]
  const tool = match[2] && match[2] !== '*' ? match[2] : null
  if (serverId.includes('..') || (tool && tool.includes('..'))) return null
  return { serverId, tool }
}

export function isMcpCapability(id: string): id is `mcp:${string}` {
  return parseMcpCapability(id) !== null
}

export function normalizeCapabilityId(raw: string): ExternalCapabilityId | null {
  const trimmed = raw.trim()
  if (CAPABILITY_BY_ID.has(trimmed as BuiltinCapabilityId)) return trimmed as BuiltinCapabilityId
  const parsed = parseMcpCapability(trimmed)
  if (!parsed) return null
  return (parsed.tool ? `mcp:${parsed.serverId}/${parsed.tool}` : `mcp:${parsed.serverId}`) as `mcp:${string}`
}

export function capabilityCatalog(live?: CapabilityCatalogItem[] | null): CapabilityCatalogItem[] {
  if (!live?.length) return [...EXTERNAL_CAPABILITIES]
  const liveById = new Map(live.map(item => [item.id, item]))
  const builtins = EXTERNAL_CAPABILITIES.map(fallback => liveById.get(fallback.id) ?? fallback)
  const mcps = live.filter(item => item.source === 'mcp' || isMcpCapability(item.id))
  return [...builtins, ...mcps]
}

export function capabilitySpec(id: ExternalCapabilityId, live?: CapabilityCatalogItem[] | null): CapabilityCatalogItem {
  const exact = live?.find(item => item.id === id)
  if (exact) return exact
  const builtin = CAPABILITY_BY_ID.get(id as BuiltinCapabilityId)
  if (builtin) return builtin
  const parsed = parseMcpCapability(id)
  if (parsed) {
    const serverEntry = live?.find(item => item.id === `mcp:${parsed.serverId}`)
    const baseName = serverEntry?.label ?? `MCP · ${parsed.serverId}`
    return {
      id,
      label: parsed.tool ? `${baseName}/${parsed.tool}` : baseName,
      description: serverEntry?.description ?? '自定义 MCP 外部 API 扩展',
      configured: serverEntry?.configured ?? false,
      provider: serverEntry?.provider ?? 'MCP',
      tools: parsed.tool ? [parsed.tool] : ['mcp_list_tools', 'mcp_call_tool'],
      roles: serverEntry?.roles ?? [],
      settings_section: 'extensions',
      fallback: '改用内置工具或已有素材',
      source: 'mcp',
      server_id: parsed.serverId,
      trusted: serverEntry?.trusted,
    }
  }
  return {
    id,
    label: id,
    description: '外部 API 能力',
    configured: false,
    provider: null,
    tools: [],
    roles: [],
    settings_section: 'extensions',
    fallback: '按工程已有素材降级',
  }
}

export function capabilityLabel(id: ExternalCapabilityId, live?: CapabilityCatalogItem[] | null): string {
  return capabilitySpec(id, live).label
}

export function draftCapabilities(kind: DevelopmentKind, artifact: DevelopmentArtifact): SkillCapability[] {
  const merged = new Map<ExternalCapabilityId, SkillCapability>()
  const mergeEntry = (entry: SkillCapability) => {
    const existing = merged.get(entry.id)
    if (!existing) {
      merged.set(entry.id, { ...entry })
      return
    }
    merged.set(entry.id, {
      id: entry.id,
      required: existing.required || entry.required,
      fallback: existing.fallback || entry.fallback || '',
    })
  }
  if (kind === 'skill') {
    for (const entry of (artifact as SkillFields).capabilities ?? []) mergeEntry(entry)
  } else if (kind === 'plugin') {
    for (const skill of (artifact as DevelopmentPlugin).skills ?? []) {
      for (const entry of skill.capabilities ?? []) mergeEntry(entry)
    }
  } else {
    for (const id of (artifact as TeamFields).capabilities ?? []) {
      mergeEntry({ id, required: false, fallback: capabilitySpec(id).fallback })
    }
  }
  return [...merged.values()]
}

export function missingRecommendedRoles(
  capabilityIds: ExternalCapabilityId[],
  selectedRoles: string[],
  availableRoles: string[],
  live?: CapabilityCatalogItem[] | null,
): string[] {
  const available = new Set(availableRoles)
  const selected = new Set(selectedRoles)
  const missing: string[] = []
  for (const id of capabilityIds) {
    const recommended = capabilitySpec(id, live).roles.filter(role => available.has(role))
    if (!recommended.length) continue
    if (recommended.some(role => selected.has(role))) continue
    const primary = recommended[0]
    if (!missing.includes(primary)) missing.push(primary)
  }
  return missing
}

export function generationOptionsForCapabilities(
  current: GenerationOptions,
  capabilityIds: ExternalCapabilityId[],
): GenerationOptions {
  if (!capabilityIds.length) return current
  const next: GenerationOptions = { ...current }
  for (const id of capabilityIds) {
    if (id === 'image') next.image = true
    else if (id === 'model3d') next.model3d = true
    else if (id === 'sfx') next.sfx = true
    else if (id === 'music') next.music = true
    else if (id === 'tts') next.tts = true
    else if (id === 'video') next.video = true
  }
  return next
}
