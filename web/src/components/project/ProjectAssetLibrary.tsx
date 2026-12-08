import { useState } from 'react'
import { api, errMsg } from '../../api'
import type { Asset, MediaKind, ProjectAssetMatch } from '../../types'
import Modal from '../shared/Modal'

const KINDS: [MediaKind | '', string][] = [['', '全部'], ['image', '图片'], ['model', '模型'], ['audio', '音频'], ['video', '视频']]
const assetKey = (asset: ProjectAssetMatch) => `${asset.project_id}/${asset.id}/${asset.sha256}`

export default function ProjectAssetLibrary({ pid, onClose, onCopied }: {
  pid: string
  onClose: () => void
  onCopied: (asset: Asset) => void
}) {
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState<MediaKind | ''>('')
  const [matches, setMatches] = useState<ProjectAssetMatch[] | null>(null)
  const [copying, setCopying] = useState('')
  const [copied, setCopied] = useState<string[]>([])
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState('')

  async function search() {
    setSearching(true)
    setError('')
    setMatches(null)
    try { setMatches((await api.searchProjectAssets(pid, query.trim(), kind)).assets) }
    catch (error) { setError(errMsg(error)) }
    finally { setSearching(false) }
  }

  async function copy(asset: ProjectAssetMatch) {
    setCopying(assetKey(asset))
    setError('')
    try {
      onCopied(await api.reuseProjectAsset(pid, asset))
      setCopied(values => [...values, assetKey(asset)])
    } catch (error) { setError(errMsg(error)) }
    finally { setCopying('') }
  }

  return <Modal title="跨项目素材" onClose={onClose}>
    <form className="form-stack" onSubmit={event => { event.preventDefault(); if (!searching) void search() }}>
      <label>搜索项目或素材<input value={query} maxLength={120} onChange={event => setQuery(event.target.value)}/></label>
      <label>素材类型<select value={kind} onChange={event => setKind(event.target.value as MediaKind | '')}>
        {KINDS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select></label>
      <button className="secondary" type="submit" disabled={searching}>{searching ? '正在搜索…' : '搜索'}</button>
      {matches?.length === 0 && <p role="status">没有匹配的素材。</p>}
      {matches && matches.length > 0 && <ul>
        {matches.map(asset => <li key={assetKey(asset)}>
          <span>{asset.name} · {asset.project_name}{asset.license ? ` · ${asset.license}` : ''}</span>{' '}
          <button type="button" className="text-button" disabled={!!copying || copied.includes(assetKey(asset))}
            onClick={() => void copy(asset)}>
            {copied.includes(assetKey(asset)) ? '已入库' : copying === assetKey(asset) ? '正在复制…' : '复制到本项目'}
          </button>
        </li>)}
      </ul>}
      {error && <p role="alert" className="job-error">{error}</p>}
    </form>
  </Modal>
}
