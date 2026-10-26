import { FlaskConical } from 'lucide-react'
import type { CreationStage } from '../types'
import CreationSelect from './CreationSelect'

export default function CreationStageSelect({ value, onChange, disabled = false }: {
  value: CreationStage; onChange: (value: CreationStage) => void; disabled?: boolean
}) {
  return <CreationSelect label="创作阶段" icon={FlaskConical} hint="先确定本轮目的，再选择制作投入" value={value} onChange={onChange} disabled={disabled}
    options={[
      { value: 'prototype', label: '验证玩法', description: '最小可玩循环，观察是否值得继续', badge: '新创意推荐' },
      { value: 'refine', label: '完善体验', description: '围绕试玩问题完善引导、反馈与内容' },
      { value: 'deliver', label: '准备交付', description: '整理工程与素材，核对目标平台和导出' },
    ]}/>
}
