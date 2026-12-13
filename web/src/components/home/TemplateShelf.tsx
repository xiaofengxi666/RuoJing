import { useConfirm } from '../shared/ConfirmDialog'
import { useCallback, useEffect, useState } from 'react'
import { CopyPlus, Layers, LoaderCircle, Play, RefreshCw, Search, Trash2 } from 'lucide-react'
import { errMsg } from '../../api'
import { useMeta } from '../../meta'
import { templateApi, templateSize, type GameTemplate } from '../../template-api'
import type { EngineId, Project } from '../../types'
import { engineShort, useToast } from '../../ui'
import Modal from '../shared/Modal'
import TemplateCover from './TemplateCover'
import './game-templates.css'

export function RemixDialog({ template, onClose, onCreated }: {
  template: GameTemplate; onClose: () => void; onCreated: (project: Project, prompt?: string) => void
}) {
  const { engines } = useMeta()
  const [engineId, setEngineId] = useState(template.engine)
  const engine = engines.find(item => item.id === engineId)
  const porting = engineId !== template.engine
  const dimension = porting && engine && !engine.dimensions.includes(template.dimension) ? engine.dimensions[0] : template.dimension
  const [name, setName] = useState(`${template.name.slice(0, 70)} · 新作品`)
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(template.customizations.map(item => [item.key, item.default_value])))
  const [changes, setChanges] = useState('')
  const [includeSkills, setIncludeSkills] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const create = async () => {
    if (busy) return
    setBusy(true); setError('')
    try {
      const result = await templateApi.remix(template.id, { name, target_engine: engineId, target_dimension: dimension, values, changes, include_skills: includeSkills })
      onCreated(result.project, result.prompt)
    } catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <Modal title={`使用模板：${template.name}`} className="template-modal" onClose={() => { if (!busy) onClose() }} footer={<>
    <button disabled={busy} onClick={onClose}>取消</button><button className="primary" disabled={busy || !name.trim()} onClick={create}>{busy ? <LoaderCircle size={15} className="spin"/> : <CopyPlus size={15}/>}创建独立项目</button>
  </>}>
    <div className="template-editor template-remix">
      <p>{template.description}</p>
      <p className="template-source-note">原版工程 · {engineShort(template.engine)} · {template.dimension.toUpperCase()} · {template.file_count} 个文件</p>
      <fieldset disabled={busy}>
        <label>新项目名称<input value={name} maxLength={80} onChange={event => setName(event.target.value)}/></label>
        <label>制作引擎<select value={engineId} onChange={event => setEngineId(event.target.value as EngineId)}>
          {!engines.some(item => item.id === template.engine) && <option value={template.engine}>{engineShort(template.engine)}（模板原引擎）</option>}
          {engines.map(item => <option key={item.id} value={item.id}>{item.name}{item.id === template.engine ? '（模板原引擎）' : ''}</option>)}
        </select></label>
        <p className="muted" role="status">{porting
          ? `将创建 ${engine?.name ?? engineShort(engineId)} 的 ${dimension.toUpperCase()} 起始工程。发送制作需求后，专家团会参考原版实现玩法。`
          : template.playable_options
            ? '送信目标和限时会直接应用到新项目，创建后即可试玩。'
            : '直接复制模板工程。填写改造要求后，可在新项目中发送给专家团。'}
          {dimension !== template.dimension && ` 当前引擎支持 ${dimension.toUpperCase()}，原版玩法将按此维度改编。`}
          {engine && !engine.available && ' 本机工具链就绪后可构建运行。'}</p>
        {template.customizations.map(item => {
          const choices = template.playable_options?.[item.key]
          const value = values[item.key] ?? ''
          const setValue = (next: string) => setValues(current => ({ ...current, [item.key]: next }))
          return <label key={item.key}>{item.label}
            {choices
              ? <select name={item.key} value={value} onChange={event => setValue(event.target.value)}>
                {choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
              </select>
              : <input value={value} maxLength={600} onChange={event => setValue(event.target.value)}/>}
            {item.description && <small className="muted">{item.description}</small>}
          </label>
        })}
        <label>其他改造要求<textarea rows={3} value={changes} maxLength={2000} placeholder="例如，把场景改为太空站，保留原有操作方式。" onChange={event => setChanges(event.target.value)}/></label>
        {!!template.skills.length && <label className="template-checkbox"><input type="checkbox" checked={includeSkills} onChange={event => setIncludeSkills(event.target.checked)}/><span><strong>复制关联的 {template.skills.length} 个 Skill</strong><small>{template.skills.map(skill => `${skill.name} v${skill.source_version}`).join('、')}，在新项目中按需加载。</small></span></label>}
      </fieldset>
      {template.instructions && <details className="template-instructions"><summary>查看复用与验收说明</summary><p>{template.instructions}</p></details>}
      {error && <p className="template-error" role="alert">{error}</p>}
    </div>
  </Modal>
}

export default function TemplateShelf({ busy, onCreated, onOpenAll }: { busy: boolean; onCreated: (project: Project, prompt?: string) => void; onOpenAll?: () => void }) {
  const confirm = useConfirm()
  const [templates, setTemplates] = useState<GameTemplate[] | null>(null)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState(false)
  const [remixing, setRemixing] = useState<GameTemplate | null>(null)
  const [previewed, setPreviewed] = useState<GameTemplate | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const [removing, setRemoving] = useState('')
  const notify = useToast()
  const load = useCallback(async () => {
    setError('')
    try { setTemplates(await templateApi.list()) } catch (e) { setError(errMsg(e)) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    let current = true
    setPreviewUrl(''); setPreviewError('')
    if (previewed) void templateApi.preview(previewed.id).then(result => {
      if (current) setPreviewUrl(result.url)
    }).catch(e => { if (current) setPreviewError(errMsg(e)) })
    return () => { current = false }
  }, [previewed, previewAttempt])
  const remove = async (template: GameTemplate) => {
    if (!await confirm(`移除模板「${template.name}」？原项目和已复制的新项目都会保留。`)) return
    setRemoving(template.id)
    try {
      await templateApi.remove(template.id)
      setTemplates(current => current?.filter(item => item.id !== template.id) ?? [])
      notify('模板已移除，已有项目保留。')
    } catch (e) { notify(errMsg(e)) }
    finally { setRemoving('') }
  }
  const matched = templates?.filter(item => `${item.name} ${item.description} ${item.tags.join(' ')} ${engineShort(item.engine)}`.toLowerCase().includes(query.trim().toLowerCase())) ?? []
  const compactLimit = onOpenAll ? 3 : 6
  const visible = expanded ? matched : matched.slice(0, compactLimit)

  return <section className="template-shelf" aria-label="游戏模板">
    <header className="template-shelf-heading">
      <h2>游戏模板</h2>
      {!onOpenAll && !!templates?.length && <label className="template-search">
        <Search size={15} aria-hidden="true"/>
        <input type="search" aria-label="搜索游戏模板" placeholder="搜索名称、标签或引擎" value={query} onChange={event => { setQuery(event.target.value); setExpanded(false) }}/>
      </label>}
      {onOpenAll ? (
        <button className="text-button" onClick={onOpenAll}>查看全部{templates?.length ? `（${templates.length}）` : ''}</button>
      ) : (
        <button className="text-button" onClick={load} aria-label="刷新我的模板"><RefreshCw size={14}/>刷新</button>
      )}
    </header>
    {error ? <p className="template-error" role="alert">{error}<button className="text-button" onClick={load}>重试</button></p> : templates === null ? <p className="muted" role="status">正在读取创作库…</p> : !templates.length ? <div className="template-shelf-empty"><Layers size={22} aria-hidden="true"/><span>项目通过验收后，可在项目页选择「保存为模板」。</span></div> : <>
      <div className="template-grid">{visible.map(template => <article className="template-card" key={template.id}>
        {template.cover_url && <div className="template-card-cover"><TemplateCover path={template.cover_url}/></div>}
        <div className="template-card-top"><span><Layers size={18}/>{engineShort(template.engine)} · {template.dimension.toUpperCase()}{template.is_builtin && <small className="template-origin">内置</small>}</span>{!template.is_builtin && <button className="icon-button" title={`移除模板「${template.name}」`} aria-label={`移除模板「${template.name}」`} disabled={!!removing || busy} onClick={() => void remove(template)}><Trash2 size={14}/></button>}</div>
        <h3>{template.name}</h3><p>{template.description}</p>
        <div className="template-tags">{template.tags.map(tag => <span key={tag}>{tag}</span>)}</div>
        <small className="muted">{template.file_count} 个文件 · {templateSize(template.size)}{template.skills.length ? ` · ${template.skills.length} 个 Skill` : ''}</small>
        <div className="template-card-actions">{template.engine === 'web' && <button disabled={busy || !!removing} aria-label={`试玩模板「${template.name}」`} onClick={() => setPreviewed(template)}><Play size={14}/>试玩</button>}
          <button className="primary" disabled={busy || !!removing} aria-label={`使用模板「${template.name}」`} onClick={() => setRemixing(template)}><CopyPlus size={14}/>使用模板</button></div>
      </article>)}</div>
      {!matched.length && <p className="muted">没有匹配的模板，试试其他名称或标签。</p>}
      {!onOpenAll && !expanded && matched.length > visible.length && <button className="text-button" onClick={() => setExpanded(true)}>查看全部 {matched.length} 个模板</button>}
    </>}
    {remixing && <RemixDialog key={remixing.id} template={remixing} onClose={() => setRemixing(null)} onCreated={(project, prompt) => {
      setRemixing(null)
      notify(prompt ? `${engineShort(project.engine)} 工程已创建，制作需求已填好。` : '独立项目已创建。')
      onCreated(project, prompt)
    }}/>}
    {previewed && <Modal wide title={previewed.name} className="template-modal" onClose={() => setPreviewed(null)} footer={<>
      <span className="muted">试玩固定版本，不创建新项目。</span><button className="primary" onClick={() => { setRemixing(previewed); setPreviewed(null) }}><CopyPlus size={15}/>使用这个模板</button>
    </>}><div className="template-preview">{previewUrl ? <iframe src={previewUrl} title={`${previewed.name}模板试玩`} sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer" allow="autoplay; fullscreen; gamepad" allowFullScreen/> : <p role="status">{previewError || '正在准备试玩…'}</p>}</div>
      <div className="template-action-row"><p className="muted">{previewed.controls ?? previewed.description}</p><button className="text-button" onClick={() => setPreviewAttempt(value => value + 1)}><RefreshCw size={14}/>重新加载</button></div>
    </Modal>}
  </section>
}
