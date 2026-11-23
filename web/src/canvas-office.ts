import { newItem } from './canvas.ts'
import { characterRoleOf } from './canvas-design.ts'
import type { CanvasDraftNode, CanvasQuest } from './types.ts'

export type OfficeRow = {
  kind: 'character' | 'quest' | 'item' | 'params' | 'note'
  name: string
  fields: Record<string, string>
  at: string
  source: string
  section?: string
  cells?: [string, string][]
}

export const importKinds = { character: '角色', quest: '剧情任务', item: '道具', params: '数值', note: '便签' }
export function officeDraft(row: OfficeRow): CanvasDraftNode {
  const { kind, fields } = row
  const name = row.name.trim()
  if (!name || name.length > 40) throw new Error(row.at + '：名称需要 1–40 个字符。')
  if (kind === 'character')
    return {
      type: 'entity',
      name,
      data: {
        items: [],
        description: fields.description || '',
        character: {
          role: characterRoleOf(fields.role),
          identity: fields.identity || '',
          personality: fields.personality || '',
          // 文档里角色常写「目标：…」，导入时归入动机/目标。
          motivation: fields.motivation ?? fields.then ?? '',
          portrait: null,
          relations: []
        }
      }
    }
  if (kind === 'quest')
    return {
      type: 'rule',
      name,
      data: {
        when: fields.when || '',
        then: fields.then ?? fields.description ?? '',
        enabled: true,
        quest: { lane: (fields.lane || 'main') as CanvasQuest['lane'], next: [] }
      }
    }
  if (kind === 'note') return { type: 'note', name, data: { text: fields.description || row.source } }
  const items = Object.entries(fields)
    .filter(([, value]) => value.trim())
    .map(([label, raw]) => {
      const text = raw.trim()
      const numeric = /^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$/i.test(text) && Number.isFinite(Number(text))
      const data = newItem(numeric ? 'number' : /^(true|false)$/i.test(text) ? 'boolean' : 'text')
      return {
        ...data,
        label,
        value: numeric ? Number(text) : data.kind === 'boolean' ? text.toLowerCase() === 'true' : text
      }
    })
  return kind === 'params'
    ? { type: 'params', name, data: { items } }
    : { type: 'entity', name, data: { description: '', items } }
}
