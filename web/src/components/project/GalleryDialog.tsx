import { useEffect, useRef, useState } from 'react'
import { Download, LoaderCircle, Search } from 'lucide-react'
import type { CoverChoice, Project } from '../../types'
import { errMsg } from '../../api'
import { downloadGallery, hasWebDelivery, publicationInfo, publicationIssues, type GalleryGame, type PublicationInfo } from '../../publishing'
import CoverPicker from './CoverPicker'
import Modal from '../shared/Modal'
import './publishing.css'

type Selection = { project: Project; info: PublicationInfo | null; scope: 'trial' | 'full'; description: string; error: string; request: number
  cover?: CoverChoice | null }

export default function GalleryDialog({ projects, onClose }: { projects: Project[]; onClose: () => void }) {
  const [title, setTitle] = useState('我的游戏作品集')
  const [description, setDescription] = useState('从一个想法开始，到一个可以玩的世界。挑一个喜欢的作品，开始体验。')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Record<string, Selection>>({})
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [exported, setExported] = useState(false)
  const [error, setError] = useState('')
  const sequence = useRef(0)
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  useEffect(() => { setConfirmed(false); setExported(false); setError('') }, [selected, title, description])

  const choices = Object.values(selected)
  const webProjects = projects.filter(hasWebDelivery)
  const visible = webProjects.filter(project => project.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  const ready = choices.length > 0 && choices.every(item => item.info && !item.error && !publicationIssues(item.info, item.scope).length && (item.scope === 'full' || item.info.trial))

  const check = (project: Project) => {
    const request = ++sequence.current
    setSelected(previous => ({ ...previous, [project.id]: { project, scope: previous[project.id]?.scope ?? 'trial', description: previous[project.id]?.description ?? '', info: null, error: '', request, cover: undefined } }))
    void publicationInfo(project.id).then(info => {
      if (!mounted.current) return
      setSelected(previous => {
        const item = previous[project.id]
        if (!item || item.request !== request) return previous
        return { ...previous, [project.id]: { ...item, info, scope: info.trial ? item.scope : 'full' } }
      })
    }).catch(error => {
      if (!mounted.current) return
      setSelected(previous => {
        const item = previous[project.id]
        return item?.request === request ? { ...previous, [project.id]: { ...item, error: errMsg(error) } } : previous
      })
    })
  }
  const remove = (pid: string) => setSelected(previous => {
    const next = { ...previous }
    delete next[pid]
    return next
  })
  const change = (pid: string, patch: Partial<Pick<Selection, 'scope' | 'description' | 'cover'>>) => setSelected(previous => (
    previous[pid] ? { ...previous, [pid]: { ...previous[pid], ...patch } } : previous))
  const download = async () => {
    if (!ready || !confirmed || !title.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const games: GalleryGame[] = choices.map(item => ({ project_id: item.project.id,
        expected_revision: item.info!.current_revision, scope: item.scope, description: item.description.trim(), cover: item.cover ?? null }))
      const blob = await downloadGallery(title.trim(), description.trim(), games)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'ruojing-gallery.zip'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
      setExported(true)
    } catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }

  return <Modal wide title="导出作品画廊" onClose={() => { if (!busy) onClose() }} footer={<>
    <span className="gallery-selection-count" role="status">已选 {choices.length} / 12 个作品</span>
    <button type="button" className="primary" disabled={!ready || !confirmed || !title.trim() || busy} onClick={() => void download()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <Download size={15}/>}{busy ? '正在打包画廊…' : '下载画廊部署包'}
    </button>
  </>}>
    <div className="publish-flow">
      <p>将多个 Web 游戏放进一个作品集。朋友打开画廊，就能搜索作品、进入游戏并分享链接。</p>
      <fieldset className="gallery-settings" disabled={busy}>
        <label>画廊名称<input aria-label="画廊名称" value={title} maxLength={80} onChange={event => setTitle(event.target.value)}/></label>
        <label>画廊介绍<textarea aria-label="画廊介绍" value={description} rows={2} maxLength={600} onChange={event => setDescription(event.target.value)}/></label>
      </fieldset>
      <section className="gallery-picker" aria-label="选择画廊作品">
        <div className="gallery-picker-heading"><strong>选择要公开的作品</strong><small>最多 12 个 · Web 和 DSL 网页</small></div>
        <label className="gallery-search"><Search size={16}/><input aria-label="搜索可发布作品" placeholder="按作品名称搜索" value={query} onChange={event => setQuery(event.target.value)} disabled={busy}/></label>
        <div className="gallery-project-list">
          {visible.map(project => <label key={project.id} className="gallery-project-choice">
            <input type="checkbox" aria-label={`收录：${project.name}`} checked={!!selected[project.id]} disabled={busy || (!selected[project.id] && choices.length >= 12)} onChange={event => event.target.checked ? check(project) : remove(project.id)}/>
            <span>{project.name}</span><small>{project.dimension.toUpperCase()}</small>
          </label>)}
          {!visible.length && <p>{webProjects.length ? '没有匹配的作品，试试其他名称。' : '还没有 Web 或 DSL 项目。'}</p>}
        </div>
      </section>
      <div className="gallery-selected">
        {choices.map(item => <fieldset key={item.project.id} className="gallery-entry" disabled={busy} data-gallery-project={item.project.id}>
          <legend>{item.project.name}</legend>
          {item.info ? <>
            <div className="gallery-entry-meta"><span className={'status-chip ' + (item.info.accepted ? 'good' : 'warn')}>{item.info.accepted ? '当前版本已有验收记录' : '草稿 · 请实际试玩后发布'}</span><small>版本 {item.info.current_revision.slice(0, 12)}</small></div>
            <label>公开内容<select aria-label={`${item.project.name}的公开范围`} value={item.scope} onChange={event => change(item.project.id, { scope: event.target.value as 'trial' | 'full' })}>
              {item.project.engine !== 'dsl' && <option value="trial" disabled={!item.info.trial}>免费试玩版{!item.info.trial ? '（尚未制作）' : ''}</option>}
              <option value="full">完整游戏免费公开</option>
            </select></label>
            <label>公开简介（选填）<textarea aria-label={`${item.project.name}的公开简介`} placeholder="告诉朋友怎么玩、有什么乐趣" value={item.description} rows={2} maxLength={600} onChange={event => change(item.project.id, { description: event.target.value })}/></label>
            {!publicationIssues(item.info, item.scope).length && <CoverPicker compact pid={item.project.id} name={item.project.name} revision={item.info.current_revision} value={item.cover} onChange={cover => change(item.project.id, { cover })}/>}
            {publicationIssues(item.info, item.scope).map(issue => <p className="job-error" key={issue}>{issue}</p>)}
          </> : item.error ? <p className="job-error" role="alert">{item.error}</p> : <p role="status">正在检查作品版本…</p>}
          <div className="gallery-entry-actions"><button type="button" className="text-button" onClick={() => check(item.project)}>重新检查</button><button type="button" className="text-button" aria-label={`移除：${item.project.name}`} onClick={() => remove(item.project.id)}>移出画廊</button></div>
        </fieldset>)}
      </div>
      {choices.length > 0 && <label className="publish-confirm"><input type="checkbox" checked={confirmed} disabled={!ready || busy} onChange={event => setConfirmed(event.target.checked)}/>确认所选作品、名称与简介可以公开；完整游戏免费公开后，访客无需付款。</label>}
      {error && <div role="alert"><p className="job-error">{error}</p><button type="button" className="text-button" disabled={busy} onClick={() => choices.forEach(item => check(item.project))}>重新检查所选作品</button></div>}
      {exported && <div className="publish-result" role="status"><strong>画廊部署包已下载，等待部署</strong><p>解压后将整个 site 文件夹部署到静态托管或自己的服务器。README 提供本机预览、Docker 部署和更新说明。</p><p>部署后用另一台设备检查画廊和每个游戏，再把地址分享给朋友。</p></div>}
      <p className="publish-help">当前导出固定版本的作品集，不会自动上传或生成公网链接。每个游戏最多 128 MiB，画廊总资源最多 256 MiB。</p>
    </div>
  </Modal>
}
