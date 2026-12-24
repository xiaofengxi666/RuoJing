import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowDownToLine, AudioLines, BookOpen, Box, Brain, Check, ChevronDown, Cpu, DatabaseBackup, Gauge, HardDrive, Image, LayoutGrid, LoaderCircle, Monitor, Moon, Palette, RotateCcw, Save, Settings2, SlidersHorizontal, Sun, Video, Volume2, Wrench, Zap, type LucideIcon } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { QUALITY_OPTIONS, selectableQuality } from '../../production-quality'
import { modelDetails } from '../../model-picker'
import { modelPresets, protocolHints, protocolOptions } from '../../model-protocols'
import type { EnginePathKey, EnginePaths, Settings, SettingsPatch } from '../../types'
import { Failure, Field, Group, Loading, Secret, Toggle, useUnsaved } from './controls'
import MemorySettings from './MemorySettings'
import KnowledgeSettings from './KnowledgeSettings'
import SettingsOverview from './SettingsOverview'
import DataSettings from './DataSettings'
import EngineSettings from './EngineSettings'
import ModelLimitsSettings from './ModelLimitsSettings'
import CloudModelSettings from './CloudModelSettings'
import ModelPricesSettings from './ModelPricesSettings'
import TeamFusionSettings from './TeamFusionSettings'
import ExpertConnections from './ExpertConnections'
import SpeechSettings from './SpeechSettings'
import StoragePage from './StoragePage'
import DirectoryField from '../shared/DirectoryField'
import StudioPageHeading from '../shared/StudioPageHeading'
import StudioSearch from '../shared/StudioSearch'
import { changedSettings, readSettingsBackup } from './settings-transfer'
import './settings.css'
import './settings-center.css'

export type SettingsTab = 'overview' | 'general' | 'appearance' | 'llm' | 'image' | 'video' | 'tts' | 'game_audio' | 'model3d' | 'engines' | 'agent' | 'memory' | 'knowledge' | 'storage' | 'data'
const sections: { id: SettingsTab; name: string; icon: LucideIcon; group: string; desc: string; keywords?: string }[] = [
  { id: 'overview', name: '设置总览', icon: LayoutGrid, group: '工作空间', desc: '查看配置与最近的执行状态。', keywords: '能力 连接' },
  { id: 'general', name: '创作偏好', icon: SlidersHorizontal, group: '工作空间', desc: '设置新项目的保存位置、默认引擎与协作方式。', keywords: '默认项目目录 文件夹 维度 制作质量' },
  { id: 'appearance', name: '外观', icon: Palette, group: '工作空间', desc: '选择界面主题，调整动态效果。', keywords: '浅色 深色 暗色 夜间 跟随系统 减少动画' },
  { id: 'llm', name: '大语言模型', icon: Cpu, group: '模型与运行', desc: '使用 OpenAI、Anthropic 或 Google Gemini 协议连接专家团的模型。', keywords: '谷歌 Claude Responses Chat Completions API Key 密钥 服务地址 Base URL 推理 单价 代理' },
  { id: 'image', name: '图片生成', icon: Image, group: '模型与运行', desc: '为角色、场景和界面配置图片生成服务。', keywords: '可灵 Kling' },
  { id: 'video', name: '视频生成', icon: Video, group: '模型与运行', desc: '配置画布的文生视频和首帧图生视频服务。', keywords: '可灵 Kling OpenAI Videos API' },
  { id: 'tts', name: '语音生成', icon: Volume2, group: '模型与运行', desc: '使用 Fish Audio、MiniMax、火山引擎或 Qwen-TTS 为台词和旁白配音。', keywords: 'fishaudio qwentts 千问 百炼 豆包 语音合成' },
  { id: 'game_audio', name: '游戏音频', icon: AudioLines, group: '模型与运行', desc: '设置背景音乐与玩法音效的生成服务。' },
  { id: 'model3d', name: '3D 生成', icon: Box, group: '模型与运行', desc: '选择参数化建模或生成式 3D 服务。' },
  { id: 'engines', name: '引擎与工具', icon: Wrench, group: '模型与运行', desc: '连接本机的游戏引擎、Blender 与开发工具。' },
  { id: 'agent', name: 'Agent 运行', icon: Gauge, group: '模型与运行', desc: '控制专家团的执行步数、修复轮次和并发数量。', keywords: '重试 超时 试玩 预算 子代理 Claude Code DeepSeek Harness JiuwenSwarm' },
  { id: 'memory', name: '长期记忆', icon: Brain, group: '能力与知识', desc: '记住你的偏好，让协作更有默契。' },
  { id: 'knowledge', name: '知识库', icon: BookOpen, group: '能力与知识', desc: '沉淀规范与经验，为每次创作提供可靠的参考。' },
  { id: 'storage', name: '存储管理', icon: HardDrive, group: '数据管理', desc: '查看本机磁盘空间、数据与项目占用，清理应用缓存。' },
  { id: 'data', name: '备份与迁移', icon: DatabaseBackup, group: '数据管理', desc: '导出当前设置，或从备份文件导入配置。' },
]

