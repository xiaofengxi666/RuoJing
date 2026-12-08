import { useState } from 'react'
import { Copy, ExternalLink } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { CommunityPost, CommunityRelease } from '../../types'
import { ResourceLink } from '../shared/Resource'
import './published-release.css'

export default function PublishedRelease({ postId, release, onUpdated }: {
  postId: string
  release: CommunityRelease
  onUpdated: (post: CommunityPost) => void
}) {
  const [checking, setChecking] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const url = release.url
  if (!url) return null

  const copy = async () => {
    setError('')
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
    } catch {
      setError('复制失败，可以选中上方链接手动复制。')
    }
  }

  const save = async () => {
    if (!confirmed || saving) return
    setSaving(true)
    setError('')
    try {
      onUpdated(await api.confirmCommunityPublicPlay(postId, release.id, url))
      setChecking(false)
      setConfirmed(false)
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setSaving(false)
    }
  }

  const access = release.share_access
  return <section className="published-release" aria-label="固定版本链接">
    <div className="published-release-info">
      <strong>固定版本 {release.version} · {release.scope === 'trial' ? '免费试玩版' : '完整版'}</strong>
      <span className={'status-chip ' + (access === 'verified' ? 'good' : 'warn')}>
        {access === 'verified' ? '公网已验证 · 人工确认' : access === 'pending' ? '公网地址待验证' : '本机可访问'}
      </span>
    </div>
    <ResourceLink href={url} target="_blank" rel="noreferrer" className="published-release-url">{url}</ResourceLink>
    <div className="published-release-actions">
      <button type="button" className="secondary small" onClick={() => void copy()}><Copy size={14}/>{copied ? '已复制固定链接' : '复制固定链接'}</button>
      <ResourceLink className="secondary small" href={url} target="_blank" rel="noreferrer"><ExternalLink size={14}/>打开固定版本</ResourceLink>
      {access === 'pending' && !checking && <button type="button" className="secondary small" onClick={() => setChecking(true)}>记录公网试玩</button>}
    </div>
    {access === 'local' && <p>公网分享需要配置玩家站 HTTPS 地址。</p>}
    {access === 'pending' && checking && <>
      <label className="published-release-confirm"><input type="checkbox" checked={confirmed} disabled={saving} onChange={event => setConfirmed(event.target.checked)} />
        我已在另一台设备用公网访问此链接，并完成了开始、操作和重开。</label>
      <button type="button" className="primary small" disabled={!confirmed || saving} onClick={() => void save()}>{saving ? '正在保存…' : '确认公网可玩'}</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>
}
