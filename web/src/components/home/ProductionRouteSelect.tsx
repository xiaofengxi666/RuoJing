import { Box, Code2, Sparkles } from 'lucide-react'
import type { ProductionRoute } from '../../types'
import { PRODUCTION_ROUTE_LABELS } from '../../production-route'
import CreationSelect from './CreationSelect'

type Props = {
  engine: string
  value: ProductionRoute
  onChange: (value: ProductionRoute) => void
  disabled?: boolean
  blender: boolean
  issue?: string
}

export default function ProductionRouteSelect({ engine, value, onChange, disabled, blender, issue }: Props) {
  return <CreationSelect<ProductionRoute> label="制作方式" hint="技术方式独立于制作步骤，后续修复沿用选择"
    icon={value === 'blender' ? Box : Code2} value={value} onChange={onChange} disabled={disabled}
    warning={!!issue || (value === 'blender' && !blender)}
    note={issue || (value === 'html' ? '全程 HTML/CSS/JS，3D 由程序化几何与材质构建，不调用 Blender 或生成服务。'
      : value === 'blender' ? '使用 Blender 建模，导出后接入当前项目；单智能体可自行完成。'
      : value === 'engine' ? '场景、建模和代码都使用当前项目引擎；AI 图片与 AI 3D 可分别开启，不依赖 Blender。'
      : '允许按需求与已配置能力选择建模方式。')}
    options={[
      { value: 'engine', label: PRODUCTION_ROUTE_LABELS.engine, description: '直接使用当前引擎的场景、几何与材质制作，生成能力独立选择', icon: Code2 },
      { value: 'html', label: PRODUCTION_ROUTE_LABELS.html, description: '代码建模并直接在网页显示，无需外部建模服务', icon: Code2,
        disabled: engine !== 'web', badge: engine !== 'web' ? '仅 Web' : undefined },
      { value: 'blender', label: PRODUCTION_ROUTE_LABELS.blender, description: '建模专家使用 Blender，导出模型后接入项目', icon: Box,
        badge: blender ? '已配置' : '需配置 Blender', tone: blender ? 'ready' : 'warning' },
      { value: 'auto', label: PRODUCTION_ROUTE_LABELS.auto, description: '按需求与可用能力自动决定技术方式', icon: Sparkles },
    ]}/>
}
