import type { components } from './generated/creator-api'

type Family = components['schemas']['Lesson']['family']
export const mixedExample = [
  '冰面滑行',
  '等待 + 时间回溯',
  '步行迷宫收集印记 + 一次踏板',
  '翻灯入门 + 斜向共振',
  '换轨节拍 + 单次容错',
  '两条路线 + 换轨成本',
].join('\n')

// Only edit the explicit “+ 基因名” suffix. Goal compilation and verification
// still happen in the solver. Don't change other lessons when editing one.
export function lessonLines(text: string, family: Family) {
  const rows = text.split(/[\n；;。]+|[，,]?\s*第[一二三四五六七八九十\d]+关[：:、\s]*/u)
    .map(s => s.replace(/^[\s，,]+|[\s，,]+$/g, '')).filter(Boolean)
  return rows.map(row => {
    const [goal, ...extras] = row.split(/[+＋]/).map(s => s.trim())
    if (/单键|换轨|节拍/.test(goal)) family = 'pulse'
    else if (/点灯|翻灯|灯阵/.test(goal)) family = 'lights'
    else if (/步行|迷宫|走格/.test(goal)) family = 'trail'
    else if (/滑行|冰面|冰湖/.test(goal)) family = 'ice'
    return { family, goal, extras }
  })
}

export function toggleLessonGene(rows: ReturnType<typeof lessonLines>, index: number, name: string) {
  return rows.map(({ goal, extras }, i) => {
    const selected = index !== i ? extras : extras.includes(name)
      ? extras.filter(g => g !== name) : [...extras, name]
    return [goal, ...selected].join(' + ')
  }).join('\n')
}
