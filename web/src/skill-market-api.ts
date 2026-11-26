import { accessExpired, accessHeaders } from './access'
import { ApiError, coreUrl, request } from './api'
import type { ExpertMapping, MarketAccount, MarketAsset, MarketConfig, MarketInstalled, MarketLoginStatus, MarketPage, MarketPreview, MarketPublish, MarketUpdate } from './skill-market'

const base = '/api/skill-market'
const selection = (asset_id: string, version: string) => ({ asset_id, version })
export const marketApi = {
  config: () => request<MarketConfig>('GET', base + '/config'),
  configure: (config: MarketConfig) => request<MarketConfig>('PUT', base + '/config', config),
  test: () => request<{ ok: boolean; account: MarketAccount | null; total?: number }>('POST', base + '/test'),
  login: () => request<{ id: string; url: string; expires_in: number }>('POST', base + '/login'),
  loginStatus: (id: string) => request<MarketLoginStatus>('GET', base + '/login/' + encodeURIComponent(id)),
  cancelLogin: (id: string) => request('DELETE', base + '/login/' + encodeURIComponent(id)),
  search: (params: Record<string, string>) => request<MarketPage>('GET', base + '/assets?' + new URLSearchParams(params)),
  detail: (id: string, version: string) => request<MarketAsset>('GET', base + '/assets/' + encodeURIComponent(id) + '/versions/' + encodeURIComponent(version)),
  preview: (id: string, version: string) => request<MarketPreview>('POST', base + '/preview', selection(id, version)),
  install: (preview: MarketPreview, expected_version?: number, expert?: ExpertMapping) => request<MarketInstalled>('POST', base + '/install', {
    ...selection(preview.asset_id, preview.version), market_url: preview.market_url, sha256: preview.sha256,
    kind: preview.kind, expected_version, expert,
  }),
  updates: () => request<MarketUpdate[]>('POST', base + '/updates'),
  publish: (body: MarketPublish) => request<{ asset_id?: string; plugin_id?: string; version: string; publish_result?: string; status?: string; visibility?: string; deduplicated?: boolean }>('POST', base + '/publish', body),
  deleteVersion: (market_url: string, asset_id: string, version: string) => request('POST', base + '/delete-version', {
    ...selection(asset_id, version), market_url, confirm: true,
  }),
  download: async (id: string, version: string): Promise<Blob> => {
    const response = await fetch(coreUrl(base + '/download'), {
      method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(selection(id, version)), signal: AbortSignal.timeout(120000),
    })
    if (!response.ok) {
      if (response.status === 401) accessExpired()
      const data = await response.json().catch(() => null)
      throw new ApiError(response.status, typeof data?.detail === 'string' ? data.detail : '市场下载失败')
    }
    return response.blob()
  },
}

export function saveMarketBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-')
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60000)
}
