import type { ProductionRoute, WorkflowStep } from '../../types'

type Props = {
  value: WorkflowStep[]
  onChange: (value: WorkflowStep[]) => void
  productionRoute: ProductionRoute
  disabled?: boolean
}

export default function WorkflowSteps({ value, onChange, productionRoute, disabled }: Props) {
  const needsBlender = productionRoute === 'blender' && value.includes('viewer')
  const labels = [['design', '设计规格'], ['model', productionRoute === 'html' ? '程序化 3D 模型' : '3D 模型'],
    ['viewer', 'HTML 展示'], ['audio', '音频模块']] as const
  return <div className="workflow-checks" role="group" aria-label="自定义制作步骤">
    {labels.map(([id, label]) => {
      const required = needsBlender && id === 'model'
      return <label key={id} className="workflow-check" title={required ? 'Blender 展示必须先完成建模，已自动加入' : undefined}>
        <input type="checkbox" checked={required || value.includes(id)} disabled={disabled || required}
          onChange={event => onChange(event.target.checked ? [...value, id] : value.filter(item => item !== id))}/>
        <span>{label}{required ? '（Blender 必需）' : ''}</span>
      </label>
    })}
  </div>
}
