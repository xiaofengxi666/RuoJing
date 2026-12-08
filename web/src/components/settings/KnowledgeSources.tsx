import { useConfirm } from '../shared/ConfirmDialog'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ExternalLink, FolderOpen, LoaderCircle, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { api, errMsg, fmtTime } from '../../api'
import type { KnowledgeProvider, KnowledgeSource, KnowledgeSourceFields, Project } from '../../types'
import { useMeta } from '../../meta'
import DirectoryField from '../shared/DirectoryField'
import Modal from '../shared/Modal'
import { Failure, Field, useUnsaved } from './controls'

const blank = (): KnowledgeSourceFields => ({ name: '', provider: 'local', root_dir: '', url: '', ref: '', subdir: '', article_urls: [], author_url: '', max_articles: 20, app_id: '', app_secret: '', token: '', interval_seconds: 0, project_id: null, roles: [], engines: [], tags: [], auto_publish: false, use_enabled: true })
const providers: Record<KnowledgeProvider, string> = { local: '本地文件夹', github: 'GitHub', juejin: '稀土掘金', atomgit: 'AtomGit', feishu: '飞书文档' }
const intervals = [[0, '仅手动'], [900, '每 15 分钟'], [3600, '每小时'], [21600, '每 6 小时'], [86400, '每天'], [604800, '每周']] as const
const intervalOptions = intervals.map(([value, name]) => <option key={value} value={value}>{name}</option>)

const wikiVersions: Record<string, [string, string][]> = {
  godot: [['4.6', '4.6'], ['4.7', '4.7 开发快照'], ['3.6', '3.6']],
  blender: [['4.5', '4.5 LTS'], ['5.3', '5.3 开发快照']],
  unreal: [['5.8', '5.8'], ['5.6', '5.6'], ['5.4', '5.4']],
  cocos: [['3.8', '3.8 LTS'], ['4.0', '4.0 LTS'], ['2.4', '2.4']],
  unity: [['6000.3', '6.3 LTS'], ['6000.0', '6.0 LTS'], ['2022.3', '2022.3 LTS']],
}

