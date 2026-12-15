import { createContext, useContext } from 'react'
import { Box, Cpu, FileCode2, Gamepad2, Globe, Layers3, Mountain, type LucideIcon } from 'lucide-react'
import type { Engine, Project } from './types'

export type Tab = 'team' | 'gamemind' | 'assets' | 'workspace' | 'play' | 'commerce' | 'history' | 'context'

export const TAB_LABEL: Record<Tab, string> = {
  team: '创作',
  gamemind: 'GameMind',
  assets: '资产库',
  workspace: '工程',
  play: '试玩',
  commerce: '商业化',
  history: '版本历史',
  context: '工作空间',
}

const ENGINE_SHORT: Record<string, string> = {
  godot: 'Godot',
  web: 'HTML5',
  dsl: 'DSL',
  aot: 'AOT',
  wechat: '微信小程序',
  android: 'Android',
  cocos: 'Cocos',
  unity: 'Unity',
  unreal: 'UE5',
}

const ENGINE_ICON: Record<string, LucideIcon> = {
  godot: Gamepad2,
  web: Globe,
  dsl: FileCode2,
  aot: Cpu,
  cocos: Layers3,
  unity: Box,
  unreal: Mountain,
}

export const engineShort = (id: string) => ENGINE_SHORT[id] ?? id
const defaultEngineOptions = Object.entries(ENGINE_SHORT).map(([id, name]) => ({ id, name }))
export const engineOptions = (engines: Engine[]) => engines.length ? engines : defaultEngineOptions
export const engineIcon = (id: string): LucideIcon => ENGINE_ICON[id] ?? Gamepad2
export const engineName = (engines: Engine[], id: string) => engines.find((e) => e.id === id)?.name ?? engineShort(id)
export { engineerFor } from './team-roster.ts'

/** One-line project subtitle: "HTML5 · 2D". */
export const projectKind = (p: Project) => `${engineShort(p.engine)} · ${p.dimension.toUpperCase()}`

/** "刚刚" / "5 分钟前" / "3 小时前" / "10-08 15:39". */
export function fmtRelative(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const s = (Date.now() - d.getTime()) / 1000
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 300 → "¥3.00". */
export const fmtPrice = (cents: number) => `¥${(cents / 100).toFixed(2)}`

/** Derive a short project name from a free-text game idea. */
export function nameFromPrompt(prompt: string): string {
  // A discussion handoff prefixes the editable task with a label, never a project name.
  const idea = prompt.trim().replace(/^制作需求[：:]\s*/, '')
    .replace(/^#{1,6}\s+/, '').replace(/^\*\*(.+?)\*\*/, '$1')
    .replace(/^(?:游戏名(?:称)?|任务名(?:称)?|项目名(?:称)?|项目目标|目标)[：:]\s*/, '')
  const head = idea
    .replace(/^(帮我|请|我想|我要)?(做|制作|开发|写)(一个|一款|个|款)?/, '')
    .split(/[，。,.!！？?：:；;\n]/)[0]
    .trim()
  return head ? head.slice(0, 16) : '新游戏项目'
}

export const ToastContext = createContext<(text: string) => void>(() => {})
export const useToast = () => useContext(ToastContext)
