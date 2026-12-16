import { useState } from 'react'
import { Download, PackageOpen, Upload } from 'lucide-react'
import { api, errMsg, saveDownload } from '../../api'
import type { components } from '../../generated/creator-api'
import { marketApi } from '../../skill-market-api'
import { useConfirm } from '../shared/ConfirmDialog'
import Modal from '../shared/Modal'
import './play-exploration.css'

type Spec = components['schemas']['ProjectHubExport']
type Props = { pid: string; name: string; revision: string; disabled: boolean; onClose: () => void }

export default function ProjectHubDialog({ pid, name, revision, disabled, onClose }: Props) {
  const confirm = useConfirm()
  const [kind, setKind] = useState<Spec['kind']>('app')
  const [slug, setSlug] = useState('')
  const [author, setAuthor] = useState('')
  const [version, setVersion] = useState('1.0.0')
  const [description, setDescription] = useState('')
  const [visibility, setVisibility] = useState<'private' | 'public'>('private')
  const [downloaded, setDownloaded] = useState<{ key: string; sha256: string; size: number }>()
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const app = kind === 'app'
  const spec: Spec = { kind, slug, version, author, expected_revision: revision,
    display_name: app ? name : '若境玩法探索', description: description.trim() || (app ? name : '双路提出玩法数值改动，交由若境复验和创作者选版。') }
  const key = JSON.stringify(spec)
  const ready = downloaded?.key === key ? downloaded : undefined
  const valid = !!author.trim() && /^[a-z][a-z0-9]*(-[a-z0-9]+)*$/.test(slug) && /^\d+\.\d+\.\d+$/.test(version)

  async function download() {
    setPending(true); setError(''); setStatus(''); setDownloaded(undefined)
    try {
      const { blob, sha256 } = await api.exportHubAsset(pid, spec)
      saveDownload(blob, slug + '-' + version + '.zip')
      setDownloaded({ key, sha256, size: blob.size })
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending(false) }
  }

  async function publish() {
    if (!ready || !valid || disabled || pending) return
    setPending(true); setError(''); setStatus('')
    try {
      const market = await marketApi.config()
      if (!market.api_key) throw Error('请先在市场设置中登录，或配置用户令牌。')
      const message = `将 ${slug} ${version} 作为${visibility === 'public' ? '公开' : '私有'}资产上传到 ${market.base_url}？\n`
        + (app ? '包内含可发布的网页源码和素材，请先核对下载包与分发权限。' : '包内含团队技能说明与角色分工。')
        + `\nSHA-256 · ${ready.sha256}`
      if (!await confirm(message)) return
      const response = await api.publishHubAsset(pid, { ...spec, sha256: ready.sha256, visibility, market_url: market.base_url, confirm: true })
      setStatus('市场已响应 · ' + (response.publish_result || response.status || response.asset_id || '请到市场核对审核状态'))
      setDownloaded(undefined)
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending(false) }
  }

  return <Modal portal className="play-explore project-hub" title={<><PackageOpen size={18}/> 导出到 Agentic Hub</>}
    onClose={() => { if (!pending) onClose() }}>
    <p>导出当前版本到本地。检查 ZIP 后，可以另行确认上传。</p>
    <div className="explore-fields">
      <label>资产类型<select disabled={pending} value={kind} onChange={e => { setKind(e.target.value as Spec['kind']); setStatus(''); setError('') }}>
        <option value="app">Web 游戏 · app</option><option value="swarmskill">玩法探索 · SwarmSkill</option>
      </select></label>
      <label>作者<input value={author} disabled={pending} maxLength={80} placeholder="署名" onChange={e => setAuthor(e.target.value)}/></label>
      <label>包名<input value={slug} disabled={pending} maxLength={64} placeholder="例如 light-journey" onChange={e => setSlug(e.target.value)}/></label>
      <label>版本<input value={version} disabled={pending} maxLength={32} onChange={e => setVersion(e.target.value)}/></label>
    </div>
    <label>简介<input value={description} disabled={pending} maxLength={600} onChange={e => setDescription(e.target.value)}
      placeholder={app ? name : '双路提案、复验和创作者选版'}/></label>
    <small>包名以小写字母开头，可用小写字母、数字和连字符。版本使用 1.0.0 这样的格式。</small>
    <p>{app ? '包含当前 Web 工程的公开静态文件。请检查源码、素材和其中可能包含的私有信息。'
      : '导出内置的两人协作流程，一人提出小幅改动，另一人提出对照方案。不会打包项目内容或试玩记录。'}</p>
    {disabled && <p role="alert">工程已变化或正在制作，请稍后重新打开。</p>}
    {error && <p role="alert">{error}</p>}
    {status && <p role="status">{status}</p>}
    <div className="explore-line">
      <button className="primary hub-download" disabled={!valid || pending || disabled} onClick={() => void download()}><Download size={15}/> 下载 ZIP</button>
      {ready && <small>已生成本地包 · {Math.ceil(ready.size / 1024)} KiB · SHA-256 {ready.sha256.slice(0, 12)}…</small>}
    </div>
    {ready && <div className="explore-line hub-publish">
      <label>市场可见范围<select disabled={pending} value={visibility} onChange={e => setVisibility(e.target.value as typeof visibility)}>
        <option value="private">私有</option><option value="public">公开</option>
      </select></label>
      <button className="secondary" disabled={!valid || pending || disabled} onClick={() => void publish()}><Upload size={15}/> 核对并上传…</button>
    </div>}
  </Modal>
}
