import { useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, CheckCircle2, ExternalLink, Info, LoaderCircle, RefreshCw, RotateCcw } from 'lucide-react'
import { version } from '../../../package.json'
import { UPDATE_RELEASE_PAGE, downloadPercent, formatDownloadSize, updateBusy, updateStatusText, type UpdateStatus } from '../../updates'
import Modal from '../shared/Modal'
import './updates.css'

function releaseDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', { hour12: false })
}

export default function UpdatesPage() {
  const bridge = window.ruojing?.updates
  const [status, setStatus] = useState<UpdateStatus | null>(null)
  const [source, setSource] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [connectionError, setConnectionError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmInstall, setConfirmInstall] = useState(false)
  const sequence = useRef(0)
  const mounted = useRef(false)
  const initialized = useRef(false)

  useEffect(() => {
    mounted.current = true
    if (!bridge) return () => { mounted.current = false }
    let disposed = false
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      const request = ++sequence.current
      try {
        const next = await bridge.status()
        if (disposed || request !== sequence.current) return
        setConnectionError('')
        setStatus(next)
        if (!initialized.current) { initialized.current = true; setSource(next.endpoint) }
      } catch (e) {
        if (!disposed && request === sequence.current) setConnectionError(String(e))
      } finally {
        if (!disposed) timer = setTimeout(() => void poll(), 1000)
      }
    }
    void poll()
    return () => { disposed = true; mounted.current = false; clearTimeout(timer); sequence.current++ }
  }, [bridge])

  const perform = async (action: () => Promise<UpdateStatus | void>, savedSource = false) => {
    if (pending) return
    setPending(true); setError(''); setNotice(''); sequence.current++
    try {
      const next = await action()
      if (!mounted.current) return
      sequence.current++
      if (next) {
        setStatus(next)
        if (savedSource) { setSource(next.endpoint); setNotice('更新源已保存，请重新检查更新。') }
      }
    } catch (e) {
      if (mounted.current) setError(String(e))
    } finally {
      if (mounted.current) setPending(false)
    }
  }

  const busy = pending || updateBusy(status?.phase)
  const dirty = status !== null && source.trim() !== status.endpoint
  const configured = !!status?.signature_configured && !!status.endpoint
  const canCheck = !!bridge && !!status && configured && !busy && !dirty
  const canDownload = canCheck && !!status.latest && (status.phase === 'available' || status.phase === 'error')
  const canInstall = !!bridge && !busy && !dirty && status?.phase === 'ready' && status.install_supported
  const percent = downloadPercent(status?.downloaded ?? 0, status?.total ?? null)
  const failure = error || connectionError || status?.error
  const showProgress = status?.phase === 'downloading' || status?.phase === 'ready' || status?.phase === 'installing'

  return <section className="updates-page" aria-labelledby="updates-title">
    <header className="updates-header">
      <div><div className="updates-eyebrow"><ArrowDownToLine size={14} />RUOJING UPDATES</div><h1 id="updates-title">应用更新</h1><p>获取若境的新功能与改进，让创作持续向前。</p></div>
      <div className="updates-actions">
        <button className="btn" disabled={!canCheck} onClick={() => void perform(() => bridge!.check())}>{status?.phase === 'checking' ? <LoaderCircle size={16} className="spin" /> : <RefreshCw size={16} />}检查更新</button>
        <button className="btn primary" disabled={!canDownload} onClick={() => void perform(() => bridge!.download())}><ArrowDownToLine size={16} />下载更新</button>
        <button className="btn" disabled={!canInstall} onClick={() => setConfirmInstall(true)}><RotateCcw size={16} />安装并重启</button>
        <a className="btn" href={UPDATE_RELEASE_PAGE} target="_blank" rel="noopener noreferrer" onClick={e => {
          if (window.ruojing?.openUrl) {
            e.preventDefault()
            window.ruojing.openUrl(UPDATE_RELEASE_PAGE).catch(error => setError(String(error)))
          }
        }}><ExternalLink size={16} />打开发行页面</a>
      </div>
    </header>

    {!bridge && <div className="updates-message"><Info size={18} /><p>{window.ruojing ? '当前桌面壳尚未包含更新模块，请先手动安装支持在线更新的新版客户端。' : '应用更新仅在若境桌面客户端中可用。浏览器中的源码版请拉取新版源码后重新构建并启动。'}</p></div>}
    {bridge && status && !status.signature_configured && <div className="updates-message"><Info size={18} /><p>此构建尚未启用在线更新。发布者配置更新签名并重新打包后，即可在这里检查和安装新版本。</p></div>}
    {bridge && status?.signature_configured && !status.endpoint && <div className="updates-message"><Info size={18} /><p>尚未设置更新源，请在下方填写发布者提供的更新清单地址。</p></div>}
    {bridge && status?.signature_configured && !status.install_supported && <div className="updates-message"><Info size={18} /><p>配置更新源后可检查和下载；安装并重启需要 Windows 正式安装版。</p></div>}
    {failure && <div className="updates-message is-error" role="alert"><Info size={18} /><p>{failure}</p></div>}

    <div className="updates-stats">
      <div><span>当前版本</span><strong>{status?.current_version ?? version}</strong><small>{bridge ? '桌面客户端' : 'Web 界面版本'}</small></div>
      <div><span>最新版本</span><strong>{status?.latest?.version ?? (status?.phase === 'current' ? status.current_version : '—')}</strong></div>
      <div><span>更新状态</span><strong role="status">{bridge ? (status ? updateStatusText(status) : '正在读取…') : '仅桌面版支持'}</strong></div>
      <div><span>发布时间</span><strong className="updates-date">{releaseDate(status?.latest?.published_at)}</strong></div>
    </div>

    {showProgress && <div className="updates-progress">
      <div><span>{status.phase === 'ready' ? <><CheckCircle2 size={17} />签名校验通过，等待安装</> : status.phase === 'installing' ? '正在准备安装并重启…' : '正在下载并校验更新包…'}</span><span>{formatDownloadSize(status.downloaded)}{status.total ? ` / ${formatDownloadSize(status.total)}` : ''}{percent !== undefined ? ` · ${percent}%` : ''}</span></div>
      <progress max={100} value={percent} aria-label="更新包下载进度" />
      <p>可以切换到其他页面继续使用。退出若境会清除本次下载，下次需要重新下载。</p>
    </div>}

    <section className="updates-card updates-notes" aria-labelledby="updates-notes-title">
      <h2 id="updates-notes-title">更新说明</h2>
      {status?.latest ? <div className="updates-release-notes">{status.latest.notes || '发布者未提供本次更新说明。'}</div> : <div className="updates-empty"><RefreshCw size={26} /><p>{status?.phase === 'current' ? '当前已是更新源提供的最新版本。' : '检查更新后，在这里查看新版本的变化。'}</p></div>}
    </section>

    <section className="updates-card" aria-labelledby="updates-source-title">
      <div className="updates-card-heading"><h2 id="updates-source-title">更新源配置</h2><button className="btn small" disabled={!bridge || !status || busy} onClick={() => void perform(() => bridge!.setSource(null), true)}><RotateCcw size={14} />恢复默认更新源</button></div>
      <form onSubmit={e => { e.preventDefault(); if (bridge && !busy) void perform(() => bridge.setSource(source.trim()), true) }}>
        <label htmlFor="updates-source">更新地址</label>
        <div className="updates-source-input"><input id="updates-source" type="url" value={source} disabled={!bridge || !status || busy} onChange={e => { setSource(e.target.value); setNotice('') }} placeholder="https://…/latest.json" aria-describedby="updates-source-help" spellCheck={false} /><button className="btn" type="submit" disabled={!bridge || !dirty || busy}>保存地址</button></div>
        <p id="updates-source-help" className="updates-hint">支持 AtomGit Release 页面或 HTTPS 更新清单地址。AtomGit 最新 Release 需要附带 latest.json；更换更新源后，需要重新检查并下载更新。</p>
        {dirty && <p className="updates-hint">地址有未保存的修改。</p>}
        {notice && <p className="updates-saved" role="status">{notice}</p>}
      </form>
    </section>

    {confirmInstall && <Modal title="安装更新并重启若境" onClose={() => setConfirmInstall(false)} footer={<><button className="btn" onClick={() => setConfirmInstall(false)}>稍后安装</button><button className="btn primary" disabled={!canInstall} onClick={() => { setConfirmInstall(false); void perform(() => bridge!.install()) }}>确认安装并重启</button></>}>
      <p>将安装若境 {status?.latest?.version}。若境和内置服务会关闭，正在执行的生成、构建或试玩任务会中断。</p><p>请先保存编辑内容并结束正在运行的任务。已有项目、设置和 API 配置保留在原数据目录中。</p>
    </Modal>}
  </section>
}
