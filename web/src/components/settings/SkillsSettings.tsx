import { useCallback, useEffect, useRef, useState } from 'react'
import { Blocks, Check, Copy, Download, ExternalLink, FileText, Plus, Search, Sparkles, Trash2, Upload, Zap } from 'lucide-react'
import { api, errMsg } from '../../api'
import { normalizeCapabilityId } from '../../capabilities'
import { useMeta } from '../../meta'
import { inSkillCategory, skillGalleryCategories, visibleSkillPacks } from '../../skill-packs'
import type { CapabilityCatalogItem, Skill, SkillActivation, SkillCapability, SkillFields } from '../../types'
import { CapabilityBadges, SkillCapabilityPicker } from '../CapabilityBindings'
import Modal from '../Modal'
import SkillVersions from '../SkillVersions'
import SkillHubExport from './SkillHubExport'
import SkillMarket from './SkillMarket'
import { Failure, Field, Loading, Toggle, useUnsaved } from './controls'
import './skills-memory.css'

const blank = (): SkillFields => ({ name: '', description: '', instructions: '', roles: [], engines: [], enabled: true, activation: 'on_demand', capabilities: [] })
const fields = (item: SkillFields): SkillFields => ({ name: item.name, description: item.description, instructions: item.instructions, roles: [...item.roles], engines: [...item.engines], enabled: item.enabled, activation: item.activation ?? 'on_demand', parameters: item.parameters, capabilities: item.capabilities ? item.capabilities.map(entry => ({ ...entry })) : [] })
const ACTIVATION_LABEL: Record<SkillActivation, string> = { always: '常驻', on_demand: '按需' }
const MAX_INSTRUCTIONS = 8000
const fingerprint = (item: SkillFields) => JSON.stringify({ ...fields(item), roles: [...item.roles].sort(), engines: [...item.engines].sort(), capabilities: [...(item.capabilities ?? [])].sort((a, b) => a.id.localeCompare(b.id)) })
const templates: (SkillFields & { label: string; hint: string })[] = [
  { ...blank(), label: '玩法策划', hint: '从创意到可执行的玩法方案', name: '我的玩法策划方法', description: '梳理核心循环、关卡规则与可验证的交付标准。', roles: ['producer', 'designer'], instructions: '# 触发场景\n需要将创意整理成可制作的游戏方案时使用。\n\n# 执行步骤\n1. 明确目标玩家、输入方式、核心循环和胜负条件。\n2. 拆分最小可玩版本与可选扩展，列出资源需求与依赖。\n3. 为每项核心玩法写出可实际检查的验收标准。\n\n# 交付物\n提供玩法说明、关卡流程、资源清单与验收清单；标明尚未确认的假设。' },
  { ...blank(), label: '美术规范', hint: '让角色、场景和界面风格一致', name: '我的美术制作规范', description: '统一视觉风格、资产规格和交付检查。', roles: ['artist', 'modeler'], instructions: '# 触发场景\n制作或修改游戏美术资产时使用。\n\n# 执行步骤\n1. 按项目需求明确风格、配色、视角、尺寸与透明背景要求。\n2. 制作前核对已有资产的比例、命名与导入方式。\n3. 完成后检查清晰度、主体辨识度、边缘和一致性。\n\n# 交付物\n列出实际文件路径、用途、尺寸或模型规格，以及已完成的检查。' },
  { ...blank(), label: '交付验收', hint: '把每次测试变成可复用的流程', name: '我的游戏验收流程', description: '验证核心玩法与异常场景，清楚记录结果。', roles: ['qa'], instructions: '# 触发场景\n游戏功能完成、修复或准备交付时使用。\n\n# 执行步骤\n1. 根据需求逐项验证开始、游玩、胜负与重开流程。\n2. 检查快速输入、窗口缩放、资源加载失败等异常场景。\n3. 记录复现步骤、预期结果、实际结果和严重程度。\n4. 修复后复查受影响的核心流程。\n\n# 交付物\n提供测试记录与待解决项。无法实际运行时，明确说明未验证部分。' },
]
type Editor = { item?: Skill; form: SkillFields; initial: string }

