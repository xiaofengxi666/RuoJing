import { useCallback, useEffect, useState } from 'react'
import { Download, ExternalLink, LoaderCircle, Store, Users } from 'lucide-react'
import type { CommunityPost, CoverChoice, Project, PromoInfo, PlaytestRegression } from '../../types'
import { api, errMsg } from '../../api'
import { downloadPublication, publicationInfo, publicationIssues, type PublicationInfo } from '../../publishing'
import CoverPicker from './CoverPicker'
import Modal from '../shared/Modal'
import PromoPoster from './PromoPoster'
import PromoTrailer from './PromoTrailer'
import PublishedRelease from '../community/PublishedRelease'
import { regressionSummary } from '../../playtest-regression'
import './publishing.css'

export default function PublishDialog({ project, active, onClose, onCommerce, onCommunity }: { project: Project; active: boolean; onClose: () => void; onCommerce: () => void; onCommunity: (scope: 'full' | 'trial') => void }) {
  const [info, setInfo] = useState<PublicationInfo | null>(null)
  const [scope, setScope] = useState<'full' | 'trial'>('trial')
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [exported, setExported] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [cover, setCover] = useState<CoverChoice | null | undefined>(undefined)
  const [promo, setPromo] = useState<PromoInfo | null>(null)
  const [post, setPost] = useState<CommunityPost | null>(null)
  const [regression, setRegression] = useState<PlaytestRegression | null>(null)
  const [linksError, setLinksError] = useState('')
  const fixedRelease = post?.releases?.filter(release => release.revision === info?.current_revision && release.scope === scope).at(-1)
  const regressionLabel = info && regressionSummary(regression, info.current_revision)
  const issues = info ? publicationIssues(info, scope) : []
  // 封面也是公开内容，手动换封面后需要重新确认；加载后的默认选择不清除已勾选的确认。
  const chooseCover = useCallback((next: CoverChoice | null, automatic = false) => {
    setCover(next)
    if (!automatic) { setConfirmed(false); setExported(false) }
  }, [])
  useEffect(() => {
    let current = true
    setInfo(null)
    setError('')
    setExported(false)
    setConfirmed(false)
    setCover(undefined)
    setPromo(null)
    setPost(null)
    setLinksError('')
    setRegression(null)
    void publicationInfo(project.id).then(result => {
      if (current) {
        setInfo(result)
        if (!result.trial) setScope('full')
      }
    }).catch(error => { if (current) setError(errMsg(error)) })
    void api.getCommunityPosts({ project_id: project.id, limit: 1 })
      .then(posts => { if (current) setPost(posts[0] ?? null) })
      .catch(error => { if (current) setLinksError(errMsg(error)) })
    void api.playtestRegression(project.id).then(result => { if (current) setRegression(result) }).catch(() => {})
    return () => { current = false }
  }, [project.id, attempt])
  const download = async () => {
    if (!info || issues.length || !confirmed || busy || active) return
    setBusy(true)
    setError('')
    try {
      const blob = await downloadPublication(project.id, scope, info.current_revision, cover ?? null)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${project.id}-${scope}-${info.current_revision.slice(0, 12)}-site.zip`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
      setExported(true)
    } catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }
  return <Modal wide title="发布作品" onClose={() => { if (!busy) onClose() }} footer={<>
    <button type="button" className="secondary" disabled={busy || active || !info || !!issues.length} onClick={() => onCommunity(scope)}><Users size={15}/>发布到社区</button>
    {project.engine === 'web' && <button type="button" className="secondary" disabled={busy} onClick={onCommerce}><Store size={15}/>独立商店</button>}
    <button type="button" className="primary" disabled={!info || !!issues.length || !confirmed || busy || active} onClick={() => void download()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <Download size={15}/>}{busy ? '正在打包…' : '下载独立部署包'}
    </button>
  </>}>
    <div className="publish-flow">
      <p>发布到社区生成固定版本链接，或下载部署包自行托管。</p>
      {info ? <>
        <div className="publish-version"><strong>{info.title}</strong><span className={'status-chip ' + (info.accepted ? 'good' : 'warn')}>{info.accepted ? '当前版本在所选范围验证通过' : '当前版本尚未验证通过'}</span></div>
        {info.delivery && <p>{info.delivery.reason} {info.delivery.acceptance?.web_coverage && <>覆盖设备：{info.delivery.acceptance.web_coverage.devices.map(device => device === 'desktop' ? '桌面' : '手机').join('、')}。</>}</p>}
        {regressionLabel && <p role="status">{regressionLabel}{scope === 'trial' && ' · 检查范围见报告，试玩包需要另行试玩'}</p>}
        {!info.accepted && !issues.length && <p className="muted">仍可导出当前版本。可关闭此窗口，使用项目页的“验证当前版本”检查交互与证据。</p>}
        <fieldset disabled={busy} className="publish-scopes"><legend>朋友可以玩到哪些内容？</legend>
          {project.engine !== 'dsl' && <label><input type="radio" name="publish-scope" value="trial" checked={scope === 'trial'} disabled={!info.trial} onChange={() => { setScope('trial'); setConfirmed(false); setExported(false) }}/><span><strong>免费试玩版</strong><small>{info.trial ? '只公开独立试玩关卡与资源' : '还没有独立试玩版，可在对话中要求制作'}</small></span></label>}
          <label><input type="radio" name="publish-scope" value="full" checked={scope === 'full'} onChange={() => { setScope('full'); setConfirmed(false); setExported(false) }}/><span><strong>完整游戏免费公开</strong><small>包含完整关卡与资源，访客无需付款</small></span></label>
        </fieldset>
        {!issues.length && <CoverPicker pid={project.id} name={info.title} revision={info.current_revision} value={cover} onChange={chooseCover} onInfo={setPromo} disabled={busy}/>}
        {promo && !issues.length && <details className="publish-promo"><summary>制作宣传图</summary>
          <PromoPoster pid={project.id} info={promo} cover={cover ?? null} title={info.title} disabled={busy}/>
        </details>}
        <details className="publish-promo"><summary>录制实机预告片</summary>
          <PromoTrailer key={info.current_revision} pid={project.id} revision={info.current_revision} disabled={active || busy}/>
        </details>
        <label className="publish-confirm"><input type="checkbox" checked={confirmed} disabled={busy || !!issues.length} onChange={event => setConfirmed(event.target.checked)}/>确认所选内容可以公开访问。</label>
        {info.trial && scope === 'trial' && <p className="publish-help">发布到社区后，可在作品详情上传付费下载的 Windows 完整版。</p>}
        {issues.length > 0 && <div role="alert">
          {issues.map(issue => <p key={issue} className="job-error">{issue}</p>)}
          <button type="button" className="text-button" disabled={busy} onClick={() => setAttempt(value => value + 1)}>重新检查版本</button>
        </div>}
      </> : !error && <p role="status">正在检查当前作品…</p>}
      {active && <p role="status">项目正在制作，结束本轮运行后再导出固定版本。</p>}
      {error && <div role="alert"><p className="job-error">{error}</p><button type="button" className="text-button" disabled={busy} onClick={() => setAttempt(value => value + 1)}>重新检查版本</button></div>}
      {post && fixedRelease && <PublishedRelease key={fixedRelease.url} postId={post.id} release={fixedRelease} onUpdated={setPost} />}
      {info && post?.latest_release && !fixedRelease && <p className="publish-help">当前版本和公开范围尚未发布到社区。已发布版本可在社区查看。</p>}
      {linksError && <p className="job-error" role="alert">读取固定版本链接失败。{linksError}</p>}
      {exported && <div className="publish-result" role="status"><strong>部署包已下载，等待部署</strong><p>解压后按照 README 检查游戏，再将 site 文件夹部署到静态托管或自己的服务器。部署包包含 Dockerfile 和版本清单。</p><p>部署成功后，用另一台手机打开公网地址；验证可玩后即可分享。</p></div>}
      {!fixedRelease && <p className="publish-help"><ExternalLink size={14}/>社区链接默认仅本机可访问。配置玩家站 HTTPS 地址后，可记录公网试玩。</p>}
    </div>
  </Modal>
}
