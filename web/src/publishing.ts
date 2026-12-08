import { ApiError, coreUrl, request } from './api'
import { accessExpired, accessHeaders } from './access'
import type { CoverChoice, Project, PromoCapture, PromoInfo } from './types'

export const hasWebDelivery = (project: Project) => project.engine === 'web' || project.engine === 'dsl'

export type PublicationInfo = { title: string; current_revision: string; trial: boolean; issues: string[]; accepted: boolean
  scope_issues?: Partial<Record<'full' | 'trial', string[]>>; delivery?: import('./types').DeliveryStatus }
export const publicationInfo = (pid: string) => request<PublicationInfo>('GET', `/api/projects/${encodeURIComponent(pid)}/publication`)
export const publicationIssues = (info: PublicationInfo, scope: 'full' | 'trial') => [...info.issues, ...(info.scope_issues?.[scope] ?? [])]

export async function downloadPublication(pid: string, scope: 'full' | 'trial', revision: string, cover: CoverChoice | null): Promise<Blob> {
  return downloadSite(`/api/projects/${encodeURIComponent(pid)}/publication/download`, { scope, expected_revision: revision, public_content_confirmed: true, cover })
}

export const promoInfo = (pid: string) => request<PromoInfo>('GET', `/api/projects/${encodeURIComponent(pid)}/promo`)
export const capturePromo = (pid: string, device: 'desktop' | 'mobile', revision: string) =>
  request<PromoInfo & { capture: PromoCapture }>('POST', `/api/projects/${encodeURIComponent(pid)}/promo/captures`, { device, expected_revision: revision })
export type PosterRequest = { expected_revision: string; cover: CoverChoice; template: string; title: string; tagline: string
  params: Record<string, string | number | boolean> }
export const renderPoster = (pid: string, body: PosterRequest) =>
  downloadSite(`/api/projects/${encodeURIComponent(pid)}/promo/poster`, body, '宣传图生成失败，请重试')

export type TrailerRoutes = {
  revision: string
  routes: { id: string; name: string; device: 'desktop' | 'mobile' }[]
  missing_tools: string[]
}
const trailerPath = (pid: string) => `/api/projects/${encodeURIComponent(pid)}/promo/trailer`
export const getTrailerRoutes = (pid: string) => request<TrailerRoutes>('GET', trailerPath(pid))
export const recordTrailer = (pid: string, revision: string, evidenceId: string, signal: AbortSignal) =>
  downloadSite(trailerPath(pid), { expected_revision: revision, evidence_id: evidenceId }, '实机录制失败，请重试', signal)

export type GalleryGame = { project_id: string; expected_revision: string; scope: 'trial' | 'full'; description: string; cover: CoverChoice | null }
export const downloadGallery = (title: string, description: string, games: GalleryGame[]) => downloadSite('/api/publications/gallery/download', {
  title, description, games, public_content_confirmed: true,
})

async function downloadSite(path: string, body: unknown, failure = '作品导出失败，请重试', signal?: AbortSignal): Promise<Blob> {
  const timeout = AbortSignal.timeout(120000)
  const response = await fetch(coreUrl(path), {
    method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: signal ? AbortSignal.any([timeout, signal]) : timeout,
  })
  if (!response.ok) {
    if (response.status === 401) accessExpired()
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, typeof body?.detail === 'string' ? body.detail : failure)
  }
  return response.blob()
}
