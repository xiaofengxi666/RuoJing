import { createElement, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Archive, BookOpen, Check, ChevronRight, Download, Edit3, FileText, History, LoaderCircle, Plus, RotateCcw, Search, Sparkles, Trash2, Upload } from 'lucide-react'
import { api, errMsg, fmtTime } from '../../api'
import type { Knowledge, KnowledgeFields, KnowledgeStatus, KnowledgeVersion, Project, RunContext } from '../../types'
import Modal from '../Modal'
import { roleName, useMeta } from '../../meta'
import { Failure, Field, Loading, useUnsaved } from './controls'
import './knowledge-settings.css'
import KnowledgeSources from './KnowledgeSources'
import { KnowledgeTopics, KnowledgeRelations } from './KnowledgeOrganization'
import type { KnowledgeSpace } from '../../types'

const labels: Record<KnowledgeStatus, string> = { draft: '草稿', published: '已发布', archived: '已归档' }
const blank = (): KnowledgeFields => ({ title: '', content: '', source: '', tags: [], roles: [], engines: [], project_id: null, status: 'draft' })
const fields = (item: KnowledgeFields): KnowledgeFields => ({ title: item.title, content: item.content, source: item.source, tags: [...item.tags], roles: [...item.roles], engines: [...item.engines], project_id: item.project_id, status: item.status })
const parseTags = (text: string) => [...new Set(text.split(/[,，]/).map(tag => tag.trim()).filter(Boolean))]
const templates = [
  { title: '游戏制作规范', description: '统一美术风格、资源规格与验收标准', tags: ['制作规范'], content: '# 制作目标\n说明这份规范适用的游戏、引擎和制作阶段。\n\n## 风格与体验\n- 视觉风格：\n- 核心体验：\n- 需要保持一致的规则：\n\n## 资源与技术规格\n- 尺寸、比例与格式：\n- 命名和目录规则：\n- 性能预算：\n\n## 验收清单\n- [ ] 资源规格符合要求\n- [ ] 关键交互经过验证\n- [ ] 在目标设备完成测试\n\n## 来源与维护\n记录参考文档、适用版本和最后核验时间。' },
  { title: '技术解决方案', description: '把排查过程整理成可复用的解决步骤', tags: ['技术经验'], content: '# 问题描述\n记录问题现象、触发条件与预期结果。\n\n## 适用环境\n- 引擎和版本：\n- 平台与依赖：\n\n## 原因分析\n说明已经验证的原因和依据。\n\n## 解决步骤\n1. 准备与检查\n2. 实施修复\n3. 验证结果\n\n## 示例\n```text\n在这里填写配置、命令或代码示例\n```\n\n## 注意事项\n记录已知限制、回退方法与参考来源。' },
  { title: '项目复盘', description: '留下有效做法、踩坑记录和下一步建议', tags: ['复盘'], content: '# 项目背景\n记录项目目标、范围与交付结果。\n\n## 做得好的地方\n- 有效做法：\n- 可以复用的资源或流程：\n\n## 问题与经验\n- 遇到的问题：\n- 根因与解决办法：\n\n## 下一次怎么做\n1. 继续保持\n2. 优先改进\n3. 需要验证的假设\n\n## 相关资料\n附上项目记录、验收结果或可核验的文档来源。' },
]

function safeLink(value: string) {
  try {
    const url = new URL(value)
    return ['https:', 'http:', 'mailto:'].includes(url.protocol) ? url.href : null
  } catch { return null }
}

// Only build React text and known elements. HTML and unsafe link schemes stay plain text.
function inlineMarkdown(text: string): ReactNode[] {
  const pieces: ReactNode[] = []
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\))/g
  let start = 0
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0
    if (index > start) pieces.push(text.slice(start, index))
    const token = match[0], key = `inline-${index}`
    if (token.startsWith('`')) pieces.push(<code key={key}>{token.slice(1, -1)}</code>)
    else if (token.startsWith('**')) pieces.push(<strong key={key}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*')) pieces.push(<em key={key}>{token.slice(1, -1)}</em>)
    else {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token)
      const href = link && safeLink(link[2])
      pieces.push(href && link ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{link[1]}</a> : token)
    }
    start = index + token.length
  }
  if (start < text.length) pieces.push(text.slice(start))
  return pieces
}

