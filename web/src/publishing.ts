import { ApiError, coreUrl, request } from './api'
import { accessExpired, accessHeaders } from './access'

export type PublicationInfo = { title: string; current_revision: string; trial: boolean; issues: string[]; accepted: boolean; delivery?: import('./types').DeliveryStatus }
export const publicationInfo = (pid: string) => request<PublicationInfo>('GET', `/api/projects/${encodeURIComponent(pid)}/publication`)

export async function downloadPublication(pid: string, scope: 'full' | 'trial', revision: string): Promise<Blob> {
  return downloadSite(`/api/projects/${encodeURIComponent(pid)}/publication/download`, { scope, expected_revision: revision, public_content_confirmed: true })
}

export type GalleryGame = { project_id: string; expected_revision: string; scope: 'trial' | 'full'; description: string }
export const downloadGallery = (title: string, description: string, games: GalleryGame[]) => downloadSite('/api/publications/gallery/download', {
  title, description, games, public_content_confirmed: true,
})

async function downloadSite(path: string, body: unknown): Promise<Blob> {
  const response = await fetch(coreUrl(path), {
    method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(120000),
  })
  if (!response.ok) {
    if (response.status === 401) accessExpired()
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, body?.detail || '作品导出失败，请重试')
  }
  return response.blob()
}
