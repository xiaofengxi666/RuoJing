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
