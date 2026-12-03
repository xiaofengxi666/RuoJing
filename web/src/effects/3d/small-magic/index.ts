import type { Effect3DModule } from '../../../effects-3d.ts'
import type { Stage3DEffect } from '../../../pixel-effects.ts'
import { cleave } from './cleave.ts'
import { fire, growth } from './elements.ts'
import { explosion, singularity, time } from './fields.ts'
import { frost } from './frost.ts'

// Original procedural effects inspired by the sandbox and duel spell themes.
export const SMALL_MAGIC_SOURCE = {
  source: 'https://patch.gg/play/blendi/small-magic', reference_version: '2.2.1',
  attribution: '灵感参考 Small Magic · blendi，特效由若境原创',
}

// 这三款自制预设沿用原 ID，旧收藏、画布节点和已保存的资产都按 ID 恢复。
const originalSpellIds = new Set(['small-magic/frost', 'small-magic/singularity', 'small-magic/cleave'])

export function isSmallMagicPreset(id: string) {
  return id.startsWith('small-magic/') && !originalSpellIds.has(id)
}

function spell(key: string, name: string, module: Effect3DModule, description: string, previewTime?: number): Stage3DEffect {
  const id = 'small-magic/' + key
  const group = isSmallMagicPreset(id) ? { category: 'Small Magic' } : { category: '战斗', own: true as const }
  return { id, name, ...group, kind: '3d', module, description, previewTime }
}

export const SPELL_EFFECTS = [
  spell('fire', '蓄焰火球', fire, '火球在杖尖聚起，带着余烬沿弧线飞向目标，命中后窜起橙焰并溅出火星，地面留下透着火光的焦痕。锚点在目标脚下。', .96),
  spell('frost', '寒霜喷流', frost, '冰蓝符文向阵心合拢。法阵成形后，两道交错的冰刃掠过阵内，尖冰接连破地，最后碎成飞散的冰片。', .83),
  spell('growth', '草木催生', growth, '光屑落地后，嫩芽沿发亮的地表脉络破土、展叶，金色花瓣张开，花粉随风升起。', 1.07),
  spell('explosion', '符阵大爆裂', explosion, '地面和空中的符阵先聚光，火束垂直落下，贴地冲击波与翻卷的火云同时扩张，余烬随烟散开。', 1.45),
  spell('singularity', '引力奇点', singularity, '吸积盘将碎片拖向暗核。暗核骤缩成亮点并短暂停住，随即炸出紫金裂隙和贴地冲击波，裂痕最后逐渐熄灭。', 2.26),
  spell('time', '时停回溯', time, '地面展开冷色钟盘，指针与悬浮光粒一同定格。回溯时金光沿刻度亮起，指针倒转，光粒和波纹向中心收拢。', 1.93),
  spell('cleave', '断界斩', cleave, '青白长弧贴地扫开，高低斩光接连穿过冷雾。青紫终斩在空中交会，冲击波推着碎光向外散开。', 2.5),
]
