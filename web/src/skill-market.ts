import type { EngineId, MarketSource, SkillFields } from './types'

export type MarketKind = 'skill' | 'expert' | 'plugin'
export type MarketInstalled = { version: number; marketplace?: MarketSource }
export type ExpertMapping = { engine: EngineId; roles: string[] }

export type MarketConfig = { base_url: string; api_key: string; oauth_provider: 'gitcode' | 'github' | 'agentos' }
export type MarketAccount = { id: string | number; login?: string | null; username?: string | null; name?: string | null }
export type MarketAsset = {
  asset_id: string; name?: string; display_name?: string; short_desc?: string | null; detail_desc?: string | null
  publisher_id?: string; publisher_name?: string; publisher_official?: boolean; plugin_type?: string | null
  tags?: string[] | null; latest_version?: string | null; public_latest_version?: string | null; version?: string
  all_versions?: string[]; visibility?: string; moderation_status?: string | null; version_moderation_status?: string | null
  moderation_reject_reason?: string | null; version_moderation_reject_reason?: string | null; publish_result?: string | null
  install_count?: number; changelog?: string | null
}
export type MarketPage = { items: MarketAsset[]; page: number; page_size: number; total: number }
export type MarketEquipment = {
  name: string; description: string; instructions: string
  members: { name: string; lead: boolean; instructions: string }[]
  skills: { skill: SkillFields; skill_path: string; references: string[] }[]
}
export type MarketPreview = {
  market_url: string; asset_id: string; version: string; sha256: string; file_size: number
  compatible: boolean; reason: string; kind: MarketKind | null
  skill: SkillFields | null; skill_path: string; equipment: MarketEquipment | null
  references: string[]; files: string[]; notes: string[]
}
export type MarketUpdate = { skill_id: string; asset: MarketAsset | null; available_version: string | null; changed: boolean; error: string }
export type MarketLoginStatus = { status: 'waiting' | 'exchanging' | 'complete' | 'failed' | 'cancelled' | 'expired'; account: MarketAccount | null; error: string }
export type MarketPublish = {
  skill: SkillFields; slug: string; author: string; version: string; market_url: string
  asset_id: string; visibility: 'public' | 'private'; version_desc: string
}
export const MARKET_EXPERTS = [['agent-template', '专家'], ['agent-group', '专家团']] as const
export const MARKET_SKILLS = [['skill', 'Skill'], ['swarmskill', '团队技能']] as const
export const MARKET_PLUGINS = [
  ['app', 'Web 应用'],
  ['agent-plugin', '智能体插件'], ['system-plugin', '系统插件'],
  ['agent-mcp', 'MCP 连接器'], ['agent-connector', '连接器'],
] as const
const MARKET_TYPES = [...MARKET_SKILLS, ...MARKET_EXPERTS, ...MARKET_PLUGINS] as const

export function marketTypeLabel(type?: string | null): string {
  if (type === 'agent-expert') return '专家'
  if (type === 'agent-expert-group') return '专家团'
  return MARKET_TYPES.find(([id]) => id === type)?.[1] || type || '资产'
}

export function marketVersion(asset: MarketAsset): string {
  return asset.public_latest_version || asset.latest_version || asset.version || ''
}

export function marketVersions(asset: MarketAsset): string[] {
  return [...new Set([marketVersion(asset), ...(asset.all_versions ?? [])].filter(Boolean))]
}

export function marketStatus(asset: MarketAsset): string {
  const status = asset.version_moderation_status || asset.moderation_status
  return ({ PENDING: '审核中', APPROVED: '已通过审核', REJECTED: '审核未通过' } as Record<string, string>)[status ?? '']
    || ({ reviewing: '检查中', pending_moderation: '等待审核', publish_success: '已发布', publish_failed: '发布未成功' } as Record<string, string>)[asset.publish_result ?? '']
    || '以市场显示状态为准'
}

export function installedMarketAsset<T extends MarketInstalled>(items: T[], market: string, assetId: string): T | undefined {
  return items.find(item => item.marketplace?.market_url === market && item.marketplace.asset_id === assetId)
}
