import { Sparkles } from 'lucide-react'
import type { GameQuality } from '../types'
import CreationSelect from './CreationSelect'

export const QUALITY_OPTIONS: { id: GameQuality; label: string; title: string; detail: string }[] = [
  { id: 'high', label: '高', title: '精致成品', detail: '完善玩法与视觉，增加独立体验打磨；制作时间与模型用量较多。' },
  { id: 'medium', label: '中', title: '完整体验', detail: '完整玩法、统一画面与基础反馈，兼顾完成度和制作速度。' },
  { id: 'low', label: '低', title: '快速原型', detail: '精简内容与特效，快速验证核心玩法，保留完整游玩与重开流程。' },
]

export const qualityLabel = (quality?: GameQuality) => QUALITY_OPTIONS.find(option => option.id === quality)?.label ?? '高'

export default function QualitySelector({ value, onChange, disabled = false }: {
  value: GameQuality; onChange: (value: GameQuality) => void; disabled?: boolean
}) {
  return <CreationSelect<GameQuality> label="制作质量" hint="按创作阶段选择完成度与制作投入" icon={Sparkles} value={value} onChange={onChange} disabled={disabled}
    options={QUALITY_OPTIONS.map(option => ({ value: option.id, label: `${option.label}质量`, description: `${option.title} · ${option.detail}`, badge: option.id === 'high' ? '推荐' : undefined }))}/>
}
