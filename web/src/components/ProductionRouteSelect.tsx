import { Box, Code2, Sparkles } from 'lucide-react'
import type { ProductionRoute } from '../types'
import { PRODUCTION_ROUTE_LABELS } from '../production-route'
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
      : value === 'blender' ? '必经 Blender 建模专家再接入网页；未配置时明确提示，不能跳过建模或自行换路线。'
      : '允许按需求与已配置能力选择建模方式。')}
    options={[
      { value: 'html', label: PRODUCTION_ROUTE_LABELS.html, description: '代码建模并直接在网页显示，无需外部建模服务', icon: Code2,
        disabled: engine !== 'web', badge: engine !== 'web' ? '仅 Web' : undefined },
      { value: 'blender', label: PRODUCTION_ROUTE_LABELS.blender, description: '建模专家使用 Blender，导出模型后接入项目', icon: Box,
        badge: blender ? '已配置' : '需配置 Blender', tone: blender ? 'ready' : 'warning' },
      { value: 'auto', label: PRODUCTION_ROUTE_LABELS.auto, description: '按需求与可用能力自动决定技术方式', icon: Sparkles },
    ]}/>
}
