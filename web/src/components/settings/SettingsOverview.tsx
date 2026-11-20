import { useEffect, useState } from 'react'
import { ArrowRight, Blocks, BookOpen, Brain, Check, Circle, Cpu, Sparkles } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { Settings, Skill, Knowledge } from '../../types'
import type { SettingsTab } from '../SettingsPage'
import { Failure, Group, Loading } from './controls'
import CapabilityStatusPanel from './CapabilityStatusPanel'

export default function SettingsOverview({ settings, onNavigate }: { settings: Settings; onNavigate: (tab: SettingsTab) => void }) {
  const [data, setData] = useState<{ skills: Skill[]; knowledge: Knowledge[] } | null>(null)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let active = true
    setError('')
    Promise.all([api.skills(), api.knowledge()]).then(([skills, knowledge]) => {
      if (active) setData({ skills, knowledge })
    }).catch(e => { if (active) setError(errMsg(e)) })
    return () => { active = false }
  }, [version])
  let localModel = false
  try { localModel = ['127.0.0.1', 'localhost', '[::1]'].includes(new URL(settings.llm.base_url).hostname) } catch { /* shown as unconfigured */ }
  const modelReady = Boolean(settings.llm.model && settings.llm.base_url && (settings.llm.api_key || localModel))
  const memories = settings.memory.enabled ? settings.memory.items.filter(item => item.enabled).length : 0
  const cards = [
    { tab: 'skills' as const, icon: Blocks, title: 'Skill 技能', count: data?.skills.filter(item => item.enabled).length, unit: '个已启用', description: '把制作方法，变成可复用的能力', action: '管理技能' },
    { tab: 'memory' as const, icon: Brain, title: '长期记忆', count: memories, unit: '条生效中', description: '记下习惯，让每次协作更有默契', action: '整理记忆' },
    { tab: 'knowledge' as const, icon: BookOpen, title: '知识库', count: data?.knowledge.filter(item => item.status === 'published').length, unit: '份已发布', description: '沉淀规范，为新任务提供参考', action: '打开知识库' },
  ]
  return <>
    <div className="settings-welcome"><span className="settings-welcome-icon"><Sparkles size={26}/></span><div><span className="settings-kicker">YOUR CREATIVE COMPANION</span><h3>好的创作，从合拍的工作空间开始</h3><p>连接模型，积累方法，让若境逐渐熟悉你的创作方式。</p></div></div>
    {error && <Failure error={error} retry={() => setVersion(v => v + 1)}/>}
    <div className="settings-capabilities">{cards.map(({ tab, icon: Icon, title, count, unit, description, action }) => <button key={tab} data-settings-tab onClick={() => onNavigate(tab)}><span className="settings-capability-top"><Icon size={20}/><strong>{title}</strong><ArrowRight size={15}/></span><span className="settings-capability-count">{count ?? '—'}<small>{unit}</small></span><span className="settings-capability-desc">{description}</span><span className="settings-capability-link">{action}<ArrowRight size={13}/></span></button>)}</div>
    <Group title="开始前，准备好这些" description="从模型连接到创作规范，按自己的节奏完善即可。">
      {[
        { tab: 'llm' as const, done: modelReady, title: '连接大语言模型', detail: modelReady ? `当前模型 ${settings.llm.model} · 可在模型设置中测试连接` : '选择服务商，填写模型与 API Key，启动你的专家团' },
        { tab: 'memory' as const, done: memories > 0, title: '记录第一条创作偏好', detail: memories ? `${memories} 条长期记忆会随新任务交给专家参考` : '例如：优先使用像素风，交付时附上中文操作说明' },
        { tab: 'knowledge' as const, done: Boolean(data?.knowledge.some(item => item.status === 'published')), title: '沉淀一份制作规范', detail: '发布规范与经验，并用检索预览查看任务会引用什么' },
      ].map(item => <button className="settings-checklist-row" data-settings-tab key={item.tab} onClick={() => onNavigate(item.tab)}><span className={item.done ? 'is-done' : ''}>{item.done ? <Check size={16}/> : <Circle size={16}/>}</span><span><strong>{item.title}</strong><small>{item.detail}</small></span><ArrowRight size={15}/></button>)}
    </Group>
    <Group title="当前工作空间" aside={<Cpu size={17}/>}>
      <div className="settings-summary"><div><span>默认引擎</span><strong>{({ web: 'HTML5', dsl: '若境 DSL', aot: 'AOT 跨平台', wechat: '微信小程序', android: 'Android', godot: 'Godot', cocos: 'Cocos Creator', unity: 'Unity', unreal: 'Unreal Engine' })[settings.creation.engine]}</strong></div><div><span>协作方式</span><strong>{settings.creation.mode === 'agent' ? '单智能体' : settings.creation.mode === 'auto' ? '自动安排' : settings.creation.mode === 'team' ? '专家团队' : '单个专家'} · {settings.creation.dimension.toUpperCase()}</strong></div><div><span>外观主题</span><strong>{{ light: '浅色', dark: '深色', system: '跟随系统' }[settings.appearance.theme]}</strong></div></div>
      <p className="pref-hint">Skill 提供方法，记忆记录偏好，知识库补充资料。新任务保存当时的引用版本，你可以在任务详情的「本次参考」中查看。</p>
    </Group>
    <CapabilityStatusPanel refreshKey={JSON.stringify(settings)}/>
    {!data && !error && <Loading/>}
  </>
}
