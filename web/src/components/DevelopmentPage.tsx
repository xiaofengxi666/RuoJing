import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Check, CheckCircle2, ChevronDown, Code2, Copy, Download, FileJson, FolderInput, History, LoaderCircle, Play, Plus, RefreshCw, RotateCcw, Save, Send, Square, Trash2, Upload, WandSparkles, X } from 'lucide-react'
import { errMsg } from '../api'
import { capabilitySpec, draftCapabilities, isMcpCapability } from '../capabilities'
import { useMeta } from '../meta'
import { developmentApi } from '../development-api'
import { DEVELOPMENT_LABELS, copyDevelopmentArtifact, developmentHasChanges, developmentJson, developmentStatus, draftSummary, exportDevelopment, importDevelopment, parseDevelopmentJson, refreshDevelopmentDraft, trialEngines } from '../development'
import type { DevelopmentArtifact, DevelopmentCatalog, DevelopmentDraft, DevelopmentFilters, DevelopmentKind, DevelopmentSummary } from '../development'
import type { EngineId, SkillFields, TeamFields } from '../types'
import { CapabilityBadges } from './CapabilityBindings'
import type { CapabilityKind } from './CapabilityPage'
import DevelopmentEditor from './DevelopmentEditor'
import DevelopmentLibrary, { developmentIcons as icons } from './DevelopmentLibrary'
import DevelopmentProjectDialog from './DevelopmentProjectDialog'
import StudioPageHeading from './StudioPageHeading'
import SkillHubExport from './settings/SkillHubExport'
import { Failure, Field, Loading, useUnsaved } from './settings/controls'
import './settings/settings.css'
import './settings/settings-center.css'
import './development.css'

const libraryKinds: Record<DevelopmentKind, CapabilityKind> = { skill: 'skills', expert: 'experts', plugin: 'extensions' }
const examples: Record<DevelopmentKind, string[]> = {
  skill: ['创建一个融合 AI 生图与去底的原画角色精灵 Skill，未配置时降级到内置素材', '创建一个检查手机触控与布局的 Skill'],
  expert: ['创建一个融合 AI 生图、AI 3D 与 AI 音效的游戏资产制作专家组', '创建一个专注像素平台跳跃游戏的专家组'],
  plugin: ['制作一套像素美术交付工具包，包含融合生图能力的 Skill 和画布模板', '为这个插件补充资源命名与目录检查技能'],
}
const stamp = (value: string) => new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
const pendingTrial = (status: string) => !['completed', 'failed', 'cancelled', 'interrupted', 'missing'].includes(status)
// 记录状态的色调：完成为绿，失败类为红，已停止为灰，其余进行中的状态用品牌色。
const statusTone = (status: string) => status === 'completed' ? 'ok' : ['failed', 'interrupted', 'missing'].includes(status) ? 'danger' : ['cancelled', 'paused'].includes(status) ? 'idle' : 'busy'
const cachedText = (type: 'prompt' | 'trial', id: string, fallback = '') => {
  try { return sessionStorage.getItem(`ruojing.development.${type}:${id}`) ?? fallback } catch { return fallback }
}
type Panel = 'edit' | 'trial' | 'history' | 'install'
type Props = { initialKind?: DevelopmentKind; onOpenProject: (pid: string, runId?: string) => void; onLibrary: (kind: CapabilityKind) => void; onSettings: () => void; onProjectsChanged: () => void }