function importedSkill(content: string, filename: string): SkillFields {
  const source = content.replace(/^\uFEFF/, '')
  const head = source.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/)
  if ((source.startsWith('---\n') || source.startsWith('---\r\n')) && !head) throw new Error('Skill 文件的头部没有闭合，请用单独一行 --- 结束配置。')
  const meta = (key: string) => head?.[1].match(new RegExp(`^${key}:[ \\t]*(.*)$`, 'm'))?.[1].trim()
  const stringValue = (key: string, fallback: string) => {
    const raw = meta(key)
    if (raw === undefined || raw === '') return fallback
    if (raw.startsWith('"')) {
      try { const result: unknown = JSON.parse(raw); if (typeof result === 'string') return result } catch { /* Report malformed metadata below. */ }
      throw new Error(`${key} 的引号格式有误，请使用完整的字符串。`)
    }
    return raw.startsWith("'") && raw.endsWith("'") ? raw.slice(1, -1).replace(/''/g, "'") : raw
  }
  const listValue = (key: string) => {
    const raw = meta(key)
    if (!raw) return []
    try {
      const result: unknown = JSON.parse(raw)
      if (Array.isArray(result) && result.every(item => typeof item === 'string')) return [...new Set(result)] as string[]
    } catch { /* Never silently broaden an invalid scope to all experts. */ }
    throw new Error(`${key} 必须是字符串数组，例如 ["qa"]。`)
  }
  const name = stringValue('name', filename.replace(/\.[^.]+$/, '')).trim()
  const description = stringValue('description', '从本地文档导入的自定义技能').trim()
  const instructions = (head ? source.slice(head[0].length) : source).trim()
  if (!name || name.length > 80) throw new Error('技能名称需要 1–80 个字。')
  if (!description || description.length > 300) throw new Error('简短描述需要 1–300 个字。')
  if (!instructions || instructions.length > 8000) throw new Error('Skill 正文需要 1–8000 个字。')
  const enabled = meta('enabled')
  if (enabled !== undefined && enabled !== 'true' && enabled !== 'false') throw new Error('enabled 必须为 true 或 false。')
  const activation = meta('activation') || 'on_demand'
  if (activation !== 'always' && activation !== 'on_demand') throw new Error('activation 必须为 always 或 on_demand。')
  const declaration = meta('parameters')
  let parameters: SkillFields['parameters']
  if (declaration) {
    try {
      const fields: unknown = JSON.parse(declaration)
      if (!Array.isArray(fields) || !fields.every(field => field && typeof field.key === 'string' && typeof field.label === 'string'
        && (field.options === undefined || Array.isArray(field.options) && field.options.every((option: unknown) => typeof option === 'string')))) throw new Error()
      parameters = fields
    } catch { throw new Error('parameters 必须是包含 key、label 及可选 options 的 JSON 数组。') }
  }
  const capDecl = meta('capabilities')
  let capabilities: SkillCapability[] = []
  if (capDecl) {
    try {
      const parsed: unknown = JSON.parse(capDecl)
      if (!Array.isArray(parsed)) throw new Error()
      capabilities = parsed.map(entry => {
        if (!entry || typeof entry.id !== 'string') throw new Error()
        const normalized = normalizeCapabilityId(entry.id)
        if (!normalized) throw new Error()
        if (entry.required !== undefined && typeof entry.required !== 'boolean') throw new Error()
        if (entry.fallback !== undefined && typeof entry.fallback !== 'string') throw new Error()
        return { id: normalized, required: !!entry.required, fallback: entry.fallback ?? '' }
      })
    } catch { throw new Error('capabilities 必须是包含有效内置能力或 mcp:服务ID 的 JSON 数组。') }
  }
  return { name, description, instructions, parameters, capabilities, roles: listValue('roles'), engines: listValue('engines'), enabled: enabled !== 'false', activation }
}

