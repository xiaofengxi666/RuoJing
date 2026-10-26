import { Sparkles } from 'lucide-react'
import type { GameQuality } from '../types'
import CreationSelect from './CreationSelect'

export const QUALITY_OPTIONS: { id: GameQuality; label: string; title: string; detail: string }[] = [
  { id: 'high', label: '高', title: '精细表现', detail: '投入更多画面与反馈细节；仍以本轮创作阶段和范围为准。' },
  { id: 'medium', label: '中', title: '标准表现', detail: '统一画面与基础反馈，兼顾表现和制作速度。' },
  { id: 'low', label: '低', title: '简洁表现', detail: '少量图形与反馈，减少素材投入，保留必要行为验证。' },
]

export const qualityLabel = (quality?: GameQuality) => QUALITY_OPTIONS.find(option => option.id === quality)?.label ?? '高'

export default function QualitySelector({ value, onChange, disabled = false }: {
  value: GameQuality; onChange: (value: GameQuality) => void; disabled?: boolean
}) {
  return <CreationSelect<GameQuality> label="制作投入" hint="投入不决定阶段，按本轮目标选择" icon={Sparkles} value={value} onChange={onChange} disabled={disabled}
    options={QUALITY_OPTIONS.map(option => ({ value: option.id, label: `${option.label}质量`, description: `${option.title} · ${option.detail}` }))}/>
}
