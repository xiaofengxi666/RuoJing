import type { Skill, SkillFields } from './types'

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
export type MarketPreview = {
  market_url: string; asset_id: string; version: string; sha256: string; file_size: number
  compatible: boolean; reason: string; skill: SkillFields | null; skill_path: string
  references: string[]; files: string[]; notes: string[]
}
export type MarketUpdate = { skill_id: string; asset: MarketAsset | null; available_version: string | null; changed: boolean; error: string }
export type MarketLoginStatus = { status: 'waiting' | 'exchanging' | 'complete' | 'failed' | 'cancelled' | 'expired'; account: MarketAccount | null; error: string }
export type MarketPublish = {
  skill: SkillFields; slug: string; author: string; version: string; market_url: string
  asset_id: string; visibility: 'public' | 'private'; version_desc: string
}
export const MARKET_TYPES = [
  ['', '全部类型'], ['skill', 'Skill'], ['swarmskill', '团队技能'], ['agent-plugin', '插件'],
  ['agent-connector', '连接器'], ['agent-expert', '专家'], ['agent-expert-group', '专家组'],
] as const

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

export function installedMarketSkill(skills: Skill[], market: string, assetId: string): Skill | undefined {
  return skills.find(item => item.marketplace?.market_url === market && item.marketplace.asset_id === assetId)
}