export default function SkillsSettings({ initialFilter = 'all', startCreating = false, gallery = false }: { initialFilter?: string; startCreating?: boolean; gallery?: boolean } = {}) {
  const { roles, engines } = useMeta()
  const [items, setItems] = useState<Skill[] | null>(null)
  const [capCatalog, setCapCatalog] = useState<CapabilityCatalogItem[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState(initialFilter)
  const [roleFilter, setRoleFilter] = useState('all')
  const [engineFilter, setEngineFilter] = useState('all')
  // 技能广场按来源与分类筛选：若境内置、技能包各分类、插件。
  const [category, setCategory] = useState('all')
  const [editor, setEditor] = useState<Editor | null>(() => startCreating ? { form: blank(), initial: fingerprint(blank()) } : null)
  const [busy, setBusy] = useState(false)
  const [showTemplates, setShowTemplates] = useState(false)
  const [showMarket, setShowMarket] = useState(false)
  const [marketDirty, setMarketDirty] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const load = useCallback(() => {
    setError('')
    api.skills().then(setItems).catch(e => setError(errMsg(e)))
    api.capabilityStatus().then(data => { if (data.summary) setCapCatalog(data.summary) }).catch(() => { /* Optional live status. */ })
  }, [])
  useEffect(load, [load])
  const dirty = !!editor && !editor.item?.builtin && fingerprint(editor.form) !== editor.initial
  useUnsaved(dirty, true)
  const change = (patch: Partial<SkillFields>) => setEditor(e => e ? { ...e, form: { ...e.form, ...patch } } : e)
  const mayDiscard = () => !dirty || window.confirm('有尚未保存的 Skill 修改，确定放弃吗？')
  const openEditor = (form: SkillFields, item?: Skill) => {
    if (busy || !mayDiscard()) return
    setError(''); setNotice(''); setEditor({ item, form: fields(form), initial: fingerprint(item ? fields(item) : blank()) })
  }
  const close = () => { if (!busy && mayDiscard()) { setEditor(null); setError('') } }
  const replace = (item: Skill) => setItems(list => list?.some(s => s.id === item.id) ? list.map(s => s.id === item.id ? item : s) : [item, ...(list || [])])
  const toggle = async (item: Skill, enabled: boolean) => {
    setBusy(true); setError(''); setNotice('')
    try { replace(await api.toggleSkill(item.id, enabled)); setNotice(`${item.name}已${enabled ? '启用' : '停用'}，从新任务开始生效`) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const save = async () => {
    if (!editor || !dirty || editor.item?.builtin) return
    setBusy(true); setError('')
    try { replace(await api.saveSkill(editor.form, editor.item)); setEditor(null); setNotice('Skill 已保存，新任务将按适用范围使用') } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const remove = async (item: Skill) => {
    if (!window.confirm(`删除「${item.name}」？历史任务保留已使用的内容。`)) return
    setBusy(true); setError(''); setNotice('')
    try { await api.deleteSkill(item); setItems(list => list?.filter(s => s.id !== item.id) || []); setEditor(null); setNotice('Skill 已删除') } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const importFile = async (input: File) => {
    setError(''); setNotice('')
    try {
      if (!/\.(md|txt)$/i.test(input.name) || input.size > 64000) throw new Error('请选择不超过 64 KB 的 Markdown 或 TXT 文件。')
      const form = importedSkill(await input.text(), input.name)
      if (form.roles.some(id => !roles.some(role => role.id === id))) throw new Error('文件包含未知的专家角色，请检查 roles 配置。')
      if (form.engines.some(id => !engines.some(engine => engine.id === id))) throw new Error('文件包含未知的游戏引擎，请检查 engines 配置。')
      openEditor(form)
    } catch (e) { setError(errMsg(e)) }
  }
  const exportSkill = (item: SkillFields) => {
    const blob = new Blob([`---\nname: ${JSON.stringify(item.name)}\ndescription: ${JSON.stringify(item.description)}\nroles: ${JSON.stringify(item.roles)}\nengines: ${JSON.stringify(item.engines)}\nenabled: ${item.enabled}\nactivation: ${item.activation}\n${item.parameters?.length ? `parameters: ${JSON.stringify(item.parameters)}\n` : ''}${item.capabilities?.length ? `capabilities: ${JSON.stringify(item.capabilities)}\n` : ''}---\n\n${item.instructions}\n`], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = `${item.name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-').trim() || 'SKILL'}.md`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const copySkill = (item: SkillFields) => openEditor({ ...fields(item), name: `${item.name.slice(0, 74)} · 副本` })
  const visible = items?.filter(item => `${item.name} ${item.description} ${item.pack?.label ?? ''} ${item.pack?.name ?? ''} ${item.category_label ?? ''}`.toLowerCase().includes(query.trim().toLowerCase())
    && (filter === 'all' || (filter === 'enabled' ? item.enabled : filter === 'disabled' ? !item.enabled : filter === 'builtin' ? item.builtin : !item.builtin))
    && (!gallery || inSkillCategory(item, category))
    && (roleFilter === 'all' || !item.roles.length || item.roles.includes(roleFilter))
    && (engineFilter === 'all' || !item.engines.length || item.engines.includes(engineFilter)))
  const hasFilters = !!query || (filter !== (gallery ? 'builtin' : 'all')) || category !== 'all' || roleFilter !== 'all' || engineFilter !== 'all'
  const categories = skillGalleryCategories(items ?? [])
  const packs = visibleSkillPacks(items ?? [], visible ?? [])
  // 每个来源的整组启停仅影响该包中当前筛选可见的 Skill。
  const togglePack = async (shown: Skill[], enabled: boolean) => {
    const ids = shown.filter(item => item.enabled !== enabled).map(item => item.id)
    if (!ids.length) return
    setBusy(true); setError(''); setNotice('')
    try {
      const changed = new Map((await api.togglePackSkills(ids, enabled)).map(item => [item.id, item]))
      setItems(list => list?.map(item => changed.get(item.id) ?? item) ?? null)
      setNotice(`已${enabled ? '启用' : '停用'} ${ids.length} 个技能包技能，从新任务开始生效`)
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <>
    <div className="library-filters skill-source-tabs" role="group" aria-label="技能来源">
      <button className={!showMarket ? 'active' : ''} aria-pressed={!showMarket} onClick={() => { if (!marketDirty || window.confirm('市场连接尚未保存，确定离开吗？')) setShowMarket(false) }}>本地技能</button>
      <button className={showMarket ? 'active' : ''} aria-pressed={showMarket} onClick={() => setShowMarket(true)}>在线市场</button>
    </div>
    {showMarket ? <SkillMarket skills={items ?? []} onChanged={load} onDirtyChange={setMarketDirty}/> : <>
    {!gallery && <div className="pref-callout"><Blocks size={20}/><div><strong>我的技能库</strong><p>启用的 Skill 会按专家与引擎用于新任务。你可以复制定制，或导入自己的 SKILL.md。</p></div></div>}
    {!gallery && <div className="capability-stats" aria-label="Skill 统计">
      <div><Blocks size={17}/><span>全部技能</span><strong>{items?.length ?? '—'}</strong></div>
      <div><Zap size={17}/><span>已启用</span><strong>{items ? items.filter(item => item.enabled).length : '—'}</strong></div>
      <div><FileText size={17}/><span>我的技能</span><strong>{items ? items.filter(item => !item.builtin).length : '—'}</strong></div>
    </div>}
    <div className="library-toolbar"><label className="pref-search"><Search size={16}/><input aria-label="搜索 Skill" placeholder="搜索技能名称或描述…" value={query} onChange={e => setQuery(e.target.value)}/></label>{!gallery && <><button className="btn" disabled={busy} onClick={() => file.current?.click()}><Upload size={15}/>导入</button><button className="btn primary" disabled={busy} onClick={() => openEditor(blank())}><Plus size={15}/>新建 Skill</button><input ref={file} type="file" accept=".md,.txt" hidden onChange={e => { const f = e.target.files?.[0]; if (f) void importFile(f); e.target.value = '' }}/></>}</div>
    {!gallery && <section className="skill-starters"><button className="skill-starters-heading" aria-expanded={showTemplates} onClick={() => setShowTemplates(!showTemplates)}><span><Sparkles size={15}/>从模板开始</span><small>{showTemplates ? '收起模板' : '选择一个起点，再写成你的方法'}<Plus size={14} className={showTemplates ? 'is-open' : ''}/></small></button>{showTemplates && <div className="skill-template-grid">{templates.map(template => <button key={template.label} disabled={busy} onClick={() => openEditor({ ...template, roles: template.roles.filter(id => roles.some(role => role.id === id)) })}><strong>{template.label}<Plus size={15}/></strong><span>{template.hint}</span></button>)}</div>}</section>}
    <div className="skill-filter-row">{gallery && <div className="library-filters" role="group" aria-label="按来源与分类筛选">{categories.map(([id, label]) => <button key={id} aria-pressed={category === id} className={category === id ? 'active' : ''} onClick={() => setCategory(id)}>{label}</button>)}</div>}{!gallery && <div className="library-filters">{[['all', '全部'], ['enabled', '已启用'], ['disabled', '已停用'], ['builtin', '内置'], ['custom', '自定义']].map(([id, label]) => <button key={id} aria-pressed={filter === id} className={filter === id ? 'active' : ''} onClick={() => setFilter(id)}>{label}</button>)}</div>}<div className="skill-scope-filters"><select aria-label="按专家筛选 Skill" value={roleFilter} onChange={e => setRoleFilter(e.target.value)}><option value="all">所有专家</option>{roles.map(role => <option key={role.id} value={role.id}>{role.name}</option>)}</select><select aria-label="按引擎筛选 Skill" value={engineFilter} onChange={e => setEngineFilter(e.target.value)}><option value="all">所有引擎</option>{engines.map(engine => <option key={engine.id} value={engine.id}>{engine.name}</option>)}</select></div></div>
    {gallery && packs.length > 0 && <div className="skill-pack-grid">
      {packs.map(({ pack, total, shown }) => <section key={pack.id} className="skill-pack-banner" aria-label={`${pack.label}技能包`}>
        <div>
          <strong>{pack.label} · {total} 个技能{shown.length !== total ? ` · 当前显示 ${shown.length} 个` : ''}</strong>
          <p><a href={pack.homepage} target="_blank" rel="noreferrer">{pack.name}<ExternalLink size={11}/></a>（{pack.license}）{pack.original ? '由若境团队编写。' : '已适配若境的引擎规范与专家分工。'}默认停用，启用后按需加载。</p>
        </div>
        <div className="skill-pack-actions">
          <button className="btn small" disabled={busy || shown.every(item => item.enabled)} onClick={() => void togglePack(shown, true)}>启用列表中 {shown.filter(item => !item.enabled).length} 个</button>
          <button className="btn small" disabled={busy || !shown.some(item => item.enabled)} onClick={() => void togglePack(shown, false)}>停用列表中 {shown.filter(item => item.enabled).length} 个</button>
        </div>
      </section>)}
    </div>}
    {error && !editor && <Failure error={error} retry={load}/>}{notice && <p className="pref-notice" role="status">{notice}</p>}
    {!items ? !error && <Loading/> : <><p className="pref-hint">{hasFilters ? `找到 ${visible?.length ?? 0} 个匹配技能` : '内置技能可直接启用；自定义技能支持编辑与导出。'}{(roleFilter !== 'all' || engineFilter !== 'all') && ' · 包含适用于所有专家或引擎的技能'}</p><div className="skill-grid">{visible?.map(item => <article className={'skill-card' + (!item.enabled ? ' is-off' : '')} key={item.id}><div className="skill-card-top"><span className="skill-symbol"><Blocks size={21}/></span><span className="pref-tag">{item.plugin_name ? `插件 · ${item.plugin_name}` : item.pack ? `${item.pack.original ? '若境' : '精选'} · ${item.category_label}` : item.builtin ? '内置' : '自定义'}</span><Toggle label={`启用 ${item.name}`} checked={item.enabled} disabled={busy} onChange={enabled => void toggle(item, enabled)}/></div><h3>{item.name}</h3><p>{item.description}</p><div className="skill-roles">{item.roles.length ? item.roles.map(id => <span key={id}>{roles.find(r => r.id === id)?.name || id}</span>) : <span>所有专家</span>}</div>{!!item.capabilities?.length && <CapabilityBadges capabilities={item.capabilities} catalog={capCatalog}/>}<div className="skill-card-bottom"><small>{item.engines.length ? item.engines.map(id => engines.find(e => e.id === id)?.name || id).join(' · ') : '所有引擎'} · {ACTIVATION_LABEL[item.activation] ?? '按需'}</small><button disabled={busy} onClick={() => openEditor(fields(item), item)}><FileText size={14}/>{item.builtin ? '查看指令' : '查看与编辑'}</button></div></article>)}</div></>}
    {items && !visible?.length && <div className="pref-empty"><Blocks size={28}/><strong>{hasFilters ? '没有匹配的 Skill' : '创建你的第一个 Skill'}</strong><p>{hasFilters ? '试试其他关键词，或调整专家与引擎范围。' : '从一段制作方法开始，也可以选择上方模板。'}</p>{hasFilters && <button className="btn small" onClick={() => { setQuery(''); setFilter(gallery ? 'builtin' : 'all'); setCategory('all'); setRoleFilter('all'); setEngineFilter('all') }}>清除筛选</button>}</div>}
    {editor && <Modal wide title={editor.item?.builtin ? editor.item.name : editor.item ? '编辑 Skill' : '新建 Skill'} onClose={close} footer={<><button className="btn" disabled={busy} onClick={() => exportSkill(editor.form)}><Download size={14}/>导出</button>{editor.item && !editor.item.builtin && <button className="btn danger" disabled={busy} onClick={() => void remove(editor.item!)}><Trash2 size={14}/>删除</button>}<span className="grow"/><button className="btn" disabled={busy} onClick={close}>关闭</button>{editor.item?.builtin ? <button className="btn primary" disabled={busy || editor.form.instructions.length > MAX_INSTRUCTIONS} title={editor.form.instructions.length > MAX_INSTRUCTIONS ? `正文超过 ${MAX_INSTRUCTIONS} 字，请导出后精简再导入` : undefined} onClick={() => copySkill(editor.form)}><Copy size={14}/>复制为自定义</button> : <button className="btn primary" disabled={busy || !dirty || !editor.form.name.trim() || !editor.form.description.trim() || !editor.form.instructions.trim()} onClick={() => void save()}>{busy ? '保存中…' : '保存 Skill'}</button>}</>}>
      {editor.item && !editor.item.builtin && <SkillVersions item={editor.item} onRestored={item => { replace(item); const form = fields(item); setEditor({ item, form, initial: fingerprint(form) }) }}/>}
      {error && <Failure error={error}/>}
      {editor.item?.builtin && !editor.item.pack && !editor.item.plugin_name ? <article className="builtin-method" aria-label="内置 Skill 正文">
        <div className="builtin-method-meta"><strong>内置 Skill · v{editor.item.version}</strong><span>{editor.item.enabled ? '已启用 · 常驻' : '已停用'}</span></div>
        <p className="builtin-method-scope">{editor.form.roles.map(id => roles.find(role => role.id === id)?.name ?? id).join('、')} · {editor.form.engines.map(id => engines.find(engine => engine.id === id)?.name ?? id).join('、') || '所有引擎'}</p>
        {editor.form.instructions.split('\n\n').map(section => {
          const [first, ...steps] = section.split('\n')
          if (first === '制作方法') return <section key={first}><h3>{first}</h3><ol>{steps.map(step => <li key={step}>{step.replace(/^\d+\.\s*/, '')}</li>)}</ol></section>
          return <section key={first}>{section.split('\n').map(line => {
            const stop = line.indexOf('：')
            return <p key={line}>{stop < 0 ? line : <><strong>{line.slice(0, stop)}</strong>{line.slice(stop + 1)}</>}</p>
          })}</section>
        })}
      </article> : <><div className="skill-editor-status">{editor.item?.pack ? <><Blocks size={14}/>{editor.item.pack.original ? '若境原创技能包' : '来自技能包'} {editor.item.pack.name}（{editor.item.pack.license}）· 资料目录 {editor.item.upstream}{editor.item.pack.original ? '' : ' · 已适配若境'}{editor.form.instructions.length > MAX_INSTRUCTIONS ? ` · 正文超过 ${MAX_INSTRUCTIONS} 字，导出后精简再导入即可定制` : ' · 复制为自定义后可自由修改'}{editor.item.references?.length ? ` · 附带 ${editor.item.references.length} 份资料，专家可按需读取` : ''}</> : editor.item?.builtin ? <><Blocks size={14}/>{editor.item.plugin_name ? `来自插件「${editor.item.plugin_name}」` : '内置指令'} · 复制为自定义后可自由修改</> : dirty ? <><span className="skill-unsaved-dot"/>尚未保存 · 保存后用于新任务</> : <><Check size={14}/>{editor.item ? '所有修改已保存' : '写下你的方法，建立新的 Skill'}</>}</div><fieldset disabled={busy || editor.item?.builtin} className="pref-fieldset"><div className="pref-form-grid"><Field label="技能名称"><input maxLength={80} placeholder="例如：像素游戏美术规范" value={editor.form.name} onChange={e => change({ name: e.target.value })}/></Field><Field label="简短描述"><input maxLength={300} placeholder="这个技能解决什么问题？" value={editor.form.description} onChange={e => change({ description: e.target.value })}/></Field></div><Field label="执行指令" hint={`${editor.form.instructions.length} / ${MAX_INSTRUCTIONS} · 写清触发场景、步骤、交付物与检查要求`}><textarea className="skill-instructions" rows={11} maxLength={MAX_INSTRUCTIONS} placeholder={'# 触发场景\n什么时候使用这个技能？\n\n# 执行步骤\n1. …\n\n# 交付与检查\n…'} value={editor.form.instructions} onChange={e => change({ instructions: e.target.value })}/></Field><Field label="融合外部 API 能力" hint="声明此 Skill 可调用的外部生成服务（不绑定厂商或密钥），运行时按配置自动调用或降级。"><SkillCapabilityPicker value={editor.form.capabilities ?? []} onChange={capabilities => change({ capabilities })} catalog={capCatalog} selectedRoles={editor.form.roles} availableRoles={roles} onAddRoles={roleIds => change({ roles: [...new Set([...editor.form.roles, ...roleIds])] })} disabled={busy || editor.item?.builtin}/></Field><Field label="适用专家（不选表示全部）"><div className="pref-checks">{roles.map(role => <label key={role.id}><input type="checkbox" checked={editor.form.roles.includes(role.id)} onChange={e => change({ roles: e.target.checked ? [...editor.form.roles, role.id] : editor.form.roles.filter(id => id !== role.id) })}/>{role.name}</label>)}</div></Field><Field label="适用引擎（不选表示全部）"><div className="pref-checks">{engines.map(engine => <label key={engine.id}><input type="checkbox" checked={editor.form.engines.includes(engine.id)} onChange={e => change({ engines: e.target.checked ? [...editor.form.engines, engine.id] : editor.form.engines.filter(id => id !== engine.id) })}/>{engine.name}</label>)}</div></Field><Toggle label="启用这个 Skill" hint="关闭后仍保留内容，后续可随时启用。" checked={editor.form.enabled} onChange={enabled => change({ enabled })}/><Toggle label="常驻生效" hint={editor.item?.pack ? '技能包中的 Skill 固定按需加载，专家判断与任务相关时再加载。' : editor.item?.plugin_name ? '插件中的 Skill 固定按需加载，复制为自定义后可改为常驻。' :editor.item?.builtin ? '内置 Skill 固定常驻，每次任务都会生效。' : '开启后每次任务都放进专家提示词，适合必须遵守的项目规则；每位专家的常驻内容合计不超过 6000 字。关闭时列入技能目录，专家判断与任务相关时再加载。'} checked={editor.form.activation === 'always'} onChange={always => change({ activation: always ? 'always' : 'on_demand' })}/></fieldset></>}
      {editor.item?.marketplace && <p className="pref-hint market-description">市场来源：{editor.item.marketplace.market_url} · 资产 {editor.item.marketplace.asset_id} · 版本 {editor.item.marketplace.version}{editor.item.marketplace.locally_modified ? ' · 已在本地修改' : ''}{editor.item.references?.length ? ' · 附带 ' + editor.item.references.length + ' 份可按需读取的资料' : ''}</p>}
      {!editor.item?.builtin && <SkillHubExport key={editor.item?.id ?? 'draft'} skill={editor.form} disabled={busy}/>}
    </Modal>}
    </>}
  </>
}
