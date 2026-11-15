import { useId } from 'react'
import type { Settings, TeamFusionSettings as Fusion } from '../../types'
import { Field, Group, Toggle } from './controls'

export default function TeamFusionSettings({ llm, onChange }: { llm: Settings['llm']; onChange: (value: Fusion) => void }) {
  const id = useId()
  const value = llm.team_fusion ?? { enabled: false, lead_model: '', executor_model: '' }
  const models = [...new Set([llm.model, ...Object.values(llm.role_models), ...Object.values(llm.task_models),
    value.lead_model, value.executor_model].filter(Boolean))]
  return <Group title="专家团混合模型" description="领导模型负责规划和最终 QA，经济模型负责制作、试玩与摘要。适用于专家团和自动安排。">
    <Toggle label="启用专家团混合模式" checked={value.enabled} onChange={enabled => onChange({ ...value, enabled })}
      hint="用于后续新运行。领导模型也会检查固定制作流程；每轮运行最多将一项能力不足或严重返修任务升级给领导模型。"/>
    <div className="pref-form-grid">
      <Field label="领导模型" hint="选择擅长规划、推理和代码审查的模型，需支持工具调用。">
        <input aria-label="领导模型" list={id} maxLength={200} value={value.lead_model} onChange={event => onChange({ ...value, lead_model: event.target.value })}/>
      </Field>
      <Field label="执行模型" hint="选择能可靠使用工具和编写代码的经济模型。">
        <input aria-label="执行模型" list={id} maxLength={200} value={value.executor_model} onChange={event => onChange({ ...value, executor_model: event.target.value })}/>
      </Field>
    </div>
    <datalist id={id}>{models.map(model => <option key={model} value={model}/>)}</datalist>
    <p className="pref-hint">两种模型共用上方服务地址、API Key 和生成参数，请确认当前服务均可调用。混合模式需要选择 QA；领导与执行分工优先于角色和自动安排模型，制作任务显式指定的模型仍生效。图片检查沿用视觉模型。费用按实际模型请求和已配置单价估算。</p>
  </Group>
}