export default function SettingsPage({ tab, onTab, onUpdates, onSaved }: {
  tab: SettingsTab; onTab: (tab: SettingsTab) => void; onUpdates: () => void; onSaved: () => void
}) {
  const { cloudModel } = useMeta()
  const page = useRef<HTMLDivElement>(null)
  const [search, setSearch] = useState('')
  const [navOpen, setNavOpen] = useState(false)
  const [memoryDraft, setMemoryDraft] = useState(false)
  const [memoryEditorKey, setMemoryEditorKey] = useState(0)
  const [restoring, setRestoring] = useState(false)
  const testGeneration = useRef(0)
  const [original, setOriginal] = useState<Settings | null>(null)
  const [form, setForm] = useState<Settings | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState('')
  const fillDetectedPaths = useCallback((paths: EnginePaths) => {
    setForm(current => {
      if (!current) return current
      const engines = { ...current.engines }
      for (const [key, path] of Object.entries(paths) as [EnginePathKey, string | null][]) {
        if (!engines[key]?.trim() && path) engines[key] = path
      }
      return { ...current, engines }
    })
  }, [])
  const dirty = !!original && JSON.stringify(form) !== JSON.stringify(original)
  useUnsaved(dirty || memoryDraft)
  useEffect(() => {
    setError('')
    setSearch('')
    setNavOpen(false)
    page.current?.scrollTo({ top: 0 })
  }, [tab])
  const load = useCallback(() => { setError(''); api.getSettings().then(s => { setOriginal(s); setForm(s) }).catch(e => setError(errMsg(e))) }, [])
  useEffect(load, [load])
  const set = (path: string, value: unknown) => {
    setForm(current => {
      if (!current) return current
      const next = structuredClone(current); const keys = path.split('.')
      let node = next as unknown as Record<string, unknown>
      for (const key of keys.slice(0, -1)) node = node[key] as Record<string, unknown>
      // 已保存的密钥（回显为 ***）属于旧地址，后端也不会让它跟到新地址；本次表单里刚填的密钥保留。
      if (keys.at(-1) === 'base_url' && node.base_url !== value && node.api_key === '***') node.api_key = ''
      if (keys[0] === 'game_audio' && keys.at(-1) === 'provider' && node.provider !== value) {
        node.api_key = ''
        node.model = ''
      }
      // 视觉模型名跟随服务地址：换地址后沿用主模型，预设会随后填入该服务的视觉模型。
      if (keys.at(-1) === 'base_url' && node.base_url !== value && Object.hasOwn(node, 'vision_model')) node.vision_model = ''
      node[keys[keys.length - 1]] = value
      return next
    }); setSaved(false); if (path.startsWith('llm.')) { setTestResult(''); testGeneration.current++ }
  }
  const get = (path: string) => path.split('.').reduce<unknown>((node, key) => (node as Record<string, unknown>)?.[key], form)
  const input = (path: string, label: string, hint?: string) => <Field label={label} hint={hint}><input value={String(get(path) ?? '')} onChange={e => set(path, e.target.value)}/></Field>
  const secret = (path: string) => <Field label="API Key" hint="密钥仅保存在本机且不会回显；留空保留已保存的密钥，点击清除才会删除。"><Secret value={String(get(path) ?? '')} onChange={v => set(path, v)}/></Field>
  const number = (path: string, label: string, min: number, max: number, step = 1) => <Field label={label} hint={`${min}–${max}`}><input type="number" min={min} max={max} step={step} value={Number(get(path) ?? min)} onChange={e => set(path, e.target.value === '' ? min : Number(e.target.value))}/></Field>
  const select = (path: string, label: string, options: [string, string][], displayValue?: string) => <Field label={label}><select value={displayValue ?? String(get(path) ?? '')} onChange={e => set(path, e.target.value)}>{options.map(([id, name]) => <option value={id} key={id}>{name}</option>)}</select></Field>
  const save = async () => {
    if (!form || !original || memoryDraft) return
    setSaving(true); setError('')
    try {
      const patch = changedSettings(original, form)
      // 换服务地址时显式带上视觉模型，否则后端会按「未指定」清空它。
      if (patch.llm && Object.hasOwn(patch.llm, 'base_url')) patch.llm = { ...patch.llm, vision_model: form.llm.vision_model }
      const value = await api.putSettings(patch); setOriginal(value); setForm(value); setSaved(true); onSaved()
    } catch (e) { setError(errMsg(e)) } finally { setSaving(false) }
  }
  const test = async () => {
    if (!form) return
    const generation = ++testGeneration.current
    setTesting(true); setTestResult(''); setError('')
    try {
      const { protocol, base_url, api_key, model } = form.llm
      const { settingsEffort, settingsEfforts } = modelDetails(model, form.llm)
      const result = await api.testModel({ protocol, base_url, api_key, model, reasoning_effort: settingsEffort })
      if (generation === testGeneration.current) {
        const mode = settingsEfforts.find(option => option.value === settingsEffort)?.label
        const status = result.notice || (settingsEffort !== 'auto' && mode ? `所选强度「${mode}」` : '')
        setTestResult([`连接成功 · ${result.model} · ${result.latency_ms} ms`, status].filter(Boolean).join(' · '))
      }
    } catch (e) {
      if (generation === testGeneration.current) setError(errMsg(e))
    } finally { setTesting(false) }
  }
  const resetSection = async () => {
    if (!form) return
    setRestoring(true); setError('')
    try {
      const defaults = await api.defaultSettings()
      const keys = tab === 'general' ? ['creation'] : tab === 'agent' ? ['agent', 'concurrency'] : [tab]
      const patch: SettingsPatch = Object.fromEntries(keys.map(key => [key, defaults[key as keyof Settings]]))
      if (tab === 'agent') patch.llm = { max_retries: defaults.llm.max_retries, max_stream_retries: defaults.llm.max_stream_retries,
        max_rate_limit_retries: defaults.llm.max_rate_limit_retries, post_tool_first_event_timeout: defaults.llm.post_tool_first_event_timeout }
      setForm(readSettingsBackup(JSON.stringify(patch), form).next); setSaved(false); setTestResult(''); testGeneration.current++
    } catch (e) { setError(errMsg(e)) } finally { setRestoring(false) }
  }
  const query = search.trim().toLowerCase()
  const matches = sections.filter(item => `${item.name} ${item.group} ${item.desc} ${item.id} ${item.keywords ?? ''}`.toLowerCase().includes(query))
  const expanded = navOpen || !!query
  const selectTab = (id: SettingsTab) => {
    if (id !== tab) onTab(id)
    else { setSearch(''); setNavOpen(false) }
  }
  const canReset = ['general', 'appearance', 'llm', 'image', 'video', 'tts', 'game_audio', 'model3d', 'engines', 'agent'].includes(tab)
  const section = sections.find(s => s.id === tab)!
  let content: ReactNode = null
  if (form) {
    if (tab === 'tts') content = <SpeechSettings value={form.tts} saved={JSON.stringify(form.tts) === JSON.stringify(original?.tts)} onChange={set}/>
    if (tab === 'game_audio') content = <>
      {(['music', 'sfx'] as const).map(kind => <Group key={kind} title={kind === 'music' ? '背景音乐' : '玩法音效'}>
        {select(`game_audio.${kind}.provider`, '生成服务商', [['custom', '自定义 HTTP 音频接口'], ['elevenlabs', 'ElevenLabs']], form.game_audio[kind].provider ?? 'custom')}
        <div className="pref-form-grid">
          {form.game_audio[kind].provider !== 'elevenlabs' && input(`game_audio.${kind}.base_url`, '生成接口 URL')}
          {input(`game_audio.${kind}.model`, '模型', form.game_audio[kind].provider === 'elevenlabs'
            ? kind === 'music' ? '留空使用 music_v1。' : '留空使用 eleven_text_to_sound_v2。' : undefined)}
        </div>
        {secret(`game_audio.${kind}.api_key`)}
      </Group>)}
    </>
    if (tab === 'overview') content = <SettingsOverview settings={form} onNavigate={onTab}/>
    if (tab === 'storage') content = <StoragePage/>
    if (tab === 'data') content = <DataSettings value={form} onApply={next => { setForm(next); setSaved(false); setTestResult(''); testGeneration.current++ }}/>
    if (tab === 'general') content = <><Group title="项目保存位置" description="首页直接创作和新建项目使用此默认位置；修改后仅影响新项目。"><DirectoryField label="默认项目目录（父文件夹）" value={form.creation.project_directory ?? ''} onChange={value => set('creation.project_directory', value)} disabled={saving} hint="每个游戏会创建独立子文件夹。留空使用应用管理的位置，也可在新建项目时单独更改。"/></Group><Group title="默认创作参数" description="应用于首页输入框和新建项目。选择首页创作模板后，以模板参数为准。"><div className="pref-form-grid">{select('creation.engine', '默认游戏引擎', [['web', 'HTML5 网页小游戏'], ['aot', 'AOT · Web + Windows'], ['wechat', '微信小程序'], ['android', 'Android 应用'], ['godot', 'Godot'], ['cocos', 'Cocos Creator'], ['unity', 'Unity'], ['unreal', 'Unreal Engine']])}{select('creation.dimension', '默认维度', [['2d', '2D · 平面游戏'], ['3d', '3D · 立体世界']])}{select('creation.mode', '默认协作方式', [['agent', '单智能体 · 独立制作与自测'], ['auto', '自动安排 · 按需求选择流程'], ['team', '专家团 · 自选成员协作'], ['expert', '单个专家 · 聚焦一项任务']])}{select('creation.quality', '默认网页游戏制作质量', QUALITY_OPTIONS.map(option => [option.id, option.label + ' · ' + option.title]), selectableQuality(form.creation.quality))}</div></Group><div className="pref-callout"><Zap size={21}/><div><strong>从想法到可玩的世界</strong><p>模型负责思考，Skill 提供方法，记忆保留偏好，知识库提供参考。你可以随时调整这些能力。</p></div></div><div className="pref-shortcuts">{sections.filter(s => ['memory', 'knowledge'].includes(s.id)).map(s => <button key={s.id} data-settings-tab onClick={() => onTab(s.id)}><s.icon size={22}/><strong>{s.name}</strong><span>{s.desc}</span></button>)}</div></>
    if (tab === 'appearance') content = <><Group title="界面主题" description="保存后应用到整个工作空间。"><div className="theme-options" role="radiogroup" aria-label="界面主题">{([{ id: 'light', name: '浅色', icon: Sun }, { id: 'dark', name: '深色', icon: Moon }, { id: 'system', name: '跟随系统', icon: Monitor }] as const).map(({ id, name, icon: Icon }) => <button type="button" role="radio" aria-checked={form.appearance.theme === id} className={form.appearance.theme === id ? 'active' : ''} key={id} onClick={() => set('appearance.theme', id)}><span className={`theme-sample ${id}`}><i/><b/><b/></span><span><Icon size={16}/>{name}{form.appearance.theme === id && <Check size={15}/>}</span></button>)}</div></Group><Group title="动态效果"><Toggle label="减少动画" hint="减少界面过渡与装饰动画，保留必要的加载状态。" checked={form.appearance.reduce_motion} onChange={v => set('appearance.reduce_motion', v)}/></Group></>
    if (tab === 'llm') {
      const model = modelDetails(form.llm.model, form.llm)
      content = <><Group title="模型连接">
      <div className="pref-presets">{modelPresets.map(preset => <button key={preset.name} onClick={() => {
        set('llm.protocol', preset.protocol)
        set('llm.base_url', preset.base_url)
        set('llm.model', preset.model)
        if (preset.base_url !== form.llm.base_url) set('llm.vision_model', preset.vision_model)
      }}>{preset.name}</button>)}</div>
      {select('llm.protocol', '模型协议', protocolOptions)}
      {input('llm.base_url', '服务地址 Base URL', protocolHints[form.llm.protocol ?? 'openai'])}
      {secret('llm.api_key')}<Toggle label="模型请求使用环境代理" hint="开启后，模型对话按后端的环境代理设置连接。关闭并保存后，后续对话将直连服务地址。" checked={form.llm.use_environment_proxy ?? true} onChange={v => set('llm.use_environment_proxy', v)}/><div className="pref-form-grid">{input('llm.model', '主模型', '需支持工具调用。')}{input('llm.vision_model', '视觉模型', '用于截图评审、资产视图与 QA 检查；留空沿用主模型。更换服务地址时会清空。')}</div>
      <div className="pref-test model-test">
        <button className="btn" disabled={testing || !form.llm.base_url || !form.llm.model} onClick={() => void test()}>{testing ? <LoaderCircle className="spin" size={15}/> : <Zap size={15}/>}测试连接</button>
        <small role="status">{testResult || '使用当前表单和所选强度测试。网关拒绝高级参数时可能补发一次，可能产生少量用量。'}</small>
      </div></Group>
      <ExpertConnections rows={form.llm.expert_connections ?? []} onChange={rows => set('llm.expert_connections', rows)}/><TeamFusionSettings llm={form.llm} onChange={value => set('llm.team_fusion', value)}/><Group title="按角色选择模型" description="留空沿用主模型；共用上方服务地址、API Key 和生成参数。保存后用于后续模型请求。"><div className="pref-form-grid">{input('llm.role_models.producer', '制作人模型', '用于规划与补充要求的任务安排。')}{input('llm.role_models.engineer', '工程师模型', '用于网页、Godot 和其他引擎工程师，需支持工具调用。')}{input('llm.role_models.qa', 'QA 模型', '用于 QA 与体验官的推理；图像检查仍使用视觉模型。')}{input('llm.role_models.summary', '摘要模型', '用于上下文压缩与交付总结。')}{input('llm.role_models.canvas', '画布模型', '用于规则画布的读取与 AI 修改建议；留空沿用主模型。')}</div></Group><Group title="自动安排的模型" description="仅用于自动安排；留空沿用角色模型。共用上方连接，模型需支持工具调用。QA、体验官及摘要继续使用各自的角色模型。"><div className="pref-form-grid">{input('llm.task_models.routing', '初始规划模型', '可选择擅长结构化规划的轻量模型。')}{input('llm.task_models.focused', '局部制作模型', '用于单一增量、资产或演出任务。')}{input('llm.task_models.complex', '复杂制作模型', '用于多任务协作和升级后的修复，建议选择能力更强的模型。')}</div></Group>
      <Group title="生成参数">
        <div className="pref-form-grid">
          {form.llm.protocol !== 'anthropic' && number('llm.temperature', 'Temperature', 0, 2, 0.1)}
          {number('llm.max_tokens', '最大输出 Tokens', 256, 131072, 256)}
          {number('llm.truncation_max_tokens', '截断后最大输出 Tokens（0 关闭）', 0, 131072, 256)}
          {select('llm.reasoning_effort', '思考强度', model.settingsEfforts.map(({ value, label }) => [value, label]), model.settingsEffort)}
        </div>
        {model.reasoningHint && <p className="pref-hint">{model.reasoningHint}</p>}
        {model.settingsEffort === 'persistent' && <p className="pref-hint">当前单任务时长上限为 {form.agent.max_task_seconds} 秒，启用持续推理不会延长预算。</p>}
        {model.settingsEffort === 'auto' && form.llm.reasoning_effort !== 'auto' && <p className="pref-hint" role="status">当前连接或模型能力不支持原来的思考强度，保存后将切换为「自动」。</p>}
        <p className="pref-hint">自动模式下，普通制作使用低强度，规划、复杂制作和验收使用高强度，摘要尽量减少思考，输出截断后逐级降低强度。输出上限与思考强度分别设置。截断后可临时提高输出上限，仍受模型能力和任务预算约束。设为 0 可关闭提升。截断的工具调用不会执行。</p>
        <Toggle label="显式提示词缓存" hint="仅对阿里云百炼上支持的千问模型（如 qwen-plus、qwen3.6-plus）和 OpenRouter 的 Claude 生效，其他模型不受影响。开启后可能替代隐式缓存；缓存写入和命中价格以实际账户报价为准，请在下方配置单价。建议先在项目工作空间的「用量与成本」中对比开启前后的缓存命中与写入 Token 再决定。" checked={form.llm.explicit_cache} onChange={v => set('llm.explicit_cache', v)}/></Group><Group title="模型能力表" description="为内置表未覆盖的模型补充上下文窗口和输出上限；留空时使用内置估算。"><ModelLimitsSettings value={form.llm.model_limits ?? []} onChange={value => set('llm.model_limits', value)}/></Group><Group title="模型单价与币种" description="按用户配置估算新请求的费用。"><ModelPricesSettings value={form.llm.model_prices ?? []} endpoint={form.llm.base_url} onChange={value => set('llm.model_prices', value)}/></Group></>
    }
    if (tab === 'llm' && cloudModel?.enabled) content = <><CloudModelSettings/>{!cloudModel.active && content}</>
    if (tab === 'image') content = <>
      <Group title="默认图片服务">{select('image.default', '服务商', [['qwen_maas', '华为云 · 千问图片'], ['dashscope', '通义万相'], ['openai', 'OpenAI 兼容'], ['comfyui', 'ComfyUI 本地'], ['kling', '可灵 AI']])}</Group>
      <Group title="华为云 · 千问图片" description="使用若境云账号生成图片。选择一张参考图即可编辑；费用计入网关绑定的华为云账户。">
        {select('image.qwen_maas.edit_model', '参考图编辑模型', [['qwen-image-edit-2509', 'Qwen Image Edit 2509'], ['qwen_image_edit', 'Qwen Image Edit']])}
      </Group>
      <Group title="可灵 AI · Kling Image 4.0">{secret('image.kling.api_key')}{input('image.kling.base_url', 'Base URL')}</Group>
      <Group title="通义万相 DashScope">{secret('image.dashscope.api_key')}<div className="pref-form-grid">{input('image.dashscope.model', '模型')}{input('image.dashscope.base_url', 'Base URL')}</div></Group>
      <Group title="OpenAI 兼容">{secret('image.openai.api_key')}<div className="pref-form-grid">{input('image.openai.base_url', 'Base URL')}{input('image.openai.model', '模型')}</div></Group>
      <Group title="ComfyUI 本地工作流">{input('image.comfyui.base_url', '服务地址')}<div className="pref-form-grid">{input('image.comfyui.checkpoint', 'Checkpoint')}{input('image.comfyui.workflow_path', '工作流文件路径')}</div></Group>
    </>
    if (tab === 'model3d') content = <><Group title="默认建模方式">{select('model3d.default', '服务商', [['parametric', 'Blender 参数化建模'], ['tripo', 'Tripo'], ['meshy', 'Meshy'], ['hunyuan3d_local', '混元 3D 本地']])}<p className="pref-hint">参数化建模需要本机 Blender；生成式服务需要对应 API 或本地服务。</p></Group><Group title="Tripo">{secret('model3d.tripo.api_key')}</Group><Group title="Meshy">{secret('model3d.meshy.api_key')}</Group><Group title="混元 3D 本地">{input('model3d.hunyuan3d_local.base_url', '服务地址')}</Group></>
    if (tab === 'video') content = <>
      <Group title="默认视频服务">{select('video.default', '服务商', [['vidu', '华为云 · Vidu Q3'], ['pixverse', '华为云 · PixVerse V6'], ['openai', 'OpenAI 兼容'], ['kling', '可灵 AI']])}</Group>
      <Group title="华为云 · Vidu 和 PixVerse" description="两者均可文生视频。Vidu 可选项目图片作为首帧，PixVerse V6 使用可公开访问的 HTTPS 首帧链接。费用计入网关绑定的华为云账户。">
        {select('video.vidu.model', 'Vidu Q3 型号', [['turbo', 'Q3 Turbo'], ['pro', 'Q3 Pro']])}
      </Group>
      <Group title="可灵 AI">{secret('video.kling.api_key')}<div className="pref-form-grid">
        {input('video.kling.base_url', 'Base URL')}
        {select('video.kling.model', '视频模型', [['kling-4.0', 'Kling 4.0'], ['kling-4.0-flash', 'Kling 4.0 Flash']])}
      </div></Group>
      <Group title="OpenAI 兼容 Videos API" description="用于画布中的视频生成节点，支持文字提示和首帧图片。填写服务商提供的模型名称，画幅与时长须为该模型支持的选项。">{secret('video.openai.api_key')}<div className="pref-form-grid">{input('video.openai.base_url', 'Base URL')}{input('video.openai.model', '视频模型名称')}</div><p className="pref-hint">服务需支持 POST /videos 提交、GET /videos/:id 查询及 GET /videos/:id/content 下载。生成的视频会保存在项目素材中。</p></Group>
    </>
    if (tab === 'engines' && original) content = <EngineSettings value={form.engines} savedValue={original.engines} onChange={(key, value) => set(`engines.${key}`, value)} onDetected={fillDetectedPaths}/>
    if (tab === 'agent') content = <><Group title="执行范围" description="剩余 4 步时提醒收尾。初始不少于 8 步且近期有新产出时，按初始步数续跑，自动续跑后最多 100 步；设为 0 可关闭。用量、时长预算跨续跑累计，执行中的工具在安全边界停止。单任务预算以任务为单位；整次运行预算由所有专家共享，0 关闭；额度不足会保留成果并暂停，可在运行卡片中提高总预算后继续。"><div className="pref-form-grid">{number('agent.max_steps', '单任务初始步数（0 按质量档位）', 0, 100)}{number('agent.max_continuations', '有进展时自动续跑次数', 0, 3)}{number('agent.max_task_output_tokens', '单任务累计输出 Token 预算', 1024, 2000000, 1024)}{number('agent.max_task_seconds', '单任务运行时长预算（秒）', 60, 86400, 60)}{number('agent.max_fix_rounds', 'QA 最大修复轮数', 0, 5)}{number('agent.max_replans', '失败后重新规划轮数', 0, 3)}{number('agent.max_run_tokens', '整次运行 Token 总预算（0 关闭）', 0, 100000000, 100000)}</div></Group><details className="settings-advanced"><summary>高级设置 · 对照实验</summary><Group title="对照实验开关" description="默认关闭，保持原有流程。建议先设好整次运行 Token 总预算，再用固定需求对比开启前后的完成率、未缓存输入与试玩验收结果。"><Toggle label="单智能体自主规划" hint="若境原生单智能体可以为跨模块需求维护执行计划，在任务卡查看步骤、变更和验证结果。" checked={form.agent.execution_plan} onChange={v => set('agent.execution_plan', v)}/><Toggle label="单智能体独立目标验收" hint="仅用于原生单智能体制作完整 Web 游戏。工程检查和双端试玩通过后，由 QA 模型独立核对玩法目标，最多反馈两轮修复。额外请求计入运行预算。" checked={form.agent.agent_goal_loop} onChange={v => set('agent.agent_goal_loop', v)}/><Toggle label="制作人交接复核" hint="当制作任务直接接手两个或更多岗位的文本产物时，制作人核对原文并在运行卡中提出建议。每次运行最多检查三次，用量计入本轮预算。" checked={form.agent.producer_handoff_review} onChange={v => set('agent.producer_handoff_review', v)}/><Toggle label="Auto 风险分类器" hint="默认关闭。自动权限模式复核工程文件删除，完全访问模式复核本机命令、主机写入和工程文件删除。Hard-wait 风险直接拒绝，提示和历史批准均不能豁免。Clearable 仅在 Harness 的近期真实用户指令明确要求时才可放行，并继续服从权限门禁。启用后会增加模型调用，复核失败时要求确认。" checked={form.agent.auto_permission_reviewer} onChange={v => set('agent.auto_permission_reviewer', v)}/><Toggle label="定向团队笔记投递" hint="专家调用 post_note 时可填写 mention_task_ids 或 mention_roles，系统在目标同伴下一步边界自动投递约定并唤醒等待中的任务。" checked={form.agent.directed_team_notes} onChange={v => set('agent.directed_team_notes', v)}/><Toggle label="整次运行暂存副本原子发布" hint="非 Godot 工程在私有暂存副本中制作与试玩，全部验收通过后再原子同步到正式工程目录；失败、中断或外部改写冲突时保留现存版本与暂存副本。" checked={form.agent.staged_run_workspace} onChange={v => set('agent.staged_run_workspace', v)}/><Toggle label="压缩时保留成品检查问题" hint="较长的成品检查回执优先显示工程版本、失败项和未验证项，可按引用查看完整报告。" checked={form.agent.quality_report_preview} onChange={v => set('agent.quality_report_preview', v)}/><Toggle label="任务历史检索与工作便签" hint="原生智能体可按关键词找回当前会话压缩前的记录，并保留最多 8 条短便签。不共享给其他专家，也不写入项目记忆。" checked={form.agent.task_continuity} onChange={enabled => set('agent.task_continuity', enabled)}/><Toggle label="长工具输出结构摘要" hint="归档时用本地规则标出报错位置、失败的试玩断言和文件结构，保留首尾与全文回读入口。" checked={form.agent.tool_output_synopsis} onChange={enabled => set('agent.tool_output_synopsis', enabled)}/><Toggle label="按需加载低频工具" hint="先显示常用工具和验收工具。需要导出、打包或生成素材等能力时，专家可先查询目录，再加载完整参数。" checked={form.agent.on_demand_tools} onChange={v => set('agent.on_demand_tools', v)}/><Toggle label="按需加载 MCP 工具参数" hint="先看扩展服务的工具目录，按名称或用途加载参数，下一轮再调用。调用前会重新核对远端目录，可能增加等待时间，原有审批不变。" checked={form.agent.deferred_mcp_tools} onChange={enabled => set('agent.deferred_mcp_tools', enabled)}/><Toggle label="按需查询运行状态" hint="允许原生智能体主动查看当前会话的步数、上下文占用、预算和未完成计划项数量。不传递计划正文，不开放给子代理。" checked={form.agent.inspect_run_status} onChange={enabled => set('agent.inspect_run_status', enabled)}/><Toggle label="项目记忆混合排序" hint="结合来源、最近明确确认和近期引用次数排列相关记忆。只影响新任务，不删除记忆。" checked={form.agent.memory_hybrid} onChange={enabled => set('agent.memory_hybrid', enabled)}/><Toggle label="项目记忆影子评测" hint="对照原有排序与混合排序，记录入选差异。单独开启时仍使用原排序，不增加模型调用。" checked={form.agent.memory_shadow} onChange={enabled => set('agent.memory_shadow', enabled)}/><Toggle label="每步附带运行状态行" hint="在每步最后一条工具结果末尾附一行当前步数、上下文占用、本任务用量、整次运行预算与已用时长，只陈述事实，不改写此前的历史。" checked={form.agent.status_line} onChange={v => set('agent.status_line', v)}/><Toggle label="按模型窗口放宽工具结果与备用字符预算" hint="窗口达到 20 万或 100 万 Token 时，单条工具结果上限分别放宽到 24000 或 36000 字符。使用字符预算的模型还会放宽到约半个窗口，最多 60 万字符。模型能力表中的工具结果限制仍生效。" checked={form.agent.window_scaled_limits} onChange={v => set('agent.window_scaled_limits', v)}/><Toggle label="自动安排的 Web 需求直接制作" hint="仅影响制作方式为「自动选择技术」的 Web 运行：跳过制作人规划，由网页工程师直接制作，试玩与 QA 照常执行。HTML 程序化路线原本就直接制作。" checked={form.agent.auto_direct_web} onChange={v => set('agent.auto_direct_web', v)}/><Toggle label="原会话原地切换更强模型" hint="制作任务因步数、截断、上下文或缺少产出未完成时，若已配置混合模式领导模型或复杂制作模型，则保留原会话上下文原地切模型继续，替代重规划后从头读工程。" checked={form.agent.session_resume_escalate_model} onChange={v => set('agent.session_resume_escalate_model', v)}/><div className="pref-form-grid">{number('agent.max_session_resumes', '步数用完后原会话续跑次数（0 改为重新规划）', 0, 3)}</div><p className="pref-hint">步数用完且上一段有新的写入或成功校验时，在原会话追加一轮初始步数，不另开会话从头读取工程；没有新进展、用完次数或仍未完成时，按原规则重新规划。用量、时长预算跨续跑累计。</p></Group></details><Group title="长任务与恢复" description="模型窗口达到 20 万 Token 时，原生智能体按输入量整理历史，默认阈值为 32 万 Token。预留输出和安全余量后，若可用输入低于阈值，则按可用量执行。请求另有 200 万字符上限。阈值为 0、窗口较小或未知时使用备用字符预算。修改对新任务生效。"><div className="pref-form-grid">{number('agent.auto_compact_token_limit', '大窗口自动压缩阈值（Token）', 0, 2000000, 1000)}{number('agent.context_budget', '备用上下文字符预算', 16000, 2000000, 1000)}{number('agent.max_parallel_tools', '每任务并行读取上限', 1, 16)}{number('llm.max_retries', '模型暂时失败重试次数', 0, 8)}{number('llm.max_stream_retries', '输出中断重新生成次数', 0, 5)}{number('llm.max_rate_limit_retries', '限流与过载等待重试次数', 0, 12)}{number('llm.post_tool_first_event_timeout', '工具后首个模型事件等待（秒，0 自动）', 0, 900)}</div><p className="pref-hint">网络故障、输出中断和限流分别计数。限流或过载等待用尽后保留检查点并暂停，可稍后继续；输出中途断开时丢弃不完整内容并整段重新生成（工具只在完整回复后执行）。余额或额度耗尽不重试。工具执行后若模型只发心跳、迟迟没有思考、正文或工具调用，超过等待秒数即整段重发（计入输出中断次数），每次重发等待翻倍；设为 0 时按本机近期观测到的首事件延迟自动标定，样本不足时沿用整体超时。重试可能增加模型用量。相同工具错误重复出现时，专家会收到纠错提示。</p></Group><Group title="并发控制" description="配置同一时间执行的任务、模型调用和本机进程上限。"><div className="pref-form-grid">{[['tasks', '专家任务'], ['llm', 'LLM 请求'], ['image', '图片生成'], ['tts', '语音生成'], ['model3d', '3D 生成'], ['blender', 'Blender 进程'], ['engine', '引擎进程']].map(([key, name]) => <div key={key}>{number(`concurrency.${key}`, name, 1, 16)}</div>)}</div></Group></>
    if (tab === 'agent') content = <><Group title="Web 游戏试玩与打磨" description="适用于内置单 Agent 制作完整 Web 游戏。试玩建议不计入正式验收。">
      <Toggle label="主专家直接看图" hint="默认自动识别当前模型，模型能力表优先。支持时直接接收试玩截图、查看的图片和 Blender 视口，每次最多 4 张。自由创作时若无法直传，首次有效操作后可由视觉模型代看。关闭后仅在交稿或调用评审工具时复核。看图可能增加模型用量。"
        checked={form.agent.native_image_input} onChange={value => set('agent.native_image_input', value)}/>
      <Toggle label="自由创作" hint={form.agent.web_game_mind ? '本轮优先使用 GameMind，关闭后恢复自由创作设置。' : '内置单 Agent 新建高质量原创 2D Web 游戏时，自主设计、试玩和修改。后台检查实际运行、桌面与手机操作和截图。关闭后恢复完整成品检查。'}
        disabled={form.agent.web_game_mind} checked={form.agent.web_free_creation} onChange={value => set('agent.web_free_creation', value)}/>
      <Toggle label="开工前美术导演" hint="采用完整成品检查时，开工前对照《潮痕防线》和《灯港》选出局内构图。预算允许时最多增加两次模型请求。自由创作和 GameMind 沿用各自的开工流程。"
        checked={form.agent.web_art_direction} disabled={form.agent.web_free_creation || form.agent.web_game_mind} onChange={value => set('agent.web_art_direction', value)}/>
      <Toggle label="GameMind 快速制作（实验）" hint="新建高质量原创 2D Web 游戏时，预读成功后先做游戏，自动试一次手机操作。可用一份玩法路线生成交付材料、双端试玩和送审。探索计入试玩额度，保留全部成品检查。开启项目共享记忆后可参考已共享且有依据的设计经验。"
        checked={form.agent.web_game_mind} onChange={value => set('agent.web_game_mind', value)}/>
      <Toggle label="GameMind 自主起稿（实验）" hint="仅限高质量原生原创 2D Web，关闭图片和 3D 生成后生效。起稿时模型自行安排读写、编辑和试玩，最多用 4 页。暂不应用下方两项建议。提交初稿后再接入工程要求和双端验收，可能增加用量。"
        disabled={!form.agent.web_game_mind} checked={form.agent.web_game_mind_draft} onChange={value => set('agent.web_game_mind_draft', value)}/>
      <Toggle label="交稿文件索引" hint="自主起稿交稿时标出正文可见且仍与工程一致的文件，方便直接编辑。文件变化或上下文不完整时仍需重新核对。"
        disabled={!form.agent.web_game_mind || !form.agent.web_game_mind_draft} checked={form.agent.web_game_mind_handoff} onChange={value => set('agent.web_game_mind_handoff', value)}/>
      <Toggle label="动作分段连拍" hint="GameMind 非定时操作优先拍到转场后段与恢复操作的时刻。仍用四帧，不增加试玩页面。"
        disabled={!form.agent.web_game_mind} checked={form.agent.web_game_mind_motion} onChange={value => set('agent.web_game_mind_motion', value)}/>
      <Toggle label="GameMind 开工美术建议" hint="默认由模型决定画风、构图、界面和画法。开启后会在制作前提供美术建议。两种模式都保留实机试玩和验收。"
        disabled={!form.agent.web_game_mind || form.agent.web_game_mind_draft} checked={form.agent.web_game_mind_art_guidance} onChange={value => set('agent.web_game_mind_art_guidance', value)}/>
      <Toggle label="GameMind 首玩后美术建议" hint="首次试玩后，提示模型检查构图、光影和界面。关闭后由模型自行判断画面是否需要修改。两种设置都保留截图、操作反馈与双端验收。"
        disabled={!form.agent.web_game_mind || form.agent.web_game_mind_draft} checked={form.agent.web_game_mind_preview_guidance} onChange={value => set('agent.web_game_mind_preview_guidance', value)}/>
      <Toggle label="玩法探查" hint="用隔离副本对照不同操作，至少保留一半试玩额度给正式验收。"
        checked={form.agent.web_decision_probe} onChange={value => set('agent.web_decision_probe', value)}/>
      <Toggle label="跨关卡策略验证" hint={form.agent.web_decision_probe ? '从第一关连续复用同一套操作，记录在哪一关停下。' : '需先开启玩法探查。'}
        checked={form.agent.web_level_transfer} disabled={!form.agent.web_decision_probe} onChange={value => set('agent.web_level_transfer', value)}/>
      <Toggle label="改动后复验" hint="对照玩法修改前后的结果。跨关复验需先用新解通关。"
        checked={form.agent.web_decision_recheck} onChange={value => set('agent.web_decision_recheck', value)}/>
      <Toggle label="操作节奏、手感与美术一致性" hint="核对试玩反馈。局内截图另评构图、材质、光影、空间层次和完成度。二维作品可对照《潮痕防线》和《灯港》。"
        checked={form.agent.web_playtest_polish} onChange={value => set('agent.web_playtest_polish', value)}/>
      <Toggle label="验收后视觉精修" hint={form.agent.web_playtest_polish ? '预算充足时在副本中精修 CSS、SVG 或 Canvas 场景绘制。最多增加一次制作和两次评审请求。双端复验有改善且无退化才采用。' + (form.agent.web_game_mind ? 'GameMind 还会用视觉模型交换顺序匿名比较，最多再请求两次。结果不一致时保留原版。' : '') : '需先开启操作节奏、手感与美术一致性。'}
        checked={form.agent.web_delivery_polish} disabled={!form.agent.web_playtest_polish} onChange={value => set('agent.web_delivery_polish', value)}/>
      <Toggle label="玩家视角预测（实验）" hint="内置单 Agent 制作的 Web 游戏通过验收后，最多额外请求一次视觉模型，可能产生费用。仅发送操作前的一张截图和固定问题，在运行记录中对照预测与实测，不改游戏或验收结果。"
        checked={form.agent.web_player_observer} onChange={value => set('agent.web_player_observer', value)}/>
    </Group>{content}<Group title="生成服务商并发" description="图片和 3D 可按服务商设置上限，0 表示沿用该类生成的总上限。">
      <div className="pref-form-grid">
        {number('concurrency.image_dashscope', '通义万相', 0, 16)}
        {number('concurrency.image_openai', 'OpenAI 兼容图片', 0, 16)}
        {number('concurrency.image_comfyui', 'ComfyUI', 0, 16)}
        {number('concurrency.image_kling', '可灵 AI 图片', 0, 16)}
        {number('concurrency.model3d_tripo', 'Tripo', 0, 16)}
        {number('concurrency.model3d_meshy', 'Meshy', 0, 16)}
        {number('concurrency.model3d_hunyuan3d_local', '混元 3D 本地', 0, 16)}
        {number('concurrency.video', '视频生成总上限', 1, 16)}
      </div>
    </Group><Group title="Claude Code CLI" description="使用本机 Claude Code CLI 及其登录账户，不需要在若境中保存 Claude API Key。CLI 负责模型选择与登录，若境负责工具权限和项目工具。">
      <div className="pref-form-grid">
        {input('agent.claude_code_command', 'CLI 可执行文件', '留空自动搜索 claude。若应用未找到命令，可填写 claude.exe 的完整路径。')}
      </div>
      <p className="pref-hint">先在命令行运行 claude auth login 完成登录。Claude Code 运行时只提供若境工具，不会直接开放文件或命令行工具；使用前须将整次运行 Token 总预算设为 0。</p>
    </Group><Group title="DeepSeek Harness" description="安装 ruojing-core[dsh] 后，可在单智能体模式使用 DeepSeek Harness Python SDK。模型访问采用此处独立配置的 Provider 与 Model；默认 DSH_HOME 按项目隔离，可指定已有 Harness 主目录以复用自定义 profile 和插件。">
      <div className="pref-form-grid">
        {input('agent.deepseek_harness_provider', 'Provider', '默认 deepseek-official。自定义 Provider 需在指定 DSH_HOME 的 SDK profile 中配置。')}
        {input('agent.deepseek_harness_model', 'Model', '默认 deepseek-v4-flash。')}
        {input('agent.deepseek_harness_profile', 'Profile', '默认 sdk。需在 DSH_HOME 中预先配置该 profile。')}
        {input('agent.deepseek_harness_reasoning_effort', '推理强度', '留空沿用模型默认。deepseek-official 支持 off、low、high、max；不支持的取值会在开始前报错。')}
        {input('agent.deepseek_harness_base_url', 'Base URL', '可留空沿用 DeepSeek Harness 环境或 profile 配置。')}
        {secret('agent.deepseek_harness_api_key')}
        {input('agent.deepseek_harness_dsh_home', 'DSH_HOME', '留空时每个项目单独保存 Harness 会话与设置。')}
      </div>
    </Group><Group title="JiuwenSwarm ACP" description="单智能体运行可通过 ACP 连接已启动的 JiuwenSwarm Gateway；模型、登录和工具权限沿用 Gateway 配置。ACP 授权请求需在 Gateway 侧预先配置。命令留空时自动搜索 ACP 可执行文件。">
      <div className="pref-form-grid">
        {input('agent.jiuwenswarm_acp_command', 'ACP 可执行文件', '留空自动搜索 agent-gateway-acp 或 jiuwenswarm-acp。需要时填写该可执行文件的完整路径。')}
        {input('agent.jiuwenswarm_gateway_url', 'Gateway ACP 地址', '默认 ws://127.0.0.1:19001/acp。需先启动 JiuwenSwarm Gateway。')}
      </div>
      <p className="pref-hint">JiuwenSwarm ACP 未提供可核算的 Token 用量；使用该运行时前须将整次运行 Token 总预算设为 0。</p>
    </Group><Group title="动态子代理" description="专家可以委派一层只读调查，结果自动返回父任务。子代理共享整轮和父阶段的 Token 预算；本节限制每个子代理的执行规模。设数量为 0 可关闭，保存后用于新运行。">
      <div className="pref-form-grid">
        {number('agent.max_subagents', '每个专家任务最多委派数量（0 关闭）', 0, 8)}
        {number('concurrency.subagents', '子代理全局并发上限', 1, 16)}
        {number('agent.max_subagent_steps', '每个子代理最多步数', 1, 24)}
        {number('agent.max_subagent_output_tokens', '每个子代理输出 Token 预算', 1024, 65536, 1024)}
        {number('agent.max_subagent_seconds', '每个子代理运行时长（秒）', 30, 600, 30)}
      </div>
    </Group></>
    if (tab === 'memory') content = <MemorySettings key={memoryEditorKey} value={form.memory} onChange={v => set('memory', v)} onDraftChange={setMemoryDraft}/>
    if (tab === 'knowledge') content = <KnowledgeSettings/>
  }
  return <div ref={page} className="preferences-page settings-center">
    <StudioPageHeading icon={Settings2} title="设置" description="管理创作偏好、模型和本机数据。">
      <button className="secondary" onClick={onUpdates} aria-label="应用更新" title="应用更新">
        <ArrowDownToLine size={15} /><span>应用更新</span>
      </button>
    </StudioPageHeading>
    <div className="preferences-layout">
      <nav className="preferences-nav" aria-label="设置分类">
        <div className="settings-nav-controls">
          <StudioSearch label="搜索设置" placeholder="搜索设置" value={search} onChange={setSearch}
            clearLabel="清除设置搜索" onSubmit={() => { if (matches.length) selectTab(matches[0].id) }} />
          <button className="secondary settings-nav-toggle" aria-controls="settings-categories" aria-expanded={expanded}
            onClick={() => { setSearch(''); setNavOpen(!expanded) }}>分类 <ChevronDown size={15} /></button>
        </div>
        <div id="settings-categories" className="settings-nav-sections" data-open={expanded}>
          {['工作空间', '模型与运行', '能力与知识', '数据管理'].map(group => {
            const items = matches.filter(item => item.group === group)
            return items.length > 0 && <div className="settings-nav-group" key={group}>
              <span>{group}</span>
              {items.map(({ id, name, icon: Icon }) => (
                <button key={id} data-settings-tab aria-current={tab === id ? 'page' : undefined} onClick={() => selectTab(id)}>
                  <Icon size={16} aria-hidden="true" />{name}
                </button>
              ))}
            </div>
          })}
          {!matches.length && <p className="settings-no-results" role="status">没有匹配的设置，试试「模型」「记忆」或「备份」。</p>}
        </div>
      </nav>
      <div className="preferences-content">
        <div className="preferences-title">
          <div><h2>{section.name}</h2>{tab !== 'overview' && <p>{section.desc}</p>}</div>
          {tab === 'overview' && <span className="settings-local-badge"><HardDrive size={14} />配置与知识保存在本机</span>}
          {canReset && form && <button className="settings-reset" disabled={saving || restoring || testing} onClick={() => void resetSection()}>
            {restoring ? <LoaderCircle size={14} className="spin" /> : <RotateCcw size={14} />}恢复本页默认值
          </button>}
        </div>
        {error && <Failure error={error} retry={!form ? load : undefined}/>}
        <fieldset className="pref-fieldset" disabled={saving || restoring}>{form ? content : !error && <Loading/>}</fieldset>
        {form && (!['overview', 'knowledge', 'storage'].includes(tab) || dirty || memoryDraft) && (
          <div className="preferences-save" data-dirty={dirty || memoryDraft}>
            <span role="status">{memoryDraft ? '请先添加或完成正在编辑的记忆' : dirty ? <><i className="settings-dirty-dot" />有未保存的修改</> : saved ? <><Check size={15} />设置已保存并生效</> : '修改会在保存后生效'}</span>
            <button className="btn" disabled={(!dirty && !memoryDraft) || saving || restoring} onClick={() => {
              setForm(structuredClone(original)); setMemoryEditorKey(value => value + 1); setMemoryDraft(false)
              setError(''); setSaved(false); setTestResult(''); testGeneration.current++
            }}><RotateCcw size={14} />还原修改</button>
            <button className="btn primary" disabled={!dirty || memoryDraft || saving || restoring || testing} onClick={() => void save()}>
              {saving ? <LoaderCircle className="spin" size={15} /> : <Save size={15} />}保存设置
            </button>
          </div>
        )}
      </div>
    </div>
  </div>
}
