import { useEffect, useState } from 'react'
import { ArrowUpRight, BookOpen, Brain, ChevronRight, Cpu, FolderOpen, Gamepad2, Palette, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import { modelConnectionReady, useMeta } from '../../meta'
import { engineName } from '../../ui'
import type { Settings, Knowledge } from '../../types'
import type { SettingsTab } from './SettingsPage'
import { Failure, Group } from './controls'
import CapabilityStatusPanel from './CapabilityStatusPanel'

export default function SettingsOverview({ settings, onNavigate }: { settings: Settings; onNavigate: (tab: SettingsTab) => void }) {
  const { cloudModel, engines } = useMeta()
  const [data, setData] = useState<Knowledge[] | null>(null)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let active = true
    setError('')
    api.knowledge().then(knowledge => {
      if (active) setData(knowledge)
    }).catch(e => { if (active) setError(errMsg(e)) })
    return () => { active = false }
  }, [version])
  const modelReady = cloudModel?.active ? !!cloudModel.signed_in : modelConnectionReady(settings.llm)
  const currentModel = cloudModel?.active ? cloudModel.model : settings.llm.model
  const memories = settings.memory.enabled ? settings.memory.items.filter(item => item.enabled).length : 0
  const published = data?.filter(item => item.status === 'published').length
  const cards = [
    {
      tab: 'llm', icon: Cpu, title: '大语言模型', value: modelReady ? currentModel : '待配置',
      detail: modelReady ? (cloudModel?.active ? '使用若境云模型' : '已填写连接配置') : cloudModel?.enabled ? '登录云模型或配置自带模型' : '选择服务商并配置模型',
    },
    {
      tab: 'memory', icon: Brain, title: '长期记忆', value: settings.memory.enabled ? `${memories} 条` : '已关闭',
      detail: memories ? '新任务会参考这些偏好' : '记录常用的创作偏好',
    },
    {
      tab: 'knowledge', icon: BookOpen, title: '知识库', value: published == null ? '—' : `${published} 份`,
      detail: published ? '已发布，可供任务检索' : '发布制作规范和参考资料',
    },
  ] as const
  const { creation, appearance } = settings
  const rows = [
    { tab: 'general', icon: Gamepad2, title: '默认引擎', value: `${engineName(engines, creation.engine)} · ${creation.dimension.toUpperCase()}` },
    { tab: 'general', icon: Users, title: '协作方式', value: { agent: '单智能体', auto: '自动安排', team: '专家团队', expert: '单个专家' }[creation.mode] },
    { tab: 'general', icon: FolderOpen, title: '项目保存位置', value: creation.project_directory || '由应用管理' },
    { tab: 'appearance', icon: Palette, title: '外观主题', value: { light: '浅色', dark: '深色', system: '跟随系统' }[appearance.theme] },
  ] as const
  return <>
    {error && <Failure error={error} retry={() => setVersion(value => value + 1)} />}
    <div className="settings-capabilities">
      {cards.map(({ tab, icon: Icon, title, value, detail }) => (
        <button key={tab} data-settings-tab onClick={() => onNavigate(tab)}>
          <span className="settings-capability-top"><Icon size={17} />{title}</span>
          <ArrowUpRight size={16} aria-hidden="true" />
          <strong title={value}>{value}</strong>
          <small>{detail}</small>
        </button>
      ))}
    </div>
    <Group title="当前工作空间">
      <div className="settings-summary">
        {rows.map(({ tab, icon: Icon, title, value }) => (
          <button key={title} data-settings-tab onClick={() => onNavigate(tab)}>
            <Icon size={16} /><span>{title}</span><strong title={value}>{value}</strong><ChevronRight size={15} />
          </button>
        ))}
      </div>
    </Group>
    <CapabilityStatusPanel refreshKey={JSON.stringify(settings)} />
  </>
}
