import channel from '../../desktop/update-channel.json'

export const UPDATE_RELEASE_PAGE = channel.release_page

export type UpdatePhase = 'idle' | 'checking' | 'current' | 'available' | 'downloading' | 'ready' | 'installing' | 'error'

export type UpdateStatus = {
  current_version: string
  endpoint: string
  default_endpoint: string
  signature_configured: boolean
  install_supported: boolean
  phase: UpdatePhase
  latest: { version: string; notes: string; published_at: string | null } | null
  downloaded: number
  total: number | null
  error: string | null
}

export type UpdateBridge = {
  status: () => Promise<UpdateStatus>
  check: () => Promise<UpdateStatus>
  download: () => Promise<UpdateStatus>
  install: () => Promise<void>
  setSource: (source: string | null) => Promise<UpdateStatus>
}

export const updateBusy = (phase?: UpdatePhase) => phase === 'checking' || phase === 'downloading' || phase === 'installing'

export function updateStatusText(status: UpdateStatus): string {
  if (status.phase === 'error') return '更新失败，可重试'
  if (!status.signature_configured) return '此构建尚未启用在线更新'
  if (!status.endpoint) return '尚未配置更新源'
  const labels: Record<UpdatePhase, string> = {
    idle: '尚未检查', checking: '正在检查更新…', current: '已是最新版本',
    available: '发现新版本', downloading: '正在下载与校验…', ready: '更新已就绪',
    installing: '正在启动安装程序…', error: '更新失败，可重试',
  }
  return labels[status.phase]
}

export function downloadPercent(downloaded: number, total: number | null): number | undefined {
  if (!total || !Number.isFinite(total) || total < 0 || !Number.isFinite(downloaded)) return undefined
  return Math.min(100, Math.max(0, Math.floor(downloaded / total * 100)))
}

export function formatDownloadSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${Math.floor(bytes)} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
