export const COMPUTER_USE_COMMAND = '@Computer use'

export type ComputerUseRequest = { app: string; task: string; invalidApp?: boolean }

const COMMAND = /^\s*[@＠]computer[ \t]+use(?=$|[\s:：\[【])[\s:：]*/i
const NAMED_APP = /^([A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}|[^\s:：，。！？；、,/\\\[\]]{1,24})[:：](?![/\\])/u
const BRACKET_APP = /^(?:\[([^\]\r\n]{1,80})\]|【([^】\r\n]{1,80})】)[ \t]*[:：]?/u

export function computerUseRequest(prompt: string): ComputerUseRequest | null {
  const prefix = COMMAND.exec(prompt)
  if (!prefix) return null
  const remainder = prompt.slice(prefix[0].length).trim()
  if (/^--(?:\s|$)/.test(remainder)) return { app: '', task: remainder.slice(2).trim() }
  if (/^[\[【]/.test(remainder)) {
    const named = BRACKET_APP.exec(remainder)
    const app = (named?.[1] ?? named?.[2] ?? '').trim()
    if (!named || !app) return { app: '', task: remainder, invalidApp: true }
    return { app, task: remainder.slice(named[0].length).trim() }
  }
  const namedApp = NAMED_APP.exec(remainder)
  return namedApp
    ? { app: namedApp[1].trim(), task: remainder.slice(namedApp[0].length).trim() }
    : { app: '', task: remainder }
}

export function computerUseQuery(prompt: string): string | null {
  const text = prompt.trimStart().replace(/^＠/, '@').replace(/[ \t]+/g, ' ').toLowerCase()
  if (text && COMPUTER_USE_COMMAND.toLowerCase().startsWith(text)) return ''
  const prefix = COMMAND.exec(prompt)
  if (!prefix) return null
  const tail = prompt.slice(prefix[0].length)
  if (!tail) return ''
  const pending = /^(?:\[([^\]\r\n]*)|【([^】\r\n]*))$/.exec(tail)
  return pending ? (pending[1] ?? pending[2]).trim().toLowerCase() : null
}

export function computerUsePrefix(app = ''): string {
  const name = app.trim()
  if (!name) return `${COMPUTER_USE_COMMAND} `
  return /^[A-Za-z0-9][A-Za-z0-9._+-]{0,39}$/.test(name)
    ? `${COMPUTER_USE_COMMAND} ${name}: `
    : `${COMPUTER_USE_COMMAND} [${name}] `
}

export function changeComputerUseApp(prompt: string, app: string | null): string {
  const request = computerUseRequest(prompt)
  const task = computerUseQuery(prompt) !== null ? '' : request?.task ?? prompt.trimStart()
  const body = request && task ? task + (prompt.match(/\s+$/)?.[0] ?? '') : task
  if (app === null) return body
  const prefix = computerUsePrefix(app)
  if (!app && (/^(?:[:：\[【]|--(?:\s|$))/.test(body) || NAMED_APP.test(body))) return `${prefix}-- ${body}`
  if (prefix.endsWith('] ') && /^[:：]/.test(body)) return `${prefix.trimEnd()}: ${body}`
  return prefix + body
}

export function blenderCommandTask(prompt: string): string | null {
  const request = computerUseRequest(prompt)
  return request?.app.toLocaleLowerCase() === 'blender' ? request.task : null
}

/** Exact navigation commands only. Compound requests remain production tasks. */
export function localIntent(prompt: string): 'play' | 'workspace' | 'assets' | 'history' | null {
  const text = prompt.trim().replace(/[。！!？?]$/, '').toLowerCase()
  const actions = {
    '打开预览': 'play', '预览游戏': 'play', '试玩游戏': 'play',
    '查看工程文件': 'workspace', '打开工程': 'workspace',
    '查看素材库': 'assets', '打开素材库': 'assets',
    '查看版本历史': 'history', '打开版本历史': 'history',
  } as const
  return Object.hasOwn(actions, text) ? actions[text as keyof typeof actions] : null
}
