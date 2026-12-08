import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, Layers, LoaderCircle, Plus, RefreshCw, Sparkles, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { templateApi, templateSize, type GameTemplate, type TemplateFields, type TemplateSources } from '../../template-api'
import type { Project, WorkspaceSkillFields } from '../../types'
import { fmtRelative } from '../../ui'
import Modal from '../shared/Modal'
import './game-templates.css'

export default function TemplateDialog({ project, onClose, onSaved }: {
  project: Project; onClose: () => void; onSaved: (template: GameTemplate) => void
}) {
  const [sources, setSources] = useState<TemplateSources | null>(null)
  const [versionId, setVersionId] = useState('')
  const [fields, setFields] = useState<TemplateFields>({ name: `${project.name.slice(0, 72)} · 模板`, description: '', instructions: '', tags: [], customizations: [] })
  const [selectedSkills, setSelectedSkills] = useState<string[]>([])
  const [skillDraft, setSkillDraft] = useState<WorkspaceSkillFields | null>(null)
  const [candidateSaved, setCandidateSaved] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [skillNotice, setSkillNotice] = useState('')
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const load = useCallback(async () => {
    setError('')
    try {
      const result = await templateApi.sources(project.id)
      if (!mounted.current) return
      setSources(result)
      setVersionId(current => result.versions.some(version => version.id === current) ? current : result.versions[0]?.id ?? '')
      setSelectedSkills(current => current.filter(id => result.skills.some(skill => skill.id === id)))
    } catch (e) { if (mounted.current) setError(errMsg(e)) }
  }, [project.id])
  useEffect(() => { void load() }, [load])
  const version = sources?.versions.find(item => item.id === versionId)
  const selection = version ? { source_version_id: version.id, expected_revision: version.revision } : null
  const act = async (name: string, action: () => Promise<void>) => {
    if (busy) return
    setBusy(name); setError('')
    try { await action() } catch (e) { if (mounted.current) setError(errMsg(e)) }
    finally { if (mounted.current) setBusy('') }
  }
  const generate = () => act('template', async () => {
    if (!selection) return
    const result = await templateApi.draft(project.id, selection)
    if (!mounted.current) return
    setFields(result.draft)
    setNotice(`已参考 ${result.coverage.files_read.length}/${result.coverage.total_files} 个工程文件的节选与验收记录。请检查草稿中的用途、依赖和改造项。`)
  })
  const distill = () => act('skill', async () => {
    if (!version?.run_id) return
    const result = await api.distillSkill(project.id, version.run_id)
    if (!mounted.current) return
    setCandidateSaved(false)
    setSkillDraft(result.draft ? { engines: [project.engine], enabled: true, ...result.draft, activation: 'on_demand', source_run_id: result.source_run_id } : null)
    setSkillNotice(result.reason)
  })
  const saveCandidate = () => act('candidate', async () => {
    if (!skillDraft) return
    await api.createSkillCandidate(project.id, skillDraft)
    if (mounted.current) {
      setCandidateSaved(true)
      setSkillNotice('候选已保存。到「工作空间 → 候选技能与发布」评测并发布后，重新保存模板时可关联该 Skill；当前不会随模板启用。')
    }
  })
  const save = () => act('save', async () => {
    if (!selection || !sources) return
    const skills = sources.skills.filter(skill => selectedSkills.includes(skill.id)).map(skill => ({ id: skill.id, version: skill.version }))
    const saved = await templateApi.create(project.id, { ...fields, ...selection, skills })
    if (mounted.current) onSaved(saved)
  })
  const addCustomization = () => {
    let index = 1
    while (fields.customizations.some(item => item.key === `option_${index}`)) index++
    setFields({ ...fields, customizations: [...fields.customizations, { key: `option_${index}`, label: '', description: '', default_value: '' }] })
  }
  const canSave = !!selection && fields.name.trim() && fields.description.trim() && fields.customizations.every(item => item.label.trim())

  return <Modal wide className="template-modal" title={<><Layers size={19}/>保存为创作模板</>} onClose={() => { if (!busy) onClose() }} footer={<>
    <span className="muted">保存到本机创作库，可从首页再次使用。</span>
    <button onClick={onClose} disabled={!!busy}>取消</button>
    <button className="primary" disabled={!!busy || !canSave} onClick={save}>{busy === 'save' ? <LoaderCircle size={15} className="spin"/> : <Layers size={15}/>}保存模板</button>
  </>}>
    <div className="template-editor">
      {error && <p className="template-error" role="alert">{error}<button type="button" className="text-button" disabled={!!busy} onClick={load}>刷新来源</button></p>}
      {!sources ? !error && <p role="status">正在读取可复用版本…</p> : !sources.versions.length ? <div className="template-empty">
        <Layers size={28}/><strong>先完成一个通过验收的版本</strong>
        <p>制作完成并通过 QA 后，这里会列出可保存的工程快照。你可以在「版本历史」查看当前记录。</p>
        <button onClick={load}><RefreshCw size={15}/>重新检查</button>
      </div> : <>
        <fieldset disabled={!!busy}>
          <label>来源版本<select value={versionId} onChange={event => {
            setVersionId(event.target.value); setSkillDraft(null); setCandidateSaved(false); setSkillNotice(''); setNotice('')
            setFields(current => ({ ...current, description: '', instructions: '', customizations: [] }))
          }}>{sources.versions.map(item => <option key={item.id} value={item.id}>{item.label} · {fmtRelative(item.created_at)} · {item.revision.slice(0, 8)}</option>)}</select></label>
          {version && <p className="template-source-note"><Check size={15}/>来源版本已验收 · {version.file_count} 个文件 · {templateSize(version.size)}。保存固定副本，原项目后续修改不会改变模板。</p>}
          {sources.total_versions > sources.versions.length && <small className="muted">显示最近 {sources.versions.length} 个已验收版本。</small>}
          <div className="template-action-row"><button type="button" onClick={generate}><Sparkles size={15}/>{busy === 'template' ? '正在整理…' : 'AI 整理模板说明'}</button><small className="muted">调用一次模型，也可直接手动填写。</small></div>
          {notice && <p className="template-notice" role="status">{notice}</p>}
          <label>模板名称<input value={fields.name} maxLength={80} onChange={event => setFields({ ...fields, name: event.target.value })}/></label>
          <label>模板用途<textarea rows={2} value={fields.description} maxLength={1000} placeholder="适合制作什么游戏，哪些内容可以直接复用？" onChange={event => setFields({ ...fields, description: event.target.value })}/></label>
          <label>复用与验收说明<textarea rows={4} value={fields.instructions} maxLength={4000} placeholder="需要哪些工具、哪些步骤可以复用、改造后应检查什么？" onChange={event => setFields({ ...fields, instructions: event.target.value })}/></label>
          <label>标签<input value={fields.tags.join('，')} placeholder="最多 6 个，用逗号分隔" onChange={event => setFields({ ...fields, tags: event.target.value.split(/[,，、]/).slice(0, 6) })}/></label>
          <div className="template-section-title"><strong>可改造项</strong><button type="button" disabled={fields.customizations.length >= 8} onClick={addCustomization}><Plus size={14}/>添加改造项</button></div>
          <small className="muted">例如主题、角色和难度。创建新项目时填写，若境会整理为后续修改需求。</small>
          {fields.customizations.map((item, index) => <div className="template-customization" key={item.key}>
            <div className="template-action-row"><strong>改造项 {index + 1}</strong><button type="button" className="icon-button" aria-label={`移除改造项 ${index + 1}`} onClick={() => setFields({ ...fields, customizations: fields.customizations.filter(value => value.key !== item.key) })}><X size={15}/></button></div>
            <div className="template-form-grid">
              <label>改造项名称<input maxLength={40} value={item.label} onChange={event => setFields({ ...fields, customizations: fields.customizations.map(value => value.key === item.key ? { ...value, label: event.target.value } : value) })}/></label>
              <label>原游戏设定<input maxLength={300} value={item.default_value} onChange={event => setFields({ ...fields, customizations: fields.customizations.map(value => value.key === item.key ? { ...value, default_value: event.target.value } : value) })}/></label>
            </div>
            <label>修改提示<input maxLength={200} value={item.description} onChange={event => setFields({ ...fields, customizations: fields.customizations.map(value => value.key === item.key ? { ...value, description: event.target.value } : value) })}/></label>
          </div>)}
          <div className="template-section-title"><strong>关联项目 Skill</strong><button type="button" onClick={load}><RefreshCw size={14}/>刷新</button></div>
          <small className="muted">选中的方法会保存当前版本。复制到新项目后按需加载，仍需验证其在新需求上的效果。</small>
          {!sources.skills.length && <p className="muted">这个项目还没有已保存的 Skill。</p>}
          {sources.skills.map(skill => <label className="template-checkbox" key={skill.id}><input type="checkbox" checked={selectedSkills.includes(skill.id)} onChange={event => setSelectedSkills(current => event.target.checked ? [...current, skill.id] : current.filter(id => id !== skill.id))}/><span><strong>{skill.name} · v{skill.version}</strong><small>{skill.description}{!skill.enabled ? '（当前停用）' : ''}</small></span></label>)}
          {version?.run_id && <div className="template-action-row"><button type="button" onClick={distill}><Sparkles size={15}/>{busy === 'skill' ? '正在提炼…' : '从这次制作提炼 Skill'}</button><small className="muted">调用一次模型，生成待评测的方法草稿。</small></div>}
        </fieldset>
        {skillNotice && <p className="template-notice" role="status">{skillNotice}</p>}
        {skillDraft && <fieldset disabled={!!busy || candidateSaved} className="template-skill-draft">
          <strong>Skill 草稿</strong>
          <label>技能名称<input value={skillDraft.name} maxLength={80} onChange={event => setSkillDraft({ ...skillDraft, name: event.target.value })}/></label>
          <label>适用场景<input value={skillDraft.description} maxLength={300} onChange={event => setSkillDraft({ ...skillDraft, description: event.target.value })}/></label>
          <label>方法与检查点<textarea rows={5} value={skillDraft.instructions} maxLength={8000} onChange={event => setSkillDraft({ ...skillDraft, instructions: event.target.value })}/></label>
          <button type="button" onClick={saveCandidate} disabled={!skillDraft.name.trim() || !skillDraft.description.trim() || !skillDraft.instructions.trim()}>{candidateSaved ? <Check size={15}/> : <Plus size={15}/>} {candidateSaved ? '已保存候选' : '保存为 Skill 候选'}</button>
        </fieldset>}
      </>}
    </div>
  </Modal>
}
