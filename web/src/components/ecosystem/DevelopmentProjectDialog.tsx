import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, FolderInput, LoaderCircle, Search, Sparkles, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { developmentApi } from '../../development-api'
import { DEVELOPMENT_LABELS } from '../../development'
import type { DevelopmentDraft, DevelopmentKind, DevelopmentProjectSource } from '../../development'
import type { Project } from '../../types'
import { useMeta } from '../../meta'
import Modal from '../shared/Modal'
import { developmentIcons } from './DevelopmentLibrary'
import { Failure, Field, Loading, Toggle } from '../settings/controls'

type Props = { initialKind?: DevelopmentKind; onClose: () => void; onCreated: (draft: DevelopmentDraft, refine: boolean) => void }
const descriptions = { skill: '沉淀制作步骤与检查方法', expert: '复用专家组合与任务分工', plugin: '打包方法、检查与画布模板' }

export default function DevelopmentProjectDialog({ initialKind, onClose, onCreated }: Props) {
  const { llm, engines } = useMeta()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState('')
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState<DevelopmentKind>(initialKind ?? 'skill')
  const [name, setName] = useState('')
  const [focus, setFocus] = useState('')
  const [refine, setRefine] = useState(false)
  const [source, setSource] = useState<DevelopmentProjectSource | null>(null)
  const [loading, setLoading] = useState(true)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [listError, setListError] = useState('')
  const [sourceError, setSourceError] = useState('')
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [previewRetry, setPreviewRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  const request = useRef({ key: '', id: '' })

  useEffect(() => {
    let active = true
    setLoading(true); setListError('')
    void api.projects().then(rows => {
      if (!active) return
      setProjects(rows)
      setProjectId(current => rows.some(project => project.id === current) ? current : rows[0]?.id ?? '')
    }).catch(failure => { if (active) setListError(errMsg(failure)) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [retry])

  useEffect(() => {
    setSource(null); setSourceError(''); setError('')
    if (!projectId) { setPreviewLoading(false); return }
    let active = true
    setPreviewLoading(true)
    void developmentApi.projectSource(projectId).then(value => { if (active) setSource(value) })
      .catch(failure => { if (active) setSourceError(errMsg(failure)) })
      .finally(() => { if (active) setPreviewLoading(false) })
    return () => { active = false }
  }, [projectId, previewRetry])

  const selected = projects.find(project => project.id === projectId)
  const matching = projects.filter(project => `${project.name} ${project.description} ${project.engine}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  const close = () => { if (!sending.current) onClose() }
  const submit = async () => {
    if (sending.current || !selected || !source || source.project_id !== projectId || previewLoading || loading) return
    const value = { project_id: projectId, kind, name: name.trim(), focus: focus.trim() }
    const key = JSON.stringify(value)
    if (request.current.key !== key) request.current = { key, id: crypto.randomUUID() }
    sending.current = true; setBusy(true); setError('')
    try { onCreated(await developmentApi.fromProject({ ...value, request_id: request.current.id }), refine && !!llm?.configured) }
    catch (failure) { setError(errMsg(failure)) }
    finally { sending.current = false; setBusy(false) }
  }

  return <Modal wide className="development-convert" title={<span><FolderInput size={19}/>从项目提炼能力</span>} onClose={close} footer={<>
    <button className="btn" disabled={busy} onClick={close}>取消</button>
    <button className="btn primary" disabled={busy || loading || previewLoading || !source || !selected || !!sourceError || !!listError} onClick={() => void submit()}>{busy ? <LoaderCircle className="spin" size={15}/> : refine && llm?.configured ? <Sparkles size={15}/> : <ArrowRight size={15}/>}{busy ? '正在创建草稿…' : refine && llm?.configured ? '创建并 AI 提炼' : '创建转换草稿'}</button>
  </>}>
    <p className="development-convert-intro">把项目里的制作经验，变成下一次创作可用的 Skill、专家预设或插件包。</p>
    <fieldset disabled={busy} className="development-editor development-convert-fields">
      <div className="development-section-label"><h3><span className="development-flow-index">1</span>选择来源项目</h3><small>{projects.length} 个游戏项目</small></div>
      {loading ? <Loading/> : listError ? <Failure error={listError} retry={() => setRetry(value => value + 1)}/> : !projects.length ? <div className="development-convert-empty"><FolderInput size={26}/><strong>还没有可转换的游戏项目</strong><p>先在「项目」中创建或导入一个工程，再来提炼制作方法。</p></div> : <>
        <div className="development-search"><Search size={15}/><input aria-label="搜索来源项目" placeholder="搜索项目名称、描述或引擎…" value={query} onChange={event => setQuery(event.target.value)}/>{query && <button aria-label="清除来源项目搜索" onClick={() => setQuery('')}><X size={14}/></button>}</div>
        <div className="development-source-options" role="radiogroup" aria-label="来源游戏项目">{matching.map(project => <label className={projectId === project.id ? 'selected' : ''} key={project.id}>
          <input type="radio" name="development-source-project" value={project.id} checked={projectId === project.id} onChange={() => setProjectId(project.id)}/>
          <span><strong>{project.name}</strong><small>{engines.find(engine => engine.id === project.engine)?.name ?? project.engine} · {project.dimension.toUpperCase()}{project.description ? ` · ${project.description}` : ''}</small></span>{projectId === project.id && <Check size={15}/>}</label>)}
          {!matching.length && <p className="pref-hint">没有匹配的项目，试试其他关键词。</p>}
        </div>
      </>}

      <div className="development-section-label"><h3><span className="development-flow-index">2</span>选择要沉淀的能力</h3></div>
      <div className="development-convert-types" aria-label="转换资源类型">{(['skill', 'expert', 'plugin'] as const).map(value => {
        const Icon = developmentIcons[value]
        return <button type="button" key={value} className={`kind-${value}`} aria-pressed={kind === value} aria-label={`转为${value === 'skill' ? ' Skill' : DEVELOPMENT_LABELS[value]}`} onClick={() => setKind(value)}><Icon size={20}/><strong>{DEVELOPMENT_LABELS[value]}</strong><small>{descriptions[value]}</small></button>
      })}</div>
      <Field label="资源名称" hint="留空会根据项目名称和资源类型自动命名。"><input aria-label="转换资源名称" maxLength={80} value={name} onChange={event => setName(event.target.value)} placeholder={selected ? `${selected.name} · ${DEVELOPMENT_LABELS[kind]}` : '选择项目后自动生成名称'}/></Field>
      <Field label="提炼重点（选填）"><textarea aria-label="项目提炼重点" rows={2} maxLength={1000} value={focus} onChange={event => setFocus(event.target.value)} placeholder="例如：保留手机触控适配方法，整理程序与 QA 的交接流程。"/></Field>

      {previewLoading && <p className="development-source-loading" role="status"><LoaderCircle className="spin" size={14}/>正在读取项目资料…</p>}
      {sourceError && <Failure error={sourceError} retry={() => setPreviewRetry(value => value + 1)}/>}
      {source && <div className="development-source-preview"><strong>提炼资料 · {source.name}</strong><div><span><b>{source.run_count}</b> 次任务记录</span><span><b>{source.task_count}</b> 项专家任务</span><span><b>{source.canvas_count}</b> 个可复用画布节点</span></div>
        <p>{kind === 'plugin' ? '生成制作方法与复用检查两个 Skill，并提取规则文字、默认数值和描述作为画布模板。' : kind === 'expert' ? '提取项目中的专家分工，按项目引擎补齐必要成员。' : '根据项目目标与近期任务，整理适用场景、制作步骤和检查方法。'}</p>
        {!source.run_count && <p>这个项目尚无任务记录，将先根据项目目标生成可编辑的基础草稿。</p>}
        {source.warnings.map(warning => <p key={warning}>{warning}</p>)}
        <details><summary>查看来源材料</summary><pre>{source.context}</pre></details>
      </div>}
      <Toggle label="同时使用 AI 深度提炼" hint={llm?.configured ? `由 ${llm.model} 进一步整理方法与分工，调用记录会保存在草稿中。` : '可先创建结构化草稿，再配置模型继续完善。'} checked={refine} disabled={!llm?.configured || busy} onChange={setRefine}/>
      {error && <Failure error={error}/>}
    </fieldset>
  </Modal>
}
