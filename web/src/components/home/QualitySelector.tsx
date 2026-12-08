import { Sparkles } from 'lucide-react'
import type { GameQuality } from '../../types'
import CreationSelect from './CreationSelect'
import { QUALITY_OPTIONS } from '../../production-quality'

export default function QualitySelector({ value, onChange, disabled = false }: {
  value: GameQuality; onChange: (value: GameQuality) => void; disabled?: boolean
}) {
  return <CreationSelect<GameQuality> label="制作质量" hint="影响本轮制作与验收目标" icon={Sparkles} value={value} onChange={onChange} disabled={disabled}
    options={QUALITY_OPTIONS.map(option => ({ value: option.id, label: option.label, description: `${option.title} · ${option.detail}` }))}/>
}
