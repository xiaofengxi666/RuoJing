import { parse } from 'yaml'
import { normalizeCapabilityId } from './capabilities.ts'
import type { SkillCapability, SkillFields } from './types'

function metadata(header: string): Record<string, unknown> {
  let value: unknown
  try { value = parse(header, { maxAliasCount: 0 }) }
  catch { throw new Error('Skill 文件头部的 YAML 格式有误，请检查缩进、引号和重复的字段。') }
  if (value === null && !header.trim()) return {}
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Skill 文件的头部需要使用 YAML 字段。')
  return value as Record<string, unknown>
}

function stringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string')
}

export function importedSkill(content: string, filename: string): SkillFields {
  const source = content.replace(/^\uFEFF/, '')
  const opening = /^---[ \t]*\r?\n/.test(source)
  const head = opening ? source.match(/^---[ \t]*\r?\n([\s\S]*?)^---[ \t]*(?:\r?\n|$)/m) : null
  if (opening && !head) throw new Error('Skill 文件的头部没有闭合，请用单独一行 --- 结束配置。')
  const meta = head ? metadata(head[1]) : {}
  const stringValue = (key: string, fallback: string) => {
    const value = meta[key]
    if (value == null || value === '') return fallback
    if (typeof value === 'number' || typeof value === 'string') return String(value).trim()
    throw new Error(`${key} 需要填写文本。`)
  }
  const listValue = (key: string) => {
    const value = meta[key]
    if (value === undefined) return []
    if (!stringArray(value)) throw new Error(`${key} 需要填写字符串列表。`)
    return [...new Set(value)]
  }
  const name = stringValue('name', filename.replace(/\.[^.]+$/, ''))
  const fullDescription = stringValue('description', '从本地文档导入的自定义技能')
  const characters = [...fullDescription]
  const description = characters.length > 300 ? characters.slice(0, 299).join('').trimEnd() + '…' : fullDescription
  const instructions = (head ? source.slice(head[0].length) : source).trim()
  if (!name || [...name].length > 80) throw new Error('技能名称需要 1–80 个字。')
  if (!description) throw new Error('请填写简短描述。')
  if (!instructions || [...instructions].length > 8000) throw new Error('Skill 正文需要 1–8000 个字。')
  const enabled = meta.enabled
  if (enabled !== undefined && typeof enabled !== 'boolean') throw new Error('enabled 必须为 true 或 false。')
  const activation = meta.activation ?? 'on_demand'
  if (activation !== 'always' && activation !== 'on_demand') throw new Error('activation 必须为 always 或 on_demand。')
  const parameters = meta.parameters
  if (parameters !== undefined && (!Array.isArray(parameters) || !parameters.every(field => field && typeof field.key === 'string'
    && typeof field.label === 'string' && (field.options === undefined || stringArray(field.options))))) {
    throw new Error('parameters 需要包含 key、label 及可选的 options 列表。')
  }
  const entries = meta.capabilities === undefined ? [] : meta.capabilities
  if (!Array.isArray(entries)) throw new Error('capabilities 需要填写能力列表。')
  const capabilities: SkillCapability[] = entries.map(entry => {
    const id = typeof entry?.id === 'string' && normalizeCapabilityId(entry.id)
    if (!id || (entry.required !== undefined && typeof entry.required !== 'boolean')
      || (entry.fallback !== undefined && typeof entry.fallback !== 'string')) throw new Error('capabilities 包含无效的能力声明。')
    return { id, required: entry.required ?? false, fallback: entry.fallback ?? '' }
  })
  return { name, description, instructions, parameters, capabilities, roles: listValue('roles'), engines: listValue('engines'), enabled: enabled ?? true, activation }
}

export async function readSkillFile(input: File) {
  if (!/\.(md|txt)$/i.test(input.name) || input.size > 64000) throw new Error('请选择不超过 64 KB 的 Markdown 或 TXT 文件。')
  return importedSkill(await input.text(), input.name)
}
