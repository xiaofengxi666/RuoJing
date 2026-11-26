import type { GameQuality } from './types.ts'

export const QUALITY_OPTIONS = [
  {
    id: 'medium', label: '标准', title: '完整体验',
    detail: '完成可玩的闭环，提供清楚的操作、目标、胜负和重开。',
    goal: '完成可玩的闭环。操作、目标、胜负和重开都清楚，适合快速验证玩法。',
  },
  {
    id: 'high', label: '高', title: '统一表现',
    detail: '统一画面风格，打磨操作手感和音画反馈。',
    goal: '统一画面风格，打磨角色动作、操作手感、音效和特效反馈，适合大多数正式制作。',
  },
  {
    id: 'very_high', label: '极高', title: '场景精修',
    detail: '精修主场景与关键资产，检查近景和运动镜头。',
    goal: '精修主场景和关键资产。角色、材质、灯光与动画在近景和实际运动镜头里都要经得起看。',
  },
  {
    id: 'maximum', label: '最高', title: '精修交付',
    detail: '精修代表场景，实测画面与帧时间。3D 参考《Saltline》。',
    goal: '先选一段代表性场景，以《Saltline》的几何细节、材质层次、光照和阴影为 3D 参考，同时验收目标设备上的画面与帧时间。',
  },
  {
    id: 'ultra', label: 'Ultra', title: '全流程精修',
    detail: '精修整条可玩路线，实测发行构建的帧时间与加载。',
    goal: '精修本次要求的整条可玩路线，统一关键场景与转场的表现。3D 沿用《Saltline》画质基准。在目标设备试玩发行构建，记录高负载场景的帧时间和加载耗时，并提供实机截图。',
  },
] as const satisfies readonly { id: GameQuality; label: string; title: string; detail: string; goal: string }[]

export const QUALITY_VALUES: readonly GameQuality[] = [...QUALITY_OPTIONS.map(option => option.id), 'low']

export function selectableQuality(value?: string | null): GameQuality {
  if (value === 'low') return 'medium'
  return QUALITY_OPTIONS.find(option => option.id === value)?.id ?? 'high'
}

export function qualityLabel(quality?: GameQuality) {
  return quality === 'low' ? '低' : QUALITY_OPTIONS.find(option => option.id === quality)?.label ?? '高'
}