function GameWiki() {
  const [platform, setPlatform] = useState('godot')
  const [version, setVersion] = useState(wikiVersions.godot[0][0])
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.searchGameWiki>> | null>(null)
  const [error, setError] = useState('')
  const search = async () => {
    if (!query.trim() || busy) return
    setBusy(true)
    setError('')
    setResult(null)
    try { setResult(await api.searchGameWiki(query.trim(), platform, version)) }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <section className="knowledge-wiki" aria-label="游戏开发云端知识库">
    <a href="https://atomgit.com/xiaofengxi/RuoJing-wiki" target="_blank" rel="noreferrer">浏览游戏开发知识库 <ExternalLink size={13}/></a>
    <form role="search" onSubmit={e => { e.preventDefault(); void search() }}>
      <select aria-label="文档平台" value={platform} disabled={busy} onChange={e => { setPlatform(e.target.value); setVersion(wikiVersions[e.target.value][0][0]); setResult(null); setError('') }}>
        <option value="godot">Godot</option><option value="blender">Blender</option><option value="unreal">Unreal Engine</option>
        <option value="cocos">Cocos Creator</option><option value="unity">Unity</option>
      </select>
      <select aria-label="文档版本" value={version} disabled={busy} onChange={e => { setVersion(e.target.value); setResult(null); setError('') }}>
        {wikiVersions[platform].map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select>
      <input aria-label="游戏开发文档关键词" placeholder="搜索制作主题或 API 名称" value={query} maxLength={200} disabled={busy} onChange={e => setQuery(e.target.value)}/>
      <button type="submit" className="btn small" disabled={busy || !query.trim()}>{busy ? '查询中…' : '搜索云端 Wiki'}</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && (result.results.length ? <ul aria-label="云端 Wiki 搜索结果">{result.results.map(hit => <li key={hit.url}>
      <a href={hit.url} target="_blank" rel="noreferrer">{hit.title}</a>
      <p>{hit.excerpt}</p>
    </li>)}</ul> : <p role="status">没有找到相关文档。</p>)}
  </section>
}

export default function KnowledgeSources({ projects, onChange }: { projects: Project[]; onChange: () => void }) {
  const confirm = useConfirm()
  const { roles, engines } = useMeta()
  const [sources, setSources] = useState<KnowledgeSource[]>([])
  const [form, setForm] = useState<KnowledgeSourceFields | null>(null)
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [busy, setBusy] = useState('')
  const [syncing, setSyncing] = useState('')
  const [credential, setCredential] = useState<{ source: KnowledgeSource; token: string; app_id: string; app_secret: string } | null>(null)
  const [juejinMode, setJuejinMode] = useState('articles')
  const [notice, setNotice] = useState('')
  const changed = useRef(onChange)
  const versions = useRef('')
  useEffect(() => { changed.current = onChange }, [onChange])
  const load = useCallback(async () => {
    const items = await api.knowledgeSources()
    const next = items.map(item => `${item.id}:${item.version}`).join('|')
    if (versions.current && versions.current !== next) changed.current()
    versions.current = next
    setSources(items)
  }, [])
  useEffect(() => { void load().catch(e => setError(errMsg(e))) }, [load])
  const running = sources.some(source => source.running)
  useEffect(() => {
    const timer = window.setInterval(() => { void load().catch(e => setError(errMsg(e))) }, running || syncing ? 1500 : 5000)
    return () => window.clearInterval(timer)
  }, [running, syncing, load])
  const dirty = !!form && (!!form.name || !!form.root_dir || !!form.url || !!form.article_urls.length || !!form.author_url || !!form.token || !!form.app_id || !!form.app_secret)
  useUnsaved(dirty || !!credential?.token || !!credential?.app_secret, true)
  const change = (patch: Partial<KnowledgeSourceFields>) => setForm(value => value ? { ...value, ...patch } : value)
  const close = async () => {
    if (busy || (dirty && !await confirm('放弃尚未添加的资料来源？'))) return
    setForm(null)
  }
  const act = async (source: KnowledgeSource, action: () => Promise<unknown>, message: string) => {
    setBusy(source.id); setError(''); setNotice('')
    try { await action(); setNotice(message); onChange() }
    catch (e) { setError(errMsg(e)) }
    finally { try { await load() } catch (e) { setError(errMsg(e)) }; setBusy('') }
  }
  const create = async () => {
    if (!form) return
    setBusy('create'); setFormError('')
    try {
      await api.createKnowledgeSource({ ...form, article_urls: form.article_urls.map(url => url.trim()).filter(Boolean) }); setForm(null); await load()
      setNotice('来源已添加，点击“立即同步”导入资料。')
    } catch (e) { setFormError(errMsg(e)) }
    finally { setBusy('') }
  }
  return <section className="knowledge-sources" aria-label="资料来源">
    <div className="knowledge-source-heading"><div><h3><FolderOpen size={18}/>资料来源 <small>{sources.length} 个来源</small></h3><p>从 GitHub、稀土掘金、AtomGit、飞书或本地资料持续积累制作知识，保留出处与版本。</p></div><button className="btn small" disabled={!!busy} onClick={() => { setForm(blank()); setJuejinMode('articles'); setFormError('') }}><Plus size={14}/>添加来源</button></div>
    <GameWiki/>
    {error && <Failure error={error} retry={() => { setError(''); void load().catch(e => setError(errMsg(e))) }}/>}
    {notice && <p className="pref-notice" role="status">{notice}</p>}
    {!sources.length && <p className="pref-hint">从策划案、美术规范或素材授权目录开始。首次同步默认生成草稿，发布后才用于任务。</p>}
    {sources.map(source => <article className="knowledge-source-card" key={source.id}>
      <header><div><strong>{source.name}</strong><span>{source.project_id ? projects.find(p => p.id === source.project_id)?.name || '原项目已删除' : '所有项目'} · {source.document_count} 篇知识</span></div><button className="icon-btn" title="移除来源并归档知识" aria-label={`移除来源 ${source.name}`} disabled={!!busy || source.running} onClick={async () => {
        if (await confirm(`移除「${source.name}」并归档该来源的知识？原始文件不受影响，已启动任务保留引用版本。`)) void act(source, () => api.deleteKnowledgeSource(source), '来源已移除，关联知识已归档。')
      }}><Trash2 size={14}/></button></header>
      <p className="knowledge-source-path">{providers[source.provider]} · {source.provider === 'local' ? source.root_dir : source.provider === 'juejin' ? source.author_url ? `${source.author_url} · 最近 ${source.max_articles} 篇` : `${source.article_urls.length} 篇指定公开文章` : source.provider === 'feishu' ? `${source.article_urls.length} 篇指定文档` : `${source.url} · ${source.ref || '默认分支'}${source.subdir ? ` / ${source.subdir}` : ''}`}</p>
      {(source.provider === 'juejin' || source.provider === 'feishu') && !source.author_url && <details className="knowledge-source-result"><summary>文档链接</summary>{source.article_urls.map(url => <p key={url}><a href={url} target="_blank" rel="noreferrer">{url}</a></p>)}</details>}
      {source.last_error && <Failure error={`最近同步未完成：${source.last_error}`}/>}
      <div className="knowledge-source-controls"><label><input type="checkbox" checked={source.use_enabled} disabled={!!busy || source.running} onChange={e => void act(source, () => api.patchKnowledgeSource(source, { use_enabled: e.target.checked }), '已更新新任务的资料使用范围。')}/>用于新任务</label><label><input type="checkbox" checked={source.auto_publish} disabled={!!busy || source.running} onChange={e => void act(source, () => api.patchKnowledgeSource(source, { auto_publish: e.target.checked }), '已更新新文档发布方式，现有知识状态保持不变。')}/>新文档自动发布</label><button className="btn small" disabled={!!busy || running} onClick={() => { setSyncing(source.id); void act(source, () => api.syncKnowledgeSource(source), `「${source.name}」同步完成，请查看本轮结果。`).finally(() => setSyncing('')) }}>{busy === source.id || source.running ? <LoaderCircle size={14} className="spin"/> : <RefreshCw size={14}/>} {busy === source.id || source.running ? '处理中…' : '立即同步'}</button>
        {(source.running || syncing === source.id) && <button className="btn small" onClick={() => void api.stopKnowledgeSource(source).then(() => setNotice('已请求停止同步，正在结束本轮读取。')).catch(e => setError(errMsg(e)))}>停止同步</button>}
      </div>
      <div className="knowledge-source-controls"><label>自动同步 <select aria-label={`${source.name} 自动同步`} value={source.interval_seconds} disabled={!!busy || source.running} onChange={e => void act(source, () => api.patchKnowledgeSource(source, { interval_seconds: Number(e.target.value) }), '已更新同步频率。')}>{!intervals.some(([value]) => value === source.interval_seconds) && <option value={source.interval_seconds}>每 {source.interval_seconds / 60} 分钟</option>}{intervalOptions}</select></label>
        {(source.provider === 'github' || source.provider === 'atomgit' || source.provider === 'feishu') && <button className="btn small" disabled={!!busy || source.running} onClick={() => setCredential({ source, token: '', app_id: source.app_id || '', app_secret: '' })}>{source.provider === 'feishu' ? '配置飞书凭据' : source.has_token ? '更新访问令牌' : '配置访问令牌'}</button>}
      </div>
      {source.next_sync_at && <p className="pref-hint">下次同步：{fmtTime(source.next_sync_at)} · 应用运行期间执行，重启后补做一次到期同步。</p>}
      {source.last_status === 'cancelled' && <p className="pref-hint">最近一次同步已停止，已有知识保留。</p>}
      {source.last_result && <div className="knowledge-source-result"><p>最近同步：{fmtTime(source.last_result.at)} · 新增 {source.last_result.created} 篇 · 更新 {source.last_result.updated} 篇 · 未变化 {source.last_result.unchanged} 个文件{source.last_result.detached > 0 && ` · 已停止同步 ${source.last_result.detached} 个文件`}{!!source.last_result.retained && ` · 保留窗口外 ${source.last_result.retained} 篇`}</p>
        {source.last_result.issues.length > 0 && <details open><summary>{source.last_result.issues.length} 个文件需要处理，相关知识暂不用于新任务</summary>{source.last_result.issues.map(issue => <div className="knowledge-source-issue" key={issue.path}><strong>{issue.path}</strong><p>{issue.message}</p><div>
          {issue.kind === 'conflict' && <button className="btn small" disabled={!!busy || running} onClick={async () => {
            if (await confirm(`用「${issue.path}」的源文件创建知识新版本？当前知识修改保留在修订历史中。`)) void act(source, () => api.resolveKnowledgeSource(source, issue.path, 'use_source'), '已按源文件更新，旧版保留在修订历史中。')
          }}>采用源文件</button>}
          <button className="btn small" disabled={!!busy || running} onClick={async () => {
            if (await confirm(`保留「${issue.path}」的已有知识，并停止同步此文件？已有已发布知识将恢复用于新任务。`)) void act(source, () => api.resolveKnowledgeSource(source, issue.path, 'keep_local'), '已保留知识并停止同步此文件。')
          }}>保留知识并停止同步此文件</button>
        </div></div>)}</details>}
      </div>}
      {source.detached_paths.length > 0 && <details className="knowledge-source-result"><summary>{source.detached_paths.length} 个文件已停止同步</summary>{source.detached_paths.map(path => <div className="knowledge-source-issue" key={path}><strong>{path}</strong><div><button className="btn small" disabled={!!busy || running} onClick={() => void act(source, () => api.resolveKnowledgeSource(source, path, 'resume'), '文件已重新纳入同步，点击“立即同步”检查最新变化。')}>重新纳入同步</button></div></div>)}</details>}
    </article>)}
    {!!sources.length && <p className="pref-hint">手动或定时同步，不调用模型。关闭“用于新任务”仍可同步和阅读。在任务输入区的“+”菜单中可为本次任务开启知识库。已启动任务继续使用原版本。</p>}
    {form && <Modal wide title="添加资料来源" onClose={close} footer={<><button className="btn" disabled={!!busy} onClick={close}>取消</button><button className="btn primary" disabled={!!busy || !form.name.trim() || (form.provider === 'local' ? !form.root_dir.trim() : form.provider === 'feishu' || form.provider === 'juejin' ? !form.article_urls.some(url => url.trim()) && !form.author_url.trim() : !form.url.trim() || (form.provider === 'atomgit' && !form.ref.trim()))} onClick={() => void create()}>{busy ? '添加中…' : '添加来源'}</button></>}>
      {formError && <Failure error={formError}/>}<fieldset className="pref-fieldset" disabled={!!busy}>
        <Field label="来源名称"><input autoFocus maxLength={80} placeholder="例如：像素游戏制作资料" value={form.name} onChange={e => change({ name: e.target.value })}/></Field>
        <Field label="来源类型"><select value={form.provider} onChange={e => { setJuejinMode('articles'); change({ provider: e.target.value as KnowledgeProvider, token: '', app_id: '', app_secret: '', author_url: '', article_urls: [] }) }}>{Object.entries(providers).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></Field>
        {form.provider === 'local' ? <DirectoryField label="资料文件夹" value={form.root_dir} onChange={root_dir => change({ root_dir })} placeholder="选择资料文件夹或填写绝对路径" hint="包含子文件夹中的 UTF-8 Markdown/TXT；跳过隐藏目录、依赖和构建产物。每个来源最多 200 个文件，单文件不超过 512 KB。"/> : form.provider === 'juejin' ? <>
          <Field label="掘金采集范围"><select value={juejinMode} onChange={e => { setJuejinMode(e.target.value); change({ author_url: '', article_urls: [] }) }}><option value="articles">指定公开文章</option><option value="author">作者主页的最近文章</option></select></Field>
          {juejinMode === 'author' ? <><Field label="掘金作者主页"><input value={form.author_url} placeholder="https://juejin.cn/user/用户编号/posts" onChange={e => change({ author_url: e.target.value })}/></Field><Field label="每轮最近文章数量（1–100）"><input type="number" min={1} max={100} value={form.max_articles} onChange={e => change({ max_articles: Number(e.target.value) })}/><p className="pref-hint">同步最近文章；已采集但不在本轮窗口内的文章会保留，暂不检查其后续更新或删除。</p></Field></> : <Field label="掘金公开文章链接（每行一个，最多 20 篇）"><textarea rows={5} value={form.article_urls.join('\n')} placeholder="https://juejin.cn/post/文章编号" onChange={e => change({ article_urls: e.target.value.split('\n') })}/></Field>}
          <p className="pref-hint">只读取公开文字正文与链接。登录、验证或付费内容会提示无法读取。</p>
        </> : form.provider === 'feishu' ? <>
          <Field label="飞书文档链接（每行一个，最多 20 篇）"><textarea rows={4} value={form.article_urls.join('\n')} placeholder="https://租户.feishu.cn/docx/文档编号 或 /wiki/节点编号" onChange={e => change({ article_urls: e.target.value.split('\n') })}/></Field>
          <Field label="飞书 App ID"><input value={form.app_id} autoComplete="off" onChange={e => change({ app_id: e.target.value })}/></Field>
          <Field label="飞书 App Secret"><input type="password" autoComplete="new-password" value={form.app_secret || ''} onChange={e => change({ app_secret: e.target.value })}/></Field>
          <Field label="或使用访问令牌"><input type="password" autoComplete="new-password" value={form.token || ''} onChange={e => change({ token: e.target.value })}/></Field>
          <p className="pref-hint">使用自建应用的只读文档权限，并将文档授权给应用。wiki 链接还需知识库读取权限。优先使用应用凭据，每轮换取访问令牌；手填令牌过期后需更新。凭据保存在后端电脑，不提供给智能体。只采集 docx 文字，不含表格文件、图片或附件。</p>
        </> : <>
          <Field label="仓库首页链接"><input value={form.url} placeholder={`https://${form.provider === 'github' ? 'github.com' : 'atomgit.com'}/owner/repo`} onChange={e => change({ url: e.target.value })}/></Field>
          <Field label={form.provider === 'github' ? '分支或完整提交 SHA（留空使用默认分支）' : '分支或完整提交 SHA'}><input value={form.ref} placeholder="main / master" onChange={e => change({ ref: e.target.value })}/></Field>
          <Field label="资料子目录（可选）"><input value={form.subdir} placeholder="例如 docs/design，留空扫描仓库" onChange={e => change({ subdir: e.target.value })}/><p className="pref-hint">同步 UTF-8 Markdown/TXT，每个来源最多 200 个文件、单文件 512 KB；不执行仓库代码。</p></Field>
          <Field label={form.provider === 'atomgit' ? 'AtomGit 只读访问令牌' : 'GitHub 只读访问令牌（公开仓库可留空）'}><input type="password" autoComplete="new-password" value={form.token || ''} onChange={e => change({ token: e.target.value })}/><p className="pref-hint">令牌保存在后端电脑，不会提供给智能体。请仅授予所需仓库的读取权限。</p></Field>
        </>}
        <Field label="自动同步频率"><select value={form.interval_seconds} onChange={e => change({ interval_seconds: Number(e.target.value) })}>{intervalOptions}</select></Field>
        <Field label="适用项目"><select value={form.project_id || ''} onChange={e => change({ project_id: e.target.value || null })}><option value="">所有项目通用</option>{projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field>
        <Field label="适用专家（不选表示全部）"><div className="pref-checks">{roles.map(role => <label key={role.id}><input type="checkbox" checked={form.roles.includes(role.id)} onChange={e => change({ roles: e.target.checked ? [...form.roles, role.id] : form.roles.filter(id => id !== role.id) })}/>{role.name}</label>)}</div></Field>
        <Field label="适用引擎（不选表示全部）"><div className="pref-checks">{engines.map(engine => <label key={engine.id}><input type="checkbox" checked={form.engines.includes(engine.id)} onChange={e => change({ engines: e.target.checked ? [...form.engines, engine.id] : form.engines.filter(id => id !== engine.id) })}/>{engine.name}</label>)}</div></Field>
        <label className="knowledge-source-option"><input type="checkbox" checked={form.auto_publish} onChange={e => change({ auto_publish: e.target.checked })}/>新文档同步后自动发布，用于后续任务</label>
        <p className="pref-hint">默认导入为草稿，阅读确认后可在知识编辑器发布。长文会分为多篇知识并保留同一出处，原始文件不会被修改。</p>
      </fieldset>
    </Modal>}
    {credential && <Modal title={credential.source.provider === 'feishu' ? '配置飞书凭据' : '更新访问令牌'} onClose={async () => { if (!busy && ((!credential.token && !credential.app_secret) || await confirm('放弃尚未保存的凭据？'))) setCredential(null) }} footer={<>
      <button className="btn" disabled={!!busy} onClick={async () => { if (await confirm('清除保存的凭据？需要授权的来源将无法继续同步。')) void act(credential.source, () => api.patchKnowledgeSource(credential.source, { token: '', app_id: '', app_secret: '' }).then(() => setCredential(null)), '已清除访问凭据。') }}>清除凭据</button>
      <button className="btn primary" disabled={!!busy || !(credential.token.trim() || (credential.app_id.trim() && credential.app_secret.trim()))} onClick={() => void act(credential.source, () => api.patchKnowledgeSource(credential.source, credential.source.provider === 'feishu' ? credential.app_secret ? { app_id: credential.app_id, app_secret: credential.app_secret, token: '' } : { token: credential.token, app_id: '', app_secret: '' } : { token: credential.token }).then(() => setCredential(null)), '已更新访问凭据。')}>保存凭据</button>
    </>}>{credential.source.provider === 'feishu' && <><Field label="飞书 App ID"><input value={credential.app_id} onChange={e => setCredential({ ...credential, app_id: e.target.value })}/></Field><Field label="新的飞书 App Secret"><input type="password" autoComplete="new-password" value={credential.app_secret} onChange={e => setCredential({ ...credential, app_secret: e.target.value })}/></Field></>}<Field label={credential.source.provider === 'feishu' ? '或使用新的访问令牌' : '新的只读访问令牌'}><input type="password" autoComplete="new-password" value={credential.token} onChange={e => setCredential({ ...credential, token: e.target.value })}/></Field><p className="pref-hint">已保存的密钥不会回显。只影响后续同步，已有知识保留。</p>{error && <Failure error={error}/>}</Modal>}
  </section>
}