function Markdown({ content }: { content: string }) {
  const lines = content.replace(/\r\n?/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  const isBoundary = (line: string) => !line.trim() || /^\s*(```|~~~)/.test(line) || /^(#{1,6})\s|^\s*>|^\s*([-*+]\s|\d+[.)]\s)|^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)
  for (let index = 0; index < lines.length;) {
    const line = lines[index], key = `block-${index}`
    if (!line.trim()) { index++; continue }
    const fence = /^\s*(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      const body: string[] = []; index++
      while (index < lines.length && !lines[index].trim().startsWith(fence[1])) body.push(lines[index++])
      if (index < lines.length) index++
      blocks.push(<div className="knowledge-code" key={key}>{fence[2].trim() && <small>{fence[2].trim()}</small>}<pre><code>{body.join('\n')}</code></pre></div>)
      continue
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line)
    if (heading) { blocks.push(createElement(`h${heading[1].length}`, { key }, inlineMarkdown(heading[2]))); index++; continue }
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { blocks.push(<hr key={key}/>); index++; continue }
    if (/^\s*>/.test(line)) {
      const body: string[] = []
      while (index < lines.length && /^\s*>/.test(lines[index])) body.push(lines[index++].replace(/^\s*>\s?/, ''))
      blocks.push(<blockquote key={key}>{inlineMarkdown(body.join('\n'))}</blockquote>); continue
    }
    const list = /^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/.exec(line)
    if (list) {
      const ordered = !!list[2], children: ReactNode[] = []
      while (index < lines.length) {
        const entry = /^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/.exec(lines[index])
        if (!entry || !!entry[2] !== ordered) break
        const task = /^\[([ xX])\]\s*(.*)$/.exec(entry[3])
        children.push(<li key={index} className={task ? 'knowledge-check-item' : undefined}>{task ? <><input type="checkbox" checked={task[1].toLowerCase() === 'x'} disabled aria-label={task[2] || '检查项'}/><span>{inlineMarkdown(task[2])}</span></> : inlineMarkdown(entry[3])}</li>)
        index++
      }
      blocks.push(ordered ? <ol start={Number(list[2])} key={key}>{children}</ol> : <ul key={key}>{children}</ul>); continue
    }
    const body = [line]; index++
    while (index < lines.length && !isBoundary(lines[index])) body.push(lines[index++])
    blocks.push(<p key={key}>{inlineMarkdown(body.join('\n'))}</p>)
  }
  return <article className="knowledge-markdown">{blocks.length ? blocks : <p className="pref-hint">暂无内容</p>}</article>
}

type Editor = { item?: Knowledge; form: KnowledgeFields; initial: KnowledgeFields }

export default function KnowledgeSettings() {
  const { roles, engines } = useMeta()
  const [items, setItems] = useState<Knowledge[] | null>(null)
  const [space, setSpace] = useState<KnowledgeSpace | null>(null)
  const [topicFilter, setTopicFilter] = useState('all')
  const [mergeDuplicates, setMergeDuplicates] = useState(true)
  const [projects, setProjects] = useState<Project[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [projectFilter, setProjectFilter] = useState('all')
  const [tagFilter, setTagFilter] = useState('all')
  const [editor, setEditor] = useState<Editor | null>(null)
  const [editorError, setEditorError] = useState('')
  const [editorPreview, setEditorPreview] = useState(false)
  const [tags, setTags] = useState('')
  const [reader, setReader] = useState<Knowledge | null>(null)
  const [readerVersion, setReaderVersion] = useState(0)
  const [readerRaw, setReaderRaw] = useState(false)
  const [readerHistory, setReaderHistory] = useState(false)
  const [readerError, setReaderError] = useState('')
  const [busy, setBusy] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewProject, setPreviewProject] = useState('')
  const [previewPrompt, setPreviewPrompt] = useState('')
  const [previewResult, setPreviewResult] = useState<RunContext | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [previewBusy, setPreviewBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const previewGeneration = useRef(0)
  const load = useCallback(() => {
    setError('')
    previewGeneration.current++
    setPreviewResult(null)
    Promise.all([api.knowledge(), api.projects(), api.knowledgeSpace()]).then(([knowledge, projectList, organized]) => { setItems(knowledge); setProjects(projectList); setSpace(organized) }).catch(e => setError(errMsg(e)))
  }, [])
  useEffect(load, [load])
  const normalizedTags = parseTags(tags)
  const dirty = !!editor && JSON.stringify({ ...editor.form, tags: normalizedTags }) !== JSON.stringify(editor.initial)
  const tagsError = normalizedTags.length > 12 ? '最多添加 12 个标签' : normalizedTags.some(tag => tag.length > 40) ? '每个标签最多 40 字' : ''
  useUnsaved(dirty, true)
  const change = (patch: Partial<KnowledgeFields>) => setEditor(value => value ? { ...value, form: { ...value.form, ...patch } } : value)
  const closeEditor = () => {
    if (busy || (dirty && !window.confirm('有尚未保存的知识修改，确定关闭吗？'))) return
    setEditor(null); setEditorError('')
  }
  const edit = (item?: Knowledge, template?: typeof templates[number]) => {
    const form = item ? fields(item) : template ? { ...blank(), title: template.title, content: template.content, tags: template.tags } : blank()
    setEditorError(''); setTags(form.tags.join('，')); setEditorPreview(false); setReader(null)
    setEditor({ item, form, initial: item ? fields(item) : blank() })
  }
  const read = (item: Knowledge) => {
    setReader(item); setReaderVersion(item.version); setReaderRaw(false); setReaderHistory(false); setReaderError('')
  }
  const updateItem = (value: Knowledge) => {
    previewGeneration.current++
    setItems(list => [value, ...(list || []).filter(item => item.id !== value.id)]); setPreviewResult(null)
  }
  const save = async () => {
    if (!editor || tagsError || busy) return
    setBusy(true); setEditorError('')
    try {
      const value = await api.saveKnowledge({ ...editor.form, tags: normalizedTags }, editor.item)
      updateItem(value); setEditor(null); read(value); setNotice(`「${value.title}」${labels[value.status]} · v${value.version}`)
    } catch (e) { setEditorError(errMsg(e)) } finally { setBusy(false) }
  }
  const remove = async (item: Knowledge) => {
    if (!window.confirm(`永久删除「${item.title}」及其修订历史？已经启动的任务仍保留引用快照。`)) return
    setBusy(true); setEditorError('')
    try {
      await api.deleteKnowledge(item); setItems(list => list?.filter(value => value.id !== item.id) || [])
      previewGeneration.current++
      setEditor(null); setReader(null); setPreviewResult(null); setNotice('知识已删除')
    } catch (e) { setEditorError(errMsg(e)) } finally { setBusy(false) }
  }
  const restore = async (version: KnowledgeVersion) => {
    if (!reader || busy || version.version === reader.version) return
    if (!window.confirm(`将 v${version.version} 的内容、标签、适用范围与「${labels[version.status]}」状态恢复为新版本 v${reader.version + 1}？当前版本仍保留在修订历史中。`)) return
    setBusy(true); setReaderError('')
    try {
      const value = await api.restoreKnowledge(reader, version.version)
      updateItem(value); setReader(value); setReaderVersion(value.version)
      setNotice(`「${value.title}」已恢复为 v${value.version} · ${labels[value.status]}`)
    } catch (e) { setReaderError(errMsg(e)) } finally { setBusy(false) }
  }
  const importFile = async (input: File) => {
    try {
      if (!/\.(md|txt)$/i.test(input.name) || input.size > 100000) throw new Error('请选择不超过 100 KB 的 Markdown 或 TXT 文件')
      const content = (await input.text()).trim()
      if (!content || content.length > 16000) throw new Error('文档内容须为 1–16000 字')
      setEditor({ form: { ...blank(), title: input.name.replace(/\.[^.]+$/, '').slice(0, 160), source: input.name, content }, initial: blank() })
      setTags(''); setEditorError(''); setEditorPreview(false); setError('')
    } catch (e) { setError(errMsg(e)) }
  }
  const scope = (item: KnowledgeFields) => item.project_id ? projects.find(project => project.id === item.project_id)?.name || '原项目已删除' : '所有项目'
  const audience = (item: KnowledgeFields) => [item.roles.length ? item.roles.map(id => roleName(roles, id)).join('、') : '所有专家', item.engines.length ? item.engines.map(id => engines.find(engine => engine.id === id)?.name || id).join('、') : '所有引擎'].join(' · ')
  const exportDocument = (item: KnowledgeVersion) => {
    const metadata = [`来源：${item.source || '未填写'}`, `适用范围：${scope(item)} · ${audience(item)}`, `状态：${labels[item.status]} · v${item.version}`, item.tags.length ? `标签：${item.tags.join('，')}` : ''].filter(Boolean).map(line => `> ${line}`).join('\n')
    const url = URL.createObjectURL(new Blob([`# ${item.title}\n\n${metadata}\n\n${item.content}\n`], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url; link.download = `${item.title.replace(/[<>:"/\\|?*\u0000-\u001F]/g, '_').slice(0, 100) || '知识'}-v${item.version}.md`
    document.body.appendChild(link); link.click(); link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    setNotice(`已导出「${item.title}」v${item.version}`)
  }
  const preview = async () => {
    if (!previewPrompt.trim() || previewBusy) return
    const generation = ++previewGeneration.current
    setPreviewBusy(true); setPreviewError(''); setPreviewResult(null)
    try {
      const result = await api.previewContext({ project_id: previewProject || null, prompt: previewPrompt.trim() })
      if (generation === previewGeneration.current) setPreviewResult(result)
    } catch (e) { if (generation === previewGeneration.current) setPreviewError(errMsg(e)) } finally { setPreviewBusy(false) }
  }
  const matching = items?.filter(item => (filter === 'all' || item.status === filter)
    && (topicFilter === 'all' || space?.nodes.some(node => node.members.includes(item.id) && node.topics.includes(topicFilter)))
    && (projectFilter === 'all' || (projectFilter === 'global' ? !item.project_id : projectFilter === 'orphan' ? !!item.project_id && !projects.some(project => project.id === item.project_id) : item.project_id === projectFilter))
    && (tagFilter === 'all' || (tagFilter === 'untagged' ? !item.tags.length : item.tags.includes(tagFilter.slice(4))))
    && `${item.title} ${item.content} ${item.tags.join(' ')} ${item.source}`.toLowerCase().includes(query.trim().toLowerCase()))
  const seen = new Set<string>()
  const visible = matching?.filter(item => {
    const key = mergeDuplicates ? space?.nodes.find(node => node.members.includes(item.id))?.id ?? item.id : item.id
    if (seen.has(key)) return false
    seen.add(key); return true
  })
  const allTags = [...new Set(items?.flatMap(item => item.tags) || [])].sort((a, b) => a.localeCompare(b, 'zh-CN'))
  const selectedVersion = reader && (reader.version === readerVersion ? reader : reader.history.find(version => version.version === readerVersion))
  const sourceLink = selectedVersion?.source && safeLink(selectedVersion.source)
  const hasFilters = !!query || filter !== 'all' || projectFilter !== 'all' || tagFilter !== 'all' || topicFilter !== 'all'
  const previewShelf = previewResult?.knowledge_catalog ?? []
  const previewHits = previewResult ? [...previewResult.knowledge.map(item => ({ item, mode: '直接提供' })), ...previewShelf.map(item => ({ item, mode: '列入目录 · 按需查阅' }))] : []

  return <div className="knowledge-settings">
    <KnowledgeSources projects={projects} onChange={load}/>
    <KnowledgeTopics space={space} selected={topicFilter} onSelect={setTopicFilter} merged={mergeDuplicates} onMerge={setMergeDuplicates}/>
    <div className="knowledge-stats">{[{ icon: BookOpen, label: '知识总量', value: items?.length }, { icon: FileText, label: '已发布', value: items?.filter(item => item.status === 'published').length }, { icon: Archive, label: '草稿与归档', value: items?.filter(item => item.status !== 'published').length }].map(({ icon: Icon, label, value }) => <div key={label}><Icon size={19}/><span>{label}</span><strong>{value ?? '—'}</strong></div>)}</div>
    <div className="pref-callout"><BookOpen size={20}/><div><strong>让每次积累，成为下一次创作的起点</strong><p>整理游戏规范、引擎文档与项目经验。发布后，本项目知识直接提供给专家（合计 6000 字内）；通用知识按需求检索后列入目录（最多 20 条），专家按任务需要检索、阅读，并保存引用版本。</p></div></div>
    <div className="library-toolbar"><label className="pref-search"><Search size={16}/><input aria-label="搜索知识" placeholder="搜索标题、内容、标签或来源…" value={query} onChange={e => setQuery(e.target.value)}/></label><button className="btn" disabled={busy} onClick={() => file.current?.click()}><Upload size={15}/>导入文档</button><button className="btn primary" disabled={busy} onClick={() => edit()}><Plus size={15}/>新建知识</button><input type="file" ref={file} hidden accept=".md,.txt" onChange={e => { const input = e.target.files?.[0]; if (input) void importFile(input); e.target.value = '' }}/></div>
    <details className="knowledge-templates"><summary><Sparkles size={15}/><span>从模板开始</span><small>留住值得复用的经验</small><ChevronRight size={15}/></summary><div className="knowledge-template-grid">{templates.map(template => <button key={template.title} disabled={busy} onClick={() => edit(undefined, template)}><FileText size={18}/><strong>{template.title}</strong><span>{template.description}</span><small>使用模板 <ChevronRight size={12}/></small></button>)}</div></details>
    <div className="knowledge-filter-bar"><div className="library-filters" aria-label="知识状态">{[['all', '全部'], ['published', '已发布'], ['draft', '草稿'], ['archived', '已归档']].map(([id, label]) => <button key={id} aria-pressed={filter === id} className={filter === id ? 'active' : ''} onClick={() => setFilter(id)}>{label}<span>{items?.filter(item => id === 'all' || item.status === id).length ?? '—'}</span></button>)}</div><div className="knowledge-filter-selects"><select aria-label="按适用范围筛选知识" value={projectFilter} onChange={e => setProjectFilter(e.target.value)}><option value="all">全部范围</option><option value="global">所有项目通用</option>{projects.map(project => <option value={project.id} key={project.id}>{project.name}</option>)}{items?.some(item => item.project_id && !projects.some(project => project.id === item.project_id)) && <option value="orphan">原项目已删除</option>}</select><select aria-label="按标签筛选知识" value={tagFilter} onChange={e => setTagFilter(e.target.value)}><option value="all">全部标签</option><option value="untagged">未添加标签</option>{allTags.map(tag => <option value={`tag:${tag}`} key={tag}>#{tag}</option>)}</select></div></div>
    <div className="knowledge-list-caption"><span>{items ? `共 ${visible?.length || 0} 条${hasFilters ? '匹配的' : ''}知识` : '正在读取知识库'}</span><button className={previewOpen ? 'active' : ''} aria-expanded={previewOpen} aria-controls="knowledge-retrieval-preview" onClick={() => setPreviewOpen(value => !value)}><Search size={14}/>检索预览</button></div>
    {previewOpen && <section className="knowledge-retrieval" id="knowledge-retrieval-preview" aria-label="知识检索预览"><div className="knowledge-retrieval-heading"><span><Search size={17}/></span><div><h3>这次创作会用到哪些知识？</h3><p>输入任务需求，查看若境实际会引用的内容。预览不会创建任务或调用模型。</p></div></div><fieldset className="pref-fieldset" disabled={previewBusy}><div className="knowledge-retrieval-form"><Field label="应用项目"><select value={previewProject} onChange={e => { setPreviewProject(e.target.value); setPreviewResult(null) }}><option value="">仅检索通用知识</option>{projects.map(project => <option value={project.id} key={project.id}>{project.name}</option>)}</select></Field><Field label="任务需求"><textarea rows={2} maxLength={12000} value={previewPrompt} placeholder="例如：为像素冒险游戏制作一套角色行走动画…" onChange={e => { setPreviewPrompt(e.target.value); setPreviewResult(null) }}/></Field></div><div className="knowledge-retrieval-actions"><small>仅已发布且适用的知识参与检索。</small><button className="btn" disabled={!previewPrompt.trim() || previewBusy} onClick={() => void preview()}>{previewBusy ? <LoaderCircle size={15} className="spin"/> : <Search size={15}/>} {previewBusy ? '检索中…' : '预览引用'}</button></div></fieldset>{previewError && <Failure error={previewError}/>}<div aria-live="polite">{previewResult && <div className="knowledge-retrieval-results"><p><Check size={14}/>将引用 {previewHits.length} 条知识{previewHits.length > 0 && `（${previewResult.knowledge.length} 条直接提供，${previewShelf.length} 条列入目录由专家按需查阅）`}{!!previewResult.knowledge_index?.length && `，另有 ${previewResult.knowledge_index.length} 条可进一步搜索`}{!previewResult.knowledge_index && previewResult.omitted_knowledge > 0 && `，另有 ${previewResult.omitted_knowledge} 条因数量限制未引用`}</p>{previewHits.length ? previewHits.map(({ item, mode }) => <details key={item.id}><summary><FileText size={15}/><strong>{item.title}</strong><span>v{item.version} · {mode}</span><ChevronRight size={14}/></summary><small>{scope(item)} · {audience(item)} · 来源：{item.source}</small><Markdown content={item.content}/></details>) : <div className="knowledge-no-hits">没有直接匹配的目录条目。专家仍可搜索扩展索引；请确认资料已发布、来源允许用于新任务，且适用范围与所选项目一致。</div>}</div>}</div></section>}
    {error && <Failure error={error} retry={load}/>}{notice && <p className="pref-notice" role="status">{notice}</p>}
    {!items ? !error && <Loading/> : <div className="knowledge-list">{visible?.map(item => <article className="knowledge-card" key={item.id}><div className="knowledge-icon"><FileText size={22}/></div><div className="knowledge-info"><div><button className="knowledge-title" onClick={() => read(item)}>{item.title}</button><span className={'pref-tag ' + item.status}>{labels[item.status]}</span></div><p>{item.content.replace(/^#+\s*/gm, '')}</p><div className="knowledge-meta"><span>{scope(item)}</span>{!!(item.roles.length || item.engines.length) && <span>{audience(item)}</span>}<span>v{item.version}</span><span>{fmtTime(item.updated_at)}</span>{item.tags.map(tag => <button className="knowledge-tag" key={tag} onClick={() => setTagFilter(`tag:${tag}`)} aria-label={`筛选标签 ${tag}`}>#{tag}</button>)}</div></div><div className="knowledge-card-actions"><button className="btn small" onClick={() => read(item)}><BookOpen size={14}/>阅读</button><button className="icon-btn" aria-label={`编辑 ${item.title}`} title="编辑知识" onClick={() => edit(item)}><Edit3 size={15}/></button></div></article>)}</div>}
    {items && !visible?.length && <div className="pref-empty"><BookOpen size={32}/><strong>{items.length ? '没有匹配的知识' : '你的知识库，等着第一份积累'}</strong><p>{items.length ? '试试其他关键词、状态、适用范围或标签。' : '导入一份制作规范，或使用模板写下今天解决问题的方法。'}</p>{items.length ? <button className="btn" onClick={() => { setQuery(''); setFilter('all'); setProjectFilter('all'); setTagFilter('all'); setTopicFilter('all') }}>清除筛选</button> : <button className="btn" onClick={() => edit()}><Plus size={15}/>添加第一条知识</button>}</div>}

    {reader && selectedVersion && <Modal wide title={<><BookOpen size={18}/>阅读知识</>} onClose={() => { if (!busy) setReader(null) }} footer={<div className="knowledge-modal-actions"><button className="btn" disabled={busy} onClick={() => exportDocument(selectedVersion)}><Download size={14}/>导出文档</button><span className="grow"/>{selectedVersion.version !== reader.version && <button className="btn" disabled={busy} onClick={() => void restore(selectedVersion)}>{busy ? <LoaderCircle size={14} className="spin"/> : <RotateCcw size={14}/>}恢复为新版本</button>}<button className="btn primary" disabled={busy} onClick={() => edit(reader)}><Edit3 size={14}/>编辑当前版本</button></div>}>
      {readerError && <Failure error={readerError}/>}<div className="knowledge-reader-tools"><div className="knowledge-view-switch" aria-label="阅读显示方式"><button className={!readerRaw ? 'active' : ''} aria-pressed={!readerRaw} onClick={() => setReaderRaw(false)}>阅读</button><button className={readerRaw ? 'active' : ''} aria-pressed={readerRaw} onClick={() => setReaderRaw(true)}>Markdown 原文</button></div><button className={'btn small' + (readerHistory ? ' knowledge-active' : '')} aria-expanded={readerHistory} onClick={() => setReaderHistory(value => !value)}><History size={14}/>修订历史 · {reader.history.length + 1}</button></div>
      {reader.version === readerVersion && <KnowledgeRelations key={`${reader.id}:${reader.version}`} item={reader} items={items || []} space={space} onRead={read} onChange={load}/>}
      <div className={'knowledge-reader-layout' + (readerHistory ? ' with-history' : '')}>{readerHistory && <aside className="knowledge-revisions" aria-label="修订版本"><p>保留当前与最近修订</p>{[reader, ...[...reader.history].reverse()].map(version => <button key={version.version} className={selectedVersion.version === version.version ? 'active' : ''} disabled={busy} aria-pressed={selectedVersion.version === version.version} onClick={() => { setReaderVersion(version.version); setReaderError('') }}><strong>v{version.version}<span>{version.version === reader.version ? '当前版本' : labels[version.status]}</span></strong><small>{fmtTime(version.updated_at)}</small><span>{version.title}</span></button>)}{!reader.history.length && <small>保存修改后，可在这里查看和恢复旧版本。</small>}</aside>}<div className="knowledge-reader-document"><header><div className="knowledge-document-labels"><span className={'pref-tag ' + selectedVersion.status}>{labels[selectedVersion.status]}</span><span>v{selectedVersion.version}{selectedVersion.version !== reader.version ? ' · 历史版本' : ''}</span></div><h2>{selectedVersion.title}</h2><p>{scope(selectedVersion)}<span>·</span>{audience(selectedVersion)}<span>·</span>{fmtTime(selectedVersion.updated_at)}</p><div className="knowledge-source">来源：{sourceLink ? <a href={sourceLink} target="_blank" rel="noopener noreferrer">{selectedVersion.source}</a> : selectedVersion.source || '未填写'}</div>{selectedVersion.origin && <p className="knowledge-origin">采集于 {fmtTime(selectedVersion.origin.collected_at)} · {selectedVersion.origin.path} · 第 {selectedVersion.origin.part}/{selectedVersion.origin.total_parts} 部分</p>}{!!selectedVersion.tags.length && <div className="knowledge-document-tags">{selectedVersion.tags.map(tag => <span key={tag}>#{tag}</span>)}</div>}</header>{selectedVersion.version !== reader.version && <div className="knowledge-version-note"><History size={15}/><span>正在阅读历史版本。恢复会创建新版本，并保留当前内容的修订记录。</span></div>}{readerRaw ? <pre className="knowledge-raw">{selectedVersion.content}</pre> : <Markdown content={selectedVersion.content}/>}</div></div>
    </Modal>}

    {editor && <Modal wide title={editor.item ? `编辑知识 · v${editor.item.version}` : '新建知识'} onClose={closeEditor} footer={<div className="knowledge-modal-actions">{editor.item && <button className="btn danger" disabled={busy} onClick={() => void remove(editor.item!)}><Trash2 size={14}/>删除</button>}<span className="knowledge-dirty-state">{dirty ? '有未保存的修改' : editor.item ? '内容已保存' : '填写内容后保存'}</span><span className="grow"/><button className="btn" disabled={busy} onClick={closeEditor}>取消</button><button className="btn primary" disabled={busy || !dirty || !!tagsError || !editor.form.title.trim() || !editor.form.content.trim() || (editor.form.status === 'published' && !editor.form.source.trim())} onClick={() => void save()}>{busy ? '保存中…' : editor.form.status === 'published' ? '保存并发布' : editor.form.status === 'archived' ? '保存并归档' : '保存草稿'}</button></div>}>
      {editorError && <Failure error={editorError}/>}<fieldset className="pref-fieldset" disabled={busy}><Field label="知识标题"><input autoFocus maxLength={160} value={editor.form.title} placeholder="例如：像素游戏美术与导出规范" onChange={e => change({ title: e.target.value })}/></Field><div className="knowledge-editor-heading"><span>知识内容</span><div className="knowledge-view-switch" aria-label="编辑显示方式"><button type="button" className={!editorPreview ? 'active' : ''} aria-pressed={!editorPreview} onClick={() => setEditorPreview(false)}><Edit3 size={13}/>编辑</button><button type="button" className={editorPreview ? 'active' : ''} aria-pressed={editorPreview} onClick={() => setEditorPreview(true)}><BookOpen size={13}/>预览</button></div></div>{editorPreview ? <div className="knowledge-editor-preview"><Markdown content={editor.form.content}/></div> : <div className="pref-field"><textarea aria-label="知识内容" className="knowledge-content-input" rows={12} maxLength={16000} value={editor.form.content} placeholder="记录经过验证的规则、步骤和经验…" onChange={e => change({ content: e.target.value })}/></div>}<p className="pref-hint knowledge-content-hint">{editor.form.content.length} / 16000 · 支持标题、列表、引用、代码块和链接；HTML 按文本显示。</p><Field label="来源" hint="发布前必填，可填写文档名称、项目记录或可核验链接。"><input maxLength={600} value={editor.form.source} placeholder="文档名称、项目记录或 https://…" onChange={e => change({ source: e.target.value })}/></Field><Field label="标签" hint={tagsError || `用逗号分隔，最多 12 个，每个最多 40 字。已添加 ${normalizedTags.length} 个。`}><input value={tags} maxLength={600} aria-invalid={!!tagsError} onChange={e => setTags(e.target.value)} placeholder="美术，像素风，导出"/></Field><div className="pref-form-grid"><Field label="适用范围"><select value={editor.form.project_id || ''} onChange={e => change({ project_id: e.target.value || null })}><option value="">所有项目</option>{editor.form.project_id && !projects.some(project => project.id === editor.form.project_id) && <option value={editor.form.project_id}>原项目已删除，请重新选择</option>}{projects.map(project => <option value={project.id} key={project.id}>{project.name}</option>)}</select></Field><Field label="发布状态"><select value={editor.form.status} onChange={e => change({ status: e.target.value as KnowledgeStatus })}><option value="draft">草稿 · 暂不用于任务</option><option value="published">已发布 · 用于新任务</option><option value="archived">已归档 · 停止引用</option></select></Field></div><Field label="适用专家（不选表示全部）" hint="任务中只有这些专家能看到并查阅这条知识。"><div className="pref-checks">{roles.map(role => <label key={role.id}><input type="checkbox" checked={editor.form.roles.includes(role.id)} onChange={e => change({ roles: e.target.checked ? [...editor.form.roles, role.id] : editor.form.roles.filter(id => id !== role.id) })}/>{role.name}</label>)}</div></Field><Field label="适用引擎（不选表示全部）"><div className="pref-checks">{engines.map(engine => <label key={engine.id}><input type="checkbox" checked={editor.form.engines.includes(engine.id)} onChange={e => change({ engines: e.target.checked ? [...editor.form.engines, engine.id] : editor.form.engines.filter(id => id !== engine.id) })}/>{engine.name}</label>)}</div></Field></fieldset>
    </Modal>}
  </div>
}