export default function DevelopmentPage({ initialKind, onOpenProject, onLibrary, onSettings, onProjectsChanged }: Props) {
  const { llm } = useMeta()
  const [catalog, setCatalog] = useState<DevelopmentCatalog | null>(null)
  const [items, setItems] = useState<DevelopmentSummary[]>([])
  const [loaded, setLoaded] = useState(false)
  const [filters, setFilters] = useState<DevelopmentFilters>({ kind: initialKind ?? 'all', query: '', status: 'all', sort: 'updated' })
  const [refreshing, setRefreshing] = useState(false)
  const [draft, setDraft] = useState<DevelopmentDraft | null>(null)
  const [artifact, setArtifact] = useState<DevelopmentArtifact | null>(null)
  const [jsonMode, setJsonMode] = useState(false)
  const [jsonText, setJsonText] = useState('')
  const [panel, setPanel] = useState<Panel>('edit')
  const [prompt, setPrompt] = useState('')
  const [trialPrompt, setTrialPrompt] = useState('')
  const [engine, setEngine] = useState<EngineId>('web')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const noticeTimer = useRef<number | undefined>(undefined)
  // 操作结果用页内轻提示，几秒后自动消失；出现错误时让位给错误横幅。
  const notify = useCallback((text: string) => {
    window.clearTimeout(noticeTimer.current)
    setNotice(text)
    noticeTimer.current = window.setTimeout(() => setNotice(''), 4000)
  }, [])
  useEffect(() => { if (error) setNotice('') }, [error])
  useEffect(() => () => window.clearTimeout(noticeTimer.current), [])
  const [remoteDraft, setRemoteDraft] = useState<DevelopmentDraft | null>(null)
  const [chatOpen, setChatOpen] = useState(() => !window.matchMedia('(max-width: 850px)').matches)
  const [conversionOpen, setConversionOpen] = useState(false)
  const upload = useRef<HTMLInputElement>(null)
  const messageList = useRef<HTMLDivElement>(null)
  const autoScroll = useRef(true)
  const busyRef = useRef('')
  const listRequest = useRef(0)
  const dirty = useMemo(() => !!draft && developmentHasChanges(draft.artifact, artifact, jsonMode ? jsonText : undefined), [draft?.artifact, artifact, jsonMode, jsonText])
  const dirtyRef = useRef(dirty)
  const draftRef = useRef(draft)
  dirtyRef.current = dirty
  draftRef.current = draft
  useUnsaved(dirty)
  const generating = draft?.calls.some(call => call.status === 'running') ?? false
  const polling = generating || (draft?.trials.some(trial => pendingTrial(trial.status)) ?? false)
  const blocked = !!busy || generating
  const installed = draft?.installations.find(item => item.digest === draft.digest && item.available)
  const changePrompt = (value: string) => {
    setPrompt(value)
    try { if (draftRef.current) sessionStorage.setItem('ruojing.development.prompt:' + draftRef.current.id, value) } catch { /* Optional draft cache. */ }
  }
  const changeTrialPrompt = (value: string) => {
    setTrialPrompt(value)
    try { if (draftRef.current) sessionStorage.setItem('ruojing.development.trial:' + draftRef.current.id, value) } catch { /* Optional draft cache. */ }
  }

  const remember = useCallback((next: DevelopmentDraft) => {
    listRequest.current++
    setDraft(next); draftRef.current = next
    dirtyRef.current = false; setRemoteDraft(null)
    setArtifact(structuredClone(next.artifact)); setJsonText(developmentJson(next.artifact))
    setItems(values => [draftSummary(next), ...values.filter(item => item.id !== next.id)])
  }, [])
  const open = useCallback((next: DevelopmentDraft) => {
    remember(next); setPanel('edit'); setJsonMode(false); setTrialPrompt(cachedText('trial', next.id, next.trial_prompt))
    setPrompt(cachedText('prompt', next.id)); autoScroll.current = true
  }, [remember])

  const load = useCallback(async () => {
    const request = ++listRequest.current
    setError(''); setRefreshing(true)
    try {
      const [nextCatalog, nextItems] = await Promise.all([developmentApi.catalog(), developmentApi.list()])
      if (request === listRequest.current) { setCatalog(nextCatalog); setItems(nextItems) }
    } catch (failure) { if (request === listRequest.current) setError(errMsg(failure)) }
    finally { if (request === listRequest.current) { setLoaded(true); setRefreshing(false) } }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { if (initialKind) setFilters(current => ({ ...current, kind: initialKind })) }, [initialKind])
  useEffect(() => {
    const media = window.matchMedia('(max-width: 850px)')
    const resize = () => setChatOpen(!media.matches)
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  useEffect(() => {
    if (chatOpen && autoScroll.current && messageList.current) messageList.current.scrollTop = messageList.current.scrollHeight
  }, [draft?.id, draft?.messages.length, generating, chatOpen])

  const homeGenerating = !draft && items.some(item => item.generating)
  useEffect(() => {
    if (!homeGenerating || refreshing) return
    let stopped = false, waiting = false
    const timer = window.setInterval(async () => {
      if (waiting || busyRef.current || document.hidden) return
      waiting = true
      const request = ++listRequest.current
      try {
        const next = await developmentApi.list()
        if (!stopped && request === listRequest.current && !draftRef.current) setItems(next)
      } catch (failure) { if (!stopped) setError(errMsg(failure)) } finally { waiting = false }
    }, 2400)
    return () => { stopped = true; window.clearInterval(timer) }
  }, [homeGenerating, refreshing])

  useEffect(() => {
    if (!catalog || !draft) return
    const eligible = trialEngines(draft.kind, draft.artifact, catalog.engines.map(entry => entry.id))
    setEngine(current => eligible.includes(current) ? current : eligible[0] ?? 'web')
  }, [catalog, draft?.kind, draft?.digest])

  useEffect(() => {
    if (!draft) return
    const id = draft.id
    let stopped = false, waiting = false
    const refresh = async () => {
      if (waiting || busyRef.current || document.hidden) return
      waiting = true
      try {
        const next = await developmentApi.get(id)
        if (!stopped && !busyRef.current && draftRef.current?.id === id && next.version >= draftRef.current.version) {
          const current = draftRef.current
          const finished = current.calls.some(call => call.status === 'running') && !next.calls.some(call => call.status === 'running')
          if (!dirtyRef.current && next.digest !== current.digest) remember(next)
          else {
            const merged = refreshDevelopmentDraft(current, next, dirtyRef.current)
            setDraft(merged); draftRef.current = merged
            setItems(values => [draftSummary(next), ...values.filter(item => item.id !== next.id)])
            setRemoteDraft(dirtyRef.current && current.digest !== next.digest ? next : null)
          }
          if (finished) { setTrialPrompt(cachedText('trial', id, next.trial_prompt)); notify(next.calls.at(-1)?.status === 'completed' ? '草稿已生成并保存，可以继续编辑或试运行。' : '生成已结束，原草稿已保留。') }
        }
      } catch (failure) { if (!stopped) setError(errMsg(failure)) } finally { waiting = false }
    }
    const timer = polling ? window.setInterval(() => void refresh(), 1800) : undefined
    window.addEventListener('focus', refresh)
    return () => { stopped = true; window.clearInterval(timer); window.removeEventListener('focus', refresh) }
  }, [draft?.id, polling, remember, notify])

  const leaveEdits = () => !dirty || window.confirm('有尚未保存的开发内容，确定放弃这些修改吗？')
  const action = async (label: string, work: () => Promise<DevelopmentDraft>, message?: string) => {
    if (busyRef.current) return undefined
    busyRef.current = label
    setBusy(label); setError('')
    try { const next = await work(); remember(next); if (message) notify(message); return next }
    catch (failure) { setError(errMsg(failure)); return undefined } finally { busyRef.current = ''; setBusy(''); setRefreshing(false) }
  }
  const create = async (kind: DevelopmentKind) => {
    if (!leaveEdits()) return
    const next = await action('create', () => developmentApi.create(kind))
    if (next) open(next)
  }
  const select = async (id: string) => {
    if (!leaveEdits()) return
    const next = await action('load', () => developmentApi.get(id))
    if (next) open(next)
  }
  const save = async (returnToForm = false) => {
    if (!draft || blocked) return undefined
    let value: unknown = artifact
    if (jsonMode) {
      try { value = parseDevelopmentJson(jsonText) } catch (failure) { setError(errMsg(failure)); return undefined }
    }
    const next = await action('save', () => developmentApi.save(draft, value), '结构与引用已校验，草稿已保存。')
    if (next && returnToForm) setJsonMode(false)
    return next
  }
  const saveRef = useRef(save)
  saveRef.current = save
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (event.target instanceof Element && event.target.closest('[role="dialog"]')) return
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's' && !event.isComposing && draftRef.current) {
        event.preventDefault()
        if (dirtyRef.current && !busyRef.current) void saveRef.current()
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [])
  const duplicate = async () => {
    if (!draft || dirty || blocked) return
    const copy = copyDevelopmentArtifact(draft.artifact, items.filter(item => item.kind === draft.kind).map(item => item.name))
    const next = await action('duplicate', () => developmentApi.create(draft.kind, copy), '已创建独立副本，可以继续编辑。')
    if (next) open(next)
  }
  const discard = () => {
    if (!draft || blocked || !leaveEdits()) return
    remember(remoteDraft ?? draft); setError(''); notify('已恢复到保存的内容。')
  }
  const formatJson = () => {
    try { setJsonText(JSON.stringify(parseDevelopmentJson(jsonText), null, 2)); setError(''); notify('JSON 已格式化。') }
    catch (failure) { setError(errMsg(failure)) }
  }
  const generate = async () => {
    if (!draft || prompt.trim().length < 2 || !llm?.configured || dirty || blocked) return
    autoScroll.current = true
    const next = await action('generate', () => developmentApi.generate(draft, prompt.trim(), crypto.randomUUID()))
    if (next) { changePrompt(''); setPanel('edit') }
  }
  const converted = async (next: DevelopmentDraft, refine: boolean) => {
    setConversionOpen(false); open(next)
    notify(`已从「${next.source_project?.name ?? '游戏项目'}」创建${DEVELOPMENT_LABELS[next.kind]}草稿。`)
    if (refine) {
      const instruction = `请根据来源项目资料，将当前${DEVELOPMENT_LABELS[next.kind]}草稿提炼成适用于同类新项目的资源。保留有依据的具体方法、角色分工和验收要求，区分已记录的事实与待验证建议。${next.source_project?.focus ? `\n重点：${next.source_project.focus}` : ''}`
      await action('generate', () => developmentApi.generate(next, instruction, crypto.randomUUID()))
    }
  }
  const importFile = async (file?: File) => {
    if (!file || busyRef.current || !leaveEdits()) { if (upload.current) upload.current.value = ''; return }
    busyRef.current = 'import'
    setBusy('import'); setError('')
    try {
      if (file.size > 512_000) throw new Error('请选择不超过 512 KB 的资源 JSON。')
      const imported = importDevelopment(await file.text())
      if (imported.kind === 'expert' && catalog) {
        const preset = imported.artifact as TeamFields
        if (Array.isArray(preset.skill_ids)) {
          const available = new Set(catalog.skills.filter(skill => (!skill.engines.length || skill.engines.includes(preset.engine)) &&
            (!skill.roles.length || preset.members?.some(member => skill.roles.includes(member.role)))).map(skill => skill.id))
          const missing = preset.skill_ids.filter(id => !available.has(id))
          if (missing.length) {
            if (!window.confirm(`此专家预设有 ${missing.length} 项 Skill 在本机不可用。导入时移除这些引用，随后在编辑器中重新绑定，是否继续？`)) return
            imported.artifact = { ...preset, skill_ids: preset.skill_ids.filter(id => available.has(id)) }
          }
        }
      }
      open(await developmentApi.create(imported.kind, imported.artifact)); notify('已导入为独立开发草稿。')
    } catch (failure) { setError(errMsg(failure)) } finally { busyRef.current = ''; setBusy(''); setRefreshing(false); if (upload.current) upload.current.value = '' }
  }
  const download = () => {
    if (!draft || blocked || dirty) return
    const file = exportDevelopment(draft)
    const url = URL.createObjectURL(new Blob([file.content], { type: 'application/json;charset=utf-8' }))
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = file.filename; anchor.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 60000)
    notify(`已导出 ${file.filename}`)
  }
  const remove = async () => {
    if (!draft || blocked || !window.confirm(`删除开发草稿「${draft.name}」？已安装的副本和试运行项目会保留。`)) return
    busyRef.current = 'delete'
    setBusy('delete'); setError('')
    try {
      await developmentApi.remove(draft)
      setItems(values => values.filter(item => item.id !== draft.id)); setDraft(null); draftRef.current = null; setArtifact(null); notify('开发草稿已删除。')
      try { sessionStorage.removeItem('ruojing.development.prompt:' + draft.id); sessionStorage.removeItem('ruojing.development.trial:' + draft.id) } catch { /* Optional draft cache. */ }
    } catch (failure) { setError(errMsg(failure)) } finally { busyRef.current = ''; setBusy('') }
  }
  const startTrial = async () => {
    if (!draft || dirty || blocked || !llm?.configured || trialPrompt.trim().length < 2) return
    const next = await action('trial', () => developmentApi.trial(draft, trialPrompt.trim(), engine, crypto.randomUUID()))
    if (next) {
      onProjectsChanged()
      const trial = next.trials[0]
      if (trial && trial.status !== 'failed') notify('已创建独立试运行项目。打开任务记录，确认计划后继续执行。')
      else setError('试运行未能启动，请查看记录中的原因。')
    }
  }
  const eligibleEngines = draft && catalog ? trialEngines(draft.kind, draft.artifact, catalog.engines.map(entry => entry.id)) : []
  const declaredCapabilities = draft ? draftCapabilities(draft.kind, draft.artifact) : []
  const missingCapabilities = declaredCapabilities.filter(entry => !capabilitySpec(entry.id, catalog?.capabilities).configured)
  const importActions = <>
    <button className={`btn${draft ? ' small' : ''}`} disabled={!!busy} onClick={() => upload.current?.click()}>{busy === 'import' ? <LoaderCircle className="spin" size={15}/> : <Upload size={15}/>}导入资源</button>
    <button className={`btn ${draft ? 'small' : 'primary'}`} disabled={!!busy || !catalog} onClick={() => { if (leaveEdits()) setConversionOpen(true) }}><FolderInput size={15}/>从项目提炼</button>
  </>

  return <section className={`preferences-page development-page${draft ? ' is-editing' : ''}`} aria-labelledby="development-title">
    <div className="development-toast" role="status">{notice && <span><CheckCircle2 size={16} aria-hidden="true"/>{notice}</span>}</div>
    {draft ? <header className="development-header">
      <button className="btn small development-back" disabled={!!busy} onClick={() => { if (leaveEdits()) { setDraft(null); draftRef.current = null; setArtifact(null); setError(''); void load() } }}><ArrowLeft size={15}/>开发项目</button>
      <div className="development-import-actions">{importActions}</div>
    </header> : <StudioPageHeading className="development-header" id="development-title" icon={Code2} title="生态开发" description="创建、试运行和分享自己的技能、专家预设与插件包。">{importActions}</StudioPageHeading>}
    <input ref={upload} type="file" accept=".json,application/json" hidden aria-label="导入开发资源" onChange={event => void importFile(event.target.files?.[0])}/>
    {error && <div className="development-feedback"><div className="development-error"><Failure error={error} retry={!draft ? () => void load() : undefined}/><button aria-label="关闭错误提示" onClick={() => setError('')}><X size={15}/></button></div></div>}
    {!loaded && <Loading/>}
    {!draft ? <DevelopmentLibrary items={items} filters={filters} onFilters={setFilters} loaded={loaded} ready={!!catalog} modelConfigured={!!llm?.configured} busy={!!busy} refreshing={refreshing} onCreate={kind => void create(kind)} onOpen={id => void select(id)} onRefresh={() => void load()}/> : catalog && artifact && <>
      <div className="development-draft-head"><span className={`development-symbol small kind-${draft.kind}`} aria-hidden="true">{(() => { const Icon = icons[draft.kind]; return <Icon size={18}/> })()}</span><div className="development-draft-title" id="development-title"><h2>{draft.name}</h2><span>{DEVELOPMENT_LABELS[draft.kind]} · 草稿 v{draft.revision}<em className={`development-state ${dirty ? 'warn' : 'ok'}`}>{dirty ? '有未保存修改' : '结构已校验'}</em></span></div><div className="development-draft-actions">
        <button className="btn small" disabled={blocked || dirty} title={dirty ? '保存修改后即可创建副本' : '基于当前保存的内容创建独立草稿'} onClick={() => void duplicate()}>{busy === 'duplicate' ? <LoaderCircle className="spin" size={14}/> : <Copy size={14}/>}创建副本</button>
        <button className="btn small" disabled={blocked || dirty} title={dirty ? '保存修改后即可导出' : '导出当前资源 JSON'} onClick={download}><Download size={14}/>导出</button>
        {/* 已安装是状态而不是待办，用标记代替一个永远点不了的主按钮。 */}
        {installed ? <span className="development-installed"><Check size={14}/>此稿已安装</span> : <button className="btn small primary" disabled={blocked || dirty} title={dirty ? '保存修改后即可安装' : undefined} onClick={() => void action('install', () => developmentApi.install(draft), '已安装副本，可在对应能力中心使用。')}>{busy === 'install' ? <LoaderCircle className="spin" size={14}/> : <Plus size={14}/>}{draft.installations.length ? '安装新副本' : '安装到本机'}</button>}
      </div></div>
      {draft.source_project && <div className="development-source-banner"><FolderInput size={18}/><div><strong>提炼自：{draft.source_project.name}</strong><small>{draft.source_project.engine.toUpperCase()} · {draft.source_project.run_count} 次任务记录 · {stamp(draft.source_project.captured_at)} 的项目快照{draft.source_project.available === false ? ' · 来源项目已移除' : ''}</small></div><button className="btn small" disabled={draft.source_project.available === false || !!busy} onClick={() => { if (leaveEdits()) onOpenProject(draft.source_project!.project_id) }}><ArrowUpRight size={14}/>查看来源项目</button></div>}
      {remoteDraft && <div className="development-pending" role="alert"><span>另一窗口已更新此项目。当前编辑仍保留，请保留需要的内容后重新载入最新草稿。</span><button className="btn small" disabled={blocked} onClick={() => { if (leaveEdits()) void action('refresh', () => developmentApi.get(draft.id), '已载入最新草稿。') }}><RefreshCw size={14}/>重新载入</button></div>}
      <div className="development-workbench">
        <aside className={`development-chat${chatOpen ? '' : ' collapsed'}`}><header><div><span><WandSparkles size={17}/>和 AI 一起开发{generating && !chatOpen && <LoaderCircle className="spin" size={14}/>}</span><small>{llm?.model || '配置模型，开启 AI 辅助创作'}</small></div><button aria-expanded={chatOpen} aria-controls="development-chat-body" aria-label={chatOpen ? '收起 AI 对话' : '展开 AI 对话'} onClick={() => setChatOpen(value => !value)}><ChevronDown size={17}/></button></header>
          <div id="development-chat-body" hidden={!chatOpen}>
          <div className="development-messages" ref={messageList} role="log" aria-label="开发对话" aria-live="polite" onScroll={event => { const node = event.currentTarget; autoScroll.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80 }}>
          {!draft.messages.length ? <div className="development-chat-welcome"><span className="development-chat-welcome-mark"><WandSparkles size={24} strokeWidth={1.5}/></span><h3>从你的一个想法开始</h3><p>说说它需要解决什么问题。使用场景、工作步骤、交付要求，都可以聊。</p><small>试试这样描述</small>{examples[draft.kind].map(example => <button key={example} disabled={blocked} onClick={() => { changePrompt(example); document.getElementById('development-prompt')?.focus() }}>{example}<ArrowUpRight size={14}/></button>)}</div> : draft.messages.map((message, i) => <div className={`development-message ${message.role}`} key={`${message.at}-${i}`}><small>{message.role === 'user' ? '你' : '开发助手'}<time dateTime={message.at}>{stamp(message.at)}</time></small><p>{message.content}</p></div>)}
          {generating && <div className="development-generating" role="status"><LoaderCircle className="spin" size={17}/><span>正在生成并校验草稿…<small>结果会保留在这个开发项目中。</small></span></div>}
          {draft.calls.at(-1)?.error && !generating && <p className="development-call-error" role="alert">{draft.calls.at(-1)?.error}</p>}</div>
          <div className="development-composer"><textarea id="development-prompt" aria-label="开发需求" rows={3} maxLength={6000} disabled={blocked} value={prompt} onChange={event => changePrompt(event.target.value)} onKeyDown={event => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); void generate() } }} placeholder={`例如：${examples[draft.kind][0]}…`}/>
            {dirty && <small>请先保存编辑内容，再让 AI 继续修改。</small>}
            {!llm?.configured && <button className="development-setup" onClick={() => { if (leaveEdits()) onSettings() }}>配置模型，开始 AI 辅助开发<ArrowUpRight size={13}/></button>}
            <div><span>{prompt.length}/6000<kbd title="Ctrl 或 ⌘ + Enter 发送">Ctrl ↵</kbd></span>{generating ? <button className="btn small" disabled={!!busy} onClick={() => void action('cancel', () => developmentApi.cancel(draft), '已停止生成。')}><Square size={13}/>停止生成</button> : <button className="btn primary" disabled={blocked || dirty || prompt.trim().length < 2 || !llm?.configured} onClick={() => { autoScroll.current = true; void generate() }}>{busy === 'generate' ? <LoaderCircle className="spin" size={14}/> : <Send size={14}/>}{draft.messages.length ? '继续修改' : '生成草稿'}</button>}</div>
          </div>
          </div>
        </aside>
        <div className="development-main"><nav className="development-tabs" role="tablist" aria-label="开发工作区">{([['edit', '内容编辑', Code2], ['trial', '试运行', Play], ['history', '版本与记录', History], ['install', '安装与分享', Upload]] as const).map(([key, label, Icon], index) => <button key={key} id={`development-tab-${key}`} role="tab" aria-selected={panel === key} aria-controls="development-tabpanel" tabIndex={panel === key ? 0 : -1} aria-current={panel === key ? 'page' : undefined} onClick={() => setPanel(key)} onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
          event.preventDefault()
          const next = event.key === 'Home' ? 0 : event.key === 'End' ? 3 : (index + (event.key === 'ArrowRight' ? 1 : 3)) % 4
          setPanel((['edit', 'trial', 'history', 'install'] as const)[next])
          event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus()
        }}><Icon size={15}/>{label}</button>)}</nav>
          <div className="development-panel" id="development-tabpanel" role="tabpanel" aria-labelledby={`development-tab-${panel}`}>
            {dirty && panel !== 'edit' && <div className="development-pending"><span>有未保存的内容。保存后即可试运行、安装或导出。</span><button className="btn small" onClick={() => setPanel('edit')}>返回编辑</button></div>}
            {panel === 'edit' && <><div className="development-editor-toolbar"><div><strong>{jsonMode ? '完整资源 JSON' : '资源内容'}</strong><small>{jsonMode ? '直接编辑资源结构，保存时校验字段与引用。' : '把你的方法和要求，整理成可复用的能力。'}</small></div><div className="development-editor-tools">{jsonMode && <button className="btn small" disabled={blocked} onClick={formatJson}><Code2 size={14}/>格式化</button>}<button className="btn small" disabled={blocked} onClick={() => { if (jsonMode) { if (dirty) void save(true); else { setArtifact(structuredClone(draft.artifact)); setJsonMode(false) } } else { setJsonText(developmentJson(artifact)); setJsonMode(true) } }}><FileJson size={14}/>{jsonMode ? dirty ? '校验并回到表单' : '回到表单' : '编辑完整 JSON'}</button></div></div>
              {jsonMode ? <textarea className="development-json" aria-label="完整资源 JSON" spellCheck={false} value={jsonText} disabled={blocked} onChange={event => setJsonText(event.target.value)} maxLength={128000}/> : <DevelopmentEditor kind={draft.kind} artifact={artifact} catalog={catalog} disabled={blocked} onChange={setArtifact}/>}
              <div className={`development-save${dirty ? ' has-changes' : ''}`}><span>{dirty ? '修改尚未保存' : `已保存 · ${stamp(draft.updated_at)}`}<small>Ctrl / ⌘ + S 快捷保存</small></span><div>{dirty && <button className="btn small" disabled={blocked} onClick={discard}><RotateCcw size={14}/>放弃修改</button>}<button className={`btn${dirty ? ' primary' : ''}`} disabled={blocked || !dirty} onClick={() => void save()}>{busy === 'save' ? <LoaderCircle className="spin" size={15}/> : <Save size={15}/>}{busy === 'save' ? '保存中…' : '校验并保存'}</button></div></div></>}
            {panel === 'trial' && <div className="development-fields"><div><h3>在独立项目中验证</h3><p className="pref-hint">使用当前保存的草稿创建测试项目，确认计划后执行。生成内容和实际调用记录会保留在任务页。{draft.kind === 'plugin' && '插件试运行加载适用的包内 Skill；画布模板可在安装后使用。'}</p></div>
              {declaredCapabilities.length > 0 && <div className={`capability-preflight${missingCapabilities.length ? ' has-missing' : ''}`}>
                <div className="capability-preflight-head">
                  <strong>融合外部 API 体检（{declaredCapabilities.length - missingCapabilities.length}/{declaredCapabilities.length} 已就绪）</strong>
                  {missingCapabilities.length > 0 && <div className="development-editor-tools">
                    {missingCapabilities.some(entry => !isMcpCapability(entry.id)) && <button type="button" className="btn small" onClick={() => { if (leaveEdits()) onSettings() }}>前往设置配置 API<ArrowUpRight size={13}/></button>}
                    {missingCapabilities.some(entry => isMcpCapability(entry.id)) && <button type="button" className="btn small" onClick={() => { if (leaveEdits()) onLibrary('extensions') }}>前往扩展中心配置 MCP<ArrowUpRight size={13}/></button>}
                  </div>}
                </div>
                <CapabilityBadges capabilities={declaredCapabilities} catalog={catalog.capabilities}/>
                {missingCapabilities.length > 0 && <ul>{missingCapabilities.map(entry => {
                  const spec = capabilitySpec(entry.id, catalog.capabilities)
                  return <li key={entry.id}>{spec.label}尚未配置：{entry.required ? '该 API 为必需项，请先在设置中配置后再验证完整流程。' : `试运行时将自动降级（${entry.fallback || spec.fallback}）。`}</li>
                })}</ul>}
              </div>}
              <Field label="试运行引擎"><select value={engine} disabled={blocked || dirty || draft.kind === 'expert'} onChange={event => setEngine(event.target.value as EngineId)}>{catalog.engines.filter(value => eligibleEngines.includes(value.id)).map(value => <option value={value.id} key={value.id}>{value.name}</option>)}</select></Field>
              <Field label="测试任务" hint="针对一个小范围需求，写明要观察的行为和结果。输入会在当前会话中保留。"><textarea aria-label="测试任务" rows={5} maxLength={6000} value={trialPrompt} disabled={blocked} onChange={event => changeTrialPrompt(event.target.value)}/></Field>
              <button className="btn primary development-trial-button" disabled={blocked || dirty || !llm?.configured || trialPrompt.trim().length < 2 || !eligibleEngines.includes(engine)} onClick={() => void startTrial()}><Play size={15}/>{busy === 'trial' ? '正在创建…' : '创建试运行项目'}</button>
              {!eligibleEngines.length && <p className="development-pending" role="status">当前资源没有可用于试运行的 Skill。请在内容编辑中启用 Skill，并检查适用引擎。</p>}
              {!llm?.configured && <button className="btn small" onClick={() => { if (leaveEdits()) onSettings() }}>配置试运行模型</button>}
              <h3 className="development-subhead">试运行记录 <span className="muted">{draft.trials.length}</span></h3>
              {!draft.trials.length ? <p className="pref-hint">尚未试运行。记录会标明使用的草稿版本，任务完成情况可在项目中核对。</p> : <div className="development-list">{draft.trials.map(trial => <article className="development-record" key={trial.request_id}><div><strong>草稿 v{trial.revision}<span className={`development-pill ${statusTone(trial.status)}`}>{developmentStatus(trial.status)}</span></strong><small>{stamp(trial.at)}{trial.digest !== draft.digest ? ' · 使用的是历史草稿' : ''}</small></div><p>{trial.prompt}</p>{trial.skills.length > 0 && <small>加载：{trial.skills.join('、')}</small>}{trial.capability_warnings && trial.capability_warnings.length > 0 && <p className="development-call-error">{trial.capability_warnings.join(' ')}</p>}{trial.error && <p className="development-call-error">{trial.error}</p>}{trial.summary && <details><summary>执行结果</summary><p>{trial.summary}</p></details>}
                {trial.status !== 'missing' && <button className="btn small" onClick={() => { if (leaveEdits()) onOpenProject(trial.project_id, trial.run_id ?? undefined) }}><ArrowUpRight size={14}/>{trial.run_id ? '查看任务与调用记录' : '打开测试项目'}</button>}</article>)}</div>}
            </div>}
            {panel === 'history' && <div className="development-fields"><div><h3>草稿版本</h3><p className="pref-hint">当前为 v{draft.revision}，保留最近 20 个历史版本。恢复会生成新版本。</p></div>
              {!draft.history.length ? <p className="pref-hint">编辑保存或 AI 生成后，会在这里保留之前的内容。</p> : <div className="development-versions">{[...draft.history].reverse().map(version => <div className="development-version" key={version.revision}><span><strong>v{version.revision} · {version.name}</strong><small>{stamp(version.at)}</small></span><button className="btn small" disabled={blocked || dirty} onClick={() => void action('restore', () => developmentApi.restore(draft, version.revision), `已将 v${version.revision} 的内容恢复为新草稿。`)}>恢复此版</button></div>)}</div>}
              <h3 className="development-subhead">模型调用记录</h3>
              {!draft.calls.length ? <p className="pref-hint">尚未调用模型，手动编辑模板也可以完成开发。</p> : <div className="development-list">{[...draft.calls].reverse().map(call => <article className="development-record" key={call.id}><div><span className={`development-pill ${statusTone(call.status)}`}>{developmentStatus(call.status)}</span><small>{stamp(call.started_at)} · {call.model}</small></div><p>{call.prompt}</p><small>{call.prompt_tokens === null || call.completion_tokens === null ? '服务商未报告完整 Token 用量' : `${call.prompt_tokens} 输入 / ${call.completion_tokens} 输出 Token`}{call.elapsed_ms !== null ? ` · ${(call.elapsed_ms / 1000).toFixed(1)} 秒` : ''}</small>{call.error && <p className="development-call-error">{call.error}</p>}</article>)}</div>}
            </div>}
            {panel === 'install' && <div className="development-fields"><div><h3>安装到你的能力库</h3><p className="pref-hint">安装会创建独立副本，可以在对应能力中心使用和编辑。修改草稿后，可另装一个新副本。</p></div>
              <div className="development-share-actions">{installed ? <span className="development-installed"><Check size={14}/>此稿已安装</span> : <button className="btn primary" disabled={blocked || dirty} onClick={() => void action('install', () => developmentApi.install(draft), '已安装到本机能力库。')}><Plus size={15}/>安装当前草稿</button>}<button className="btn" onClick={() => { if (leaveEdits()) onLibrary(libraryKinds[draft.kind]) }}><ArrowUpRight size={15}/>打开{draft.kind === 'skill' ? '技能中心' : draft.kind === 'expert' ? '专家中心' : '扩展中心'}</button><button className="btn" disabled={blocked || dirty} onClick={download}><Download size={15}/>导出资源</button></div>
              {draft.installations.length > 0 && <div className="development-list">{draft.installations.map(item => <article className="development-record" key={item.id}><div><strong>{item.name} · v{item.revision}</strong><span className={`development-pill ${item.available && !item.modified ? 'ok' : 'idle'}`}>{item.available ? item.modified ? '安装后有本地修改' : '副本可用' : '副本已移除'}</span></div><small>{stamp(item.at)} · {item.id}</small></article>)}</div>}
              {draft.kind === 'skill' && <SkillHubExport key={draft.id} skill={draft.artifact as SkillFields} disabled={blocked || dirty}/>}
              {draft.kind !== 'skill' && <p className="pref-hint">专家预设和插件包可导出 JSON，其他若境用户可在「生态开发」中导入。技能插件包也可直接从「扩展中心」安装。</p>}
              <div className="development-maintenance"><span><strong>草稿维护</strong><small>删除只移除这份开发草稿，已安装的副本和试运行项目会保留。</small></span><button className="btn small" disabled={blocked} onClick={() => { if (leaveEdits()) void action('refresh', () => developmentApi.get(draft.id), '已载入最新草稿。') }}><RefreshCw size={14}/>重新载入</button><button className="btn small danger" disabled={blocked} onClick={() => void remove()}><Trash2 size={14}/>删除开发草稿</button></div>
            </div>}
          </div>
        </div>
      </div>
    </>}
    {conversionOpen && <DevelopmentProjectDialog initialKind={filters.kind === 'all' ? undefined : filters.kind} onClose={() => setConversionOpen(false)} onCreated={(next, refine) => void converted(next, refine)}/>}
  </section>
}
